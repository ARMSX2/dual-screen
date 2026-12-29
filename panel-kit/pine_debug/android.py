# SPDX-FileCopyrightText: 2026 ARMSX2 Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""One debuggable installation selected by the person launching the server."""
import asyncio
import json
import re
import secrets

PACKAGE = "com.armsx2.paneltest"


class RouteError(Exception):
    pass


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON member")
    return obj


class Android:
    def __init__(self, serial, port):
        if not re.fullmatch(r"[a-zA-Z0-9_.][a-zA-Z0-9_.:-]{0,127}", serial) or not 1 <= port <= 65535:
            raise ValueError("expected an adb serial and a port in 1..65535")
        self.serial = serial
        self.remote = f"tcp:{port}"
        self.port = None

    async def adb(self, *args, data=None):
        child = await asyncio.create_subprocess_exec(
            "adb", "-s", self.serial, *args,
            stdin=asyncio.subprocess.PIPE if data else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            out, _ = await asyncio.wait_for(child.communicate(data), 20)
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()
        if child.returncode:
            raise RouteError("adb failed")
        return out.decode().strip()

    async def invite(self):
        credentials = dict(instance=secrets.token_hex(16), key=secrets.token_hex(32), disposable=False)
        # The emulator consumes the file on first use. Keep the key off the command line.
        await self.adb("shell", "-T", f"run-as {PACKAGE} sh -c 'umask 077 && mkdir -p files/pine && "
                       "chmod 700 files/pine && cat > files/pine/incoming && "
                       "mv -f files/pine/incoming files/pine/pine-debug.json'",
                       data=json.dumps(credentials).encode("ascii"))
        return credentials

    async def start(self):
        value = await self.adb("forward", "tcp:0", self.remote)
        if not re.fullmatch("[0-9]{1,5}", value) or not 1 <= int(value) <= 65535:
            raise RouteError("adb did not allocate a local port")
        self.port = int(value)

    async def connect(self):
        async with asyncio.timeout(6):
            return await asyncio.open_connection("127.0.0.1", self.port)

    async def close(self):
        if self.port:
            local = f"tcp:{self.port}"
            lines = await self.adb("forward", "--list")
            if [self.serial, local, self.remote] in [line.split() for line in lines.splitlines()]:
                await self.adb("forward", "--remove", local)
            self.port = None
