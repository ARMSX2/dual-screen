# SPDX-FileCopyrightText: 2026 ARMSX2 Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the Android MCP tools without a device or game data."""
import asyncio
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import unittest

KIT = Path(__file__).resolve().parents[1] / "panel-kit"
sys.path.insert(0, str(KIT))
from pine_debug_live import make_server


class Peer:
    """A PINE peer with two equal counters. Only the second changes after resume."""
    def __init__(self):
        self.n = 1
        self.at = None
        self.invites = 0
        self.lose = False
        self.closed = False
        self.receipts = {}

    async def invite(self):
        self.invites += 1
        return dict(instance=str(self.invites), key="example")

    async def start(self):
        self.closed = False

    async def close(self):
        self.closed = True

    async def connect(self):
        peer = self
        reader = asyncio.StreamReader()

        class Writer:
            def write(self, data):
                size, tag, v = struct.unpack("<IBB", data[:6])
                assert (size, tag, v) == (len(data), 30, 1)
                request = json.loads(data[6:])
                result = peer.reply(request)
                if result is None:
                    reader.feed_eof()
                    return
                raw = json.dumps(dict(i=request["i"], ok=True, **result)).encode()
                reader.feed_data(struct.pack("<IBB", 6 + len(raw), 0, 1) + raw)

            async def drain(self):
                pass

            def close(self):
                reader.feed_eof()

            async def wait_closed(self):
                pass

        return reader, Writer()

    def reply(self, req):
        op = req["op"]
        caps = ["pause", "resume", "close", "info", "read"]
        if op == "hello":
            return dict(instance=str(self.invites), role="control", mode="live", caps=caps, next=self.n, v=1)
        if op == "info":
            return dict(serial="TEST-12345", crc="12345678", caps=caps, at=self.at)
        if op == "result":
            return dict(status="done", reply=self.receipts[req["target"]])
        if op == "read":
            assert req["at"] == self.at
            if req["ranges"] == [["ee.ram", "004c2f00", 256]]:
                return dict(bytes=[struct.pack("<f252x", 125.0 if self.at == "1.1" else 129.0).hex()])
            return dict(bytes=[struct.pack("<II", 12, 12 if self.at == "1.1" else 11).hex()])
        assert req["n"] == self.n
        self.n += 1
        if op == "pause":
            self.at = f"1.{self.n - 1}"
        elif op == "resume":
            assert req["at"] == self.at
            self.at = None
        else:
            assert op == "close"
        result = dict(at=self.at, n=req["n"], next=self.n)
        self.receipts[req["n"]] = dict(result, ok=True)
        if self.lose:
            self.lose = False
            return None
        return result


class Terminal(unittest.TestCase):
    def test_stdio(self):
        run = subprocess.run([sys.executable, "-B", KIT / "pine_debug_live.py", "--android", "example-device"],
                             text=True, input='{"tool":"tools"}\n{"tool":"list_devices"}\n',
                             timeout=20, check=True, capture_output=True)
        tools, listing = map(json.loads, run.stdout.splitlines())
        self.assertEqual(set(tools), {"list_devices", "connect", "inspect_vm", "control_vm",
                                      "capture", "analyze", "receipt"})
        self.assertFalse(listing["devices"][0]["connected"])


class PanelKit(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.peer = Peer()
        self.server = make_server(self.peer)
        self.session = dict(device="device")
        await self.connect()
        self.addAsyncCleanup(self.disconnect)

    async def call(self, name, **kwargs):
        _, result = await self.server.call_tool(name, dict(self.session, **kwargs))
        return result

    async def connect(self):
        self.session.pop("handle", None)
        result = await self.call("connect")
        self.session["handle"] = result["handle"]
        self.n = result["next"]

    async def disconnect(self):
        if not self.peer.closed:
            await self.control("close")

    async def control(self, op, **kwargs):
        result = await self.call("control_vm", operation=op, n=self.n, arguments=kwargs)
        if result["ok"]:
            self.n = result["next"]
        return result

    async def test_counter(self):
        async def sample():
            stop = (await self.control("pause"))["at"]
            image = await self.call("capture", at=stop, space="ee.ram", address="00100000", size=8)
            await self.control("resume", at=stop)
            return image["capture"]

        first = await sample()
        results = await self.call("analyze", operation="search",
                                  arguments=dict(capture=first, type="u32", compare="eq", value=12))
        self.assertEqual(results["total"], 2)
        second = await sample()
        results = await self.call("analyze", operation="refine",
                                  arguments=dict(capture=second, search=results["search"], compare="decreasedBy", value=1))
        self.assertEqual(results["total"], 1)
        self.assertEqual(results["rows"][0]["address"], "00100004")
        await self.control("close")
        self.assertTrue(self.peer.closed)

    async def test_guide_examples(self):
        blocks = re.findall(r"```jsonl\n(.*?)```", (KIT / "MCP.md").read_text(), re.S)
        _, steps, start, compare = [b.strip().splitlines() for b in blocks]
        pause, info, resume, close = steps
        known = dict(self.session, next=self.n)
        replies = []
        for line in [pause, info, *start, resume, pause, *compare, resume, close]:
            call = json.loads(line, object_hook=lambda obj: {
                k: known[v[1:]] if isinstance(v, str) and v.startswith("$") else v for k, v in obj.items()
            })
            _, reply = await self.server.call_tool(call["tool"], call["arguments"])
            self.assertTrue(reply.get("ok", True), reply)
            known.update(reply)
            replies.append(reply)
        self.assertEqual(replies[3]["rows"][0]["value"], 125.0)
        self.assertEqual(replies[-3]["total"], 1)
        self.assertEqual(replies[-3]["rows"][0]["address"], "004c2f00")

    async def test_lost_control(self):
        self.peer.lose = True
        lost = await self.control("pause")
        self.assertEqual(lost["recoverable"], [1])
        await self.connect()
        self.assertEqual(self.peer.invites, 1)
        self.assertFalse((await self.control("pause"))["ok"])
        result = await self.call("receipt", n=1)
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["next"], 2)
        info = await self.call("inspect_vm", operation="info", arguments={})
        await self.control("resume", at=info["at"])
        await self.control("close")

    async def test_rejects_stale_stop_and_number(self):
        await self.control("pause")
        result = await self.call("capture", at="9.9", space="ee.ram", address="00100000", size=8)
        self.assertEqual(result["error"], "stale")
        result = await self.call("control_vm", n=1, operation="close", arguments={})
        self.assertFalse(result["ok"])
        self.assertFalse(self.peer.closed)


if __name__ == "__main__":
    unittest.main()
