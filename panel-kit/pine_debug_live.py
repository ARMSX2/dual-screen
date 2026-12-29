# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["mcp==1.27.1"]
# ///
# SPDX-FileCopyrightText: 2026 ARMSX2 Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run the ARMSX2 Android panel debugger as a local MCP server or a terminal client."""
import argparse
import asyncio
import contextlib
import json
from pathlib import Path
import sys
from typing import Any, Literal

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import Settings

from pine_debug.android import Android, PACKAGE
from pine_debug.client import Device, WIRE_ERRORS


def make_server(route):
    target = Device(route)

    @contextlib.asynccontextmanager
    async def lifetime(_server):
        try:
            yield {}
        finally:
            await target.close()

    Settings.model_rebuild()
    app = FastMCP("ARMSX2 panel debugger", lifespan=lifetime, log_level="WARNING",
                  instructions="List devices and connect explicitly. Verify the game and use only the returned "
                  "capabilities. Use the exact handle, at and next fields. Look up a lost control with receipt.")

    async def guarded(device, operation, *args):
        if device != "device":
            return {"ok": False, "error": "unknown target"}
        try:
            return await operation(*args)
        except (TypeError, KeyError, IndexError, ValueError, OverflowError):
            return {"ok": False, "error": "invalid arguments, stale handle or unavailable operation"}
        except WIRE_ERRORS:
            return {"ok": False, "error": "transport unavailable. Check adb, Panel test and the PINE port."}

    @app.tool()
    def list_devices() -> dict[str, Any]:
        """Show the configured test device without connecting."""
        return {"devices": [{"device": "device", "transport": "adb", "connected": bool(target.handle)}]}

    @app.tool()
    async def connect(device: str) -> dict[str, Any]:
        """Connect to Panel test. Check serial, crc, caps, state, handle, next and at if stopped."""
        return await guarded(device, target.connect)

    @app.tool()
    async def inspect_vm(device: str, handle: str,
                         operation: Literal["info", "sample", "read", "translate", "registers", "disasm", "search",
                                            "symbols", "stack", "threads", "breakpoints", "assemble", "evaluate",
                                            "modules", "moduleHistory", "libraries", "variables", "function", "readLocal"],
                         arguments: dict[str, Any]) -> dict[str, Any]:
        """Inspect the game. info and sample take {}. Other requests need at from a current stop.
        read takes ranges [[space,address,bytes]], up to 4096 bytes, with eight lowercase hex digits per address.
        readLocal takes one range for ee.scratch or vu0/vu1.data/micro. registers, stack, threads and breakpoints
        take cpu (ee or iop). disasm and function add addr,count. stack adds optional tid and limit (1..64).
        translate takes cpu,addr,size. assemble previews cpu,addr,lines. evaluate takes cpu,expr.
        symbols and variables take cpu,query,limit. variables adds scope (global,local,parameter).
        modules takes cpu,limit and optional offset. libraries takes cpu=iop,limit,offset.
        moduleHistory starts with cpu,limit,offset=0. Continue with offset=next and generation.
        search takes range,bytes (hex),limit.
        """
        return await guarded(device, target.call, handle, operation, arguments)

    @app.tool()
    async def control_vm(device: str, handle: str, n: int, operation: Literal["pause", "resume", "close"],
                         arguments: dict[str, Any]) -> dict[str, Any]:
        """Use n=next. pause and close take {}. resume takes the current at. Recover a lost reply with receipt."""
        if "n" in arguments:
            return {"ok": False, "error": "pass n once"}
        return await guarded(device, target.call, handle, operation, dict(arguments, n=n))

    @app.tool()
    async def receipt(device: str, handle: str, n: int, cancel: bool = False) -> dict[str, Any]:
        """Look up an outstanding control by the original n. A completed result describes a past action."""
        return await guarded(device, target.receipt, handle, n, cancel)

    @app.tool()
    async def capture(device: str, handle: str, at: str, space: Literal["ee.ram", "iop.ram"],
                      address: str, size: int, virtual: bool = False) -> dict[str, Any]:
        """Copy up to 4 MiB at this stop for analysis. Use virtual for guest addresses mapping to contiguous RAM."""
        return await guarded(device, target.capture, handle, at, space, address, size, virtual)

    @app.tool()
    async def analyze(device: str, handle: str,
                      operation: Literal["search", "refine", "page", "exclude", "inspect", "follow"],
                      arguments: dict[str, Any]) -> dict[str, Any]:
        """Analyze captures locally. Supply capture except for page and exclude.
        search takes type (u8,i16,u32,f32,bytes,text...), compare (unknown,eq,ne,gt,ge,lt,le), value if known.
        refine takes search, newer capture, compare (changed,unchanged,increased,decreased,changedBy,...), value for By.
        page takes search,cursor,limit. exclude takes search,address. inspect takes address,type,count.
        follow takes address and optionally targetCapture from the same stop.
        """
        return await guarded(device, target.analyze, handle, operation, arguments)

    return app


async def ask(args):
    """Read one JSON request per line and substitute the last returned identifiers."""
    known = {}

    def fill(v):
        if isinstance(v, dict):
            return {k: fill(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fill(x) for x in v]
        return known.get(v[1:], v) if isinstance(v, str) and v.startswith("$") else v

    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", str(Path(__file__).resolve()), "--serve", args.serial, args.package, str(args.port)],
    )
    async with (stdio_client(params) as (read, write), ClientSession(read, write) as session):
        await session.initialize()
        while line := await asyncio.to_thread(sys.stdin.readline):
            if not line.strip():
                continue
            try:
                call = json.loads(line)
                if call["tool"] == "tools":
                    out = [t.name for t in (await session.list_tools()).tools]
                else:
                    reply = await session.call_tool(call["tool"], fill(call.get("arguments", {})))
                    out = reply.structuredContent or [c.text for c in reply.content]
                    if isinstance(out, dict):
                        for key in ("handle", "next", "at", "capture", "search", "cursor"):
                            if key in out:
                                known[key] = out[key]
            except (ValueError, TypeError, KeyError):
                out = {"ok": False, "error": "expected one JSON object with tool and arguments"}
            print(json.dumps(out), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--serve", action="store_true", help="speak MCP over standard input and output")
    mode.add_argument("--android", action="store_true", help="send JSON lines to the server")
    parser.add_argument("serial", help="device ID from adb devices")
    parser.add_argument("package", choices=[PACKAGE], nargs="?", default=PACKAGE)
    parser.add_argument("port", type=int, nargs="?", default=28011)
    args = parser.parse_args()
    try:
        route = Android(args.serial, args.port)
    except ValueError as exc:
        parser.error(str(exc))
    if args.serve:
        make_server(route).run(transport="stdio")
    else:
        asyncio.run(ask(args))


if __name__ == "__main__":
    main()
