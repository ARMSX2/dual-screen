# SPDX-FileCopyrightText: 2026 ARMSX2 Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""PINE debugger client. Bind each operation to one peer, instance and inspection context."""
import asyncio
import contextlib
import json
import re
import secrets
import struct
import threading

from .analysis import Workspace, _SPACE
from .android import RouteError, unique

CONTROLS = {"pause", "resume", "close"}
WIRE_ERRORS = (OSError, asyncio.IncompleteReadError, RouteError, ValueError, struct.error, RecursionError)


def encode(data):
    return json.dumps(data, allow_nan=False, separators=(",", ":"), ensure_ascii=False).encode()


class Channel:
    def __init__(self, streams):
        self.reader, self.writer = streams
        self.lock = asyncio.Lock()
        self.i = 0

    async def exchange(self, body):
        async with self.lock, asyncio.timeout(8):
            self.i += 1
            raw = encode(dict(i=self.i, **body))
            if len(raw) > 65536:
                raise ValueError("frame too large")
            self.writer.write(struct.pack("<IBB", 6 + len(raw), 30, 1) + raw)
            await self.writer.drain()
            size, status = struct.unpack("<IB", await self.reader.readexactly(5))
            if status or not 7 <= size <= 65542:
                raise RouteError("rejected or invalid PINE frame")
            packet = await self.reader.readexactly(size - 5)
            if packet[0] != 1:
                raise RouteError("wrong protocol version")
            obj = json.loads(packet[1:].decode(), object_pairs_hook=unique)
            if (not isinstance(obj, dict) or type(obj.get("i")) is not int or obj["i"] != self.i
                    or type(obj.get("ok")) is not bool or
                    ("n" in body and (type(obj.get("n")) is not int or obj["n"] != body["n"]))):
                raise RouteError("mismatched PINE reply")
            del obj["i"]
            return obj

    async def close(self):
        self.writer.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self.writer.wait_closed(), 1)


class Device:
    def __init__(self, route):
        self.route = route
        self.lock = asyncio.Lock()
        self.primary = self.aux = self.heartbeat = self.handle = self.workspace = None
        self.credentials = None
        self.pending = {}
        self.retryable = None
        self.caps = set()
        self.next = 0

    def check(self, handle):
        if not self.handle or not secrets.compare_digest(handle, self.handle):
            raise ValueError("unknown or stale device handle")

    async def connect(self):
        async with self.lock:
            if self.handle:
                raise ValueError("already connected")
            # Only the instance that admitted a control can answer its receipt.
            if not self.pending:
                self.credentials = await self.route.invite()
            creds = self.credentials
            instance = creds["instance"]

            async def authenticate(channel):
                hello = await channel.exchange(dict(op="hello", instance=instance, key=creds["key"]))
                if (not hello["ok"] or hello.get("instance") != instance or hello.get("v") != 1
                        or hello.get("role") != "control" or type(hello.get("next")) is not int
                        or not isinstance(hello.get("caps"), list)):
                    raise RouteError("PINE authentication or instance check failed")
                return hello
            try:
                await self.route.start()
                self.primary = Channel(await self.route.connect())
                hello = await authenticate(self.primary)
                self.aux = Channel(await self.route.connect())
                second = await authenticate(self.aux)
                if hello["next"] != second["next"]:
                    raise RouteError("controller changed during attachment")
                self.retryable = None
                self.next = hello["next"]
                self.caps = set(hello["caps"])
                if "info" in self.caps:
                    current = await self.primary.exchange({"op": "info"})
                    if not current["ok"] and not (self.pending and current.get("error") == "busy"):
                        raise RouteError("cannot verify current machine state")
                    if current["ok"]:
                        hello.pop("at", None)
                        hello.update(current)
                        self.caps = set(current["caps"])
                        self._open_workspace(current)
                self.handle = secrets.token_hex(24)
                if hello["mode"] != "recovery":
                    self.heartbeat = asyncio.create_task(self._renew(self.handle))
                return dict(hello, device="device", handle=self.handle, recoverable=sorted(self.pending))
            except BaseException:
                await self._drop()
                raise

    async def _renew(self, handle):
        while self.handle == handle:
            await asyncio.sleep(8)
            try:
                if self.handle != handle:
                    return
                reply = await self.aux.exchange({"op": "ping"})
                if not reply["ok"]:
                    raise RouteError("lease expired")
            except WIRE_ERRORS:
                async with self.lock:
                    if self.handle == handle:
                        await self._drop()
                return

    async def _drop(self):
        self.handle = None
        if self.heartbeat and self.heartbeat is not asyncio.current_task():
            self.heartbeat.cancel()
            await asyncio.gather(self.heartbeat, return_exceptions=True)
        self.heartbeat = None
        for channel in (self.primary, self.aux):
            if channel:
                await channel.close()
        self.primary = self.aux = None
        if self.workspace:
            self.workspace.close()
            self.workspace = None
        if not self.pending:
            self.credentials = None
        await self.route.close()

    async def close(self):
        async with self.lock:
            if self.handle and "close" in self.caps and not self.pending:
                with contextlib.suppress(*WIRE_ERRORS):
                    await self.primary.exchange({"op": "close", "n": self.next})
            await self._drop()

    def _resolved(self, n):
        del self.pending[n]
        self.retryable = None

    def _open_workspace(self, current):
        game = self.credentials["instance"], current["serial"], current["crc"], current.get("elfSha256")
        if self.workspace and self._game == game:
            return
        if self.workspace:
            self.workspace.close()
        self._game, self.workspace = game, Workspace()

    async def call(self, handle, op, fields):
        async with self.lock:
            self.check(handle)
            if not isinstance(fields, dict) or {"i", "op", "key", "instance"} & fields.keys():
                raise ValueError("invalid debugger arguments")
            if op not in self.caps:
                raise ValueError("operation unavailable on this connection")
            body = dict(op=op, **fields)
            n = body.get("n")
            if op in CONTROLS:
                if self.pending and not (self.retryable == n and self.pending.get(n) == body):
                    raise ValueError("resolve the outstanding receipt before another control")
                if type(n) is not int or n != self.next:
                    raise ValueError(f"expected control number {self.next}")
                if len(encode(body)) > 16360:
                    raise ValueError("control body too large")
                if self.pending:
                    # Use the exact saved representation, including its original member order.
                    body = self.pending[n]
                else:
                    self.pending[n] = body
                self.retryable = None
            elif "n" in fields:
                raise ValueError("read requests have no control number")
            try:
                result = await self.primary.exchange(body)
            except asyncio.CancelledError:
                await self._drop()
                raise
            except WIRE_ERRORS:
                await self._drop()
                return dict(ok=False, error="disconnected", effect="unknown" if n else "none",
                            reconnect=True, recoverable=sorted(self.pending))
            if op == "info" and result["ok"]:
                self._open_workspace(result)
            if n:
                following = result.get("next")
                if type(following) is int and following in (n, n + 1) and result.get("error") != "pending":
                    self.next = following
                    self._resolved(n)
                elif result["ok"]:
                    self.next += 1
                    self._resolved(n)
                elif result.get("error") != "pending":
                    # A reply without an admission number still requires a receipt.
                    result["recoverable"] = [n]
                if result["ok"] and op == "close":
                    await self._drop()
                result["next"] = self.next if not self.pending else None
            return result

    async def receipt(self, handle, n, cancel=False):
        self.check(handle)
        if n not in self.pending:
            raise ValueError("no outstanding request with this number")
        body = self.pending[n]
        try:
            reply = await self.aux.exchange(dict(op="cancel" if cancel else "result", target=n, request=body))
        except (asyncio.CancelledError, *WIRE_ERRORS) as exc:
            async with self.lock:
                if handle == self.handle:
                    await self._drop()
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise RouteError("reconnect to recover the original request") from None
        if not cancel and reply["ok"] and reply["status"] in ("done", "unknown"):
            async with self.lock:
                self.check(handle)
                if self.pending.get(n) == body:
                    if reply["status"] == "done":
                        receipt = reply.get("reply")
                        if not isinstance(receipt, dict) or receipt.get("n") != n or type(receipt.get("ok")) is not bool:
                            raise RouteError("mismatched receipt")
                        self.next = max(self.next, n + 1)
                        self._resolved(n)
                    elif self.next == n:
                        # Only an identical replay can be safe after a lost request.
                        self.retryable = n
                        reply["retry"] = "same request and number only"
                reply["next"] = self.next
        return reply

    async def capture(self, handle, at, space, address, size, virtual=False):
        async with self.lock:
            self.check(handle)
            if not self.workspace or "read" not in self.caps:
                raise ValueError("memory capture unavailable")
            if type(virtual) is not bool or (virtual and "translate" not in self.caps):
                raise ValueError("translation unavailable")
            if space not in _SPACE or type(size) is not int or not 0 < size <= 4 * 1024 * 1024:
                raise ValueError("invalid capture size or space")
            if not isinstance(address, str) or not re.fullmatch("[0-9a-f]{8}", address):
                raise ValueError("invalid address")
            base = int(address, 16)
            if base + size > 2**32:
                raise ValueError("range wraps")
            data = bytearray()
            try:
                async with asyncio.timeout(60):
                    # The stop binds the executable identity to every chunk in this capture.
                    current = await self.primary.exchange({"op": "info"})
                    if not current["ok"]:
                        return current
                    if current.get("at") != at:
                        return dict(ok=False, error="stale", effect="none")
                    self._open_workspace(current)
                    guest = address if virtual else None
                    if virtual:
                        mapped = await self.primary.exchange(dict(op="translate", at=at, cpu=space.split(".")[0],
                                                                  addr=guest, size=size))
                        if not mapped["ok"]:
                            return mapped
                        address = mapped.get("addr")
                        if (mapped.get("space") != space or type(mapped.get("size")) is not int or
                                mapped["size"] != size or not isinstance(address, str) or
                                not re.fullmatch("[0-9a-f]{8}", address) or (int(address, 16) - base) % 4096 or
                                int(address, 16) + size > _SPACE[space]):
                            raise RouteError("invalid memory translation")
                        base = int(address, 16)
                    while len(data) < size:
                        count = min(size - len(data), 4096)
                        group = [[space, f"{base + len(data):08x}", count]]
                        response = await self.primary.exchange(dict(op="read", at=at, ranges=group))
                        if not response["ok"]:
                            return response
                        chunk = bytes.fromhex(response["bytes"][0])
                        if len(chunk) != count:
                            raise RouteError("short memory read")
                        data.extend(chunk)
            except BaseException:
                await self._drop()
                raise
            return self.workspace.capture(at, space, address, bytes(data), virtual=guest)

    async def analyze(self, handle, op, fields):
        async with self.lock:
            self.check(handle)
            if not self.workspace:
                raise ValueError("no analysis workspace")
            return await self._worker(self.workspace, op, fields)

    @staticmethod
    async def _worker(target, op, fields):
        cancel = threading.Event()
        worker = asyncio.create_task(asyncio.to_thread(
            target.run, op, fields, cancelled=cancel.is_set))
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            cancel.set()
            await asyncio.gather(worker, return_exceptions=True)
            raise
