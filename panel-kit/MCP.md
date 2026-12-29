# Inspect a game on Android

Use this server to compare live readings with the game's own display. It talks to the [Panel test build](README.md#install-a-separate-test-app) through the emulator's PINE interface. An MCP client can launch it over standard input and output. The terminal mode works without a separate client.

## Check the server first

Install [uv](https://docs.astral.sh/uv/) and put `adb` on your path. Open a terminal in the unzipped `panel-kit` directory. Run this check on Linux or macOS without a device.

```sh
printf '%s\n' '{"tool":"tools"}' '{"tool":"list_devices"}' | uv run --script pine_debug_live.py --android example-device
```

The first run prepares Python 3.12 and the pinned MCP library. Expect seven tool names followed by a single entry named `device` with `connected` set to `false`. This lists the configured target. It does not check the cable or start the emulator.

## Connect the test app

1. Run `adb devices`. Copy the first column for your device. Its state must be `device`. Replace `SERIAL` below with that ID.
2. Open **Panel test**. In **Settings → Advanced → PINE (Remote Control)**, turn on **Enable PINE**. Check the port shown there. The default is `28011`. The server creates its own USB forwarding rule.
3. Start your disc in Panel test and enter gameplay. Leave the game running. Close other debuggers. RetroAchievements Hardcore mode blocks debugging.
4. Choose one client below. Use one connection at a time.

PINE allows other apps on the device to control the emulator. Use it only during testing and switch it off afterward. This server targets `com.armsx2.paneltest` and requests live inspection with pause and resume. It cannot edit game memory or set watchpoints. Captures stay in memory until disconnection. A client may log or forward tool replies, so use a local client for private data.

## Use an MCP client

Configure a local stdio server. Replace the absolute path and device ID. If the client cannot find `uv`, use the path printed by `command -v uv`. Make sure the client can find `adb` too.

```json
{
	"mcpServers": {
		"armsx2-debugger": {
			"command": "uv",
			"args": ["run", "--script", "/absolute/path/panel-kit/pine_debug_live.py", "--serve", "SERIAL"]
		}
	}
}
```

For another port, append `"com.armsx2.paneltest", "28571"` to `args`, using the port shown in the app. The tool argument `device` is always `"device"`. The USB serial belongs only in the launch command.

Try this first request.

> List devices, connect to device, and tell me the game serial, program CRC, and state. If it is running, pause it, read its status, and resume it. Close the connection. Use only advertised capabilities. Look up any lost control reply with receipt before continuing.

## Use a terminal

Start the client and leave it open. Enter one JSON line at a time. Wait for the reply before the next line.

```sh
uv run --script pine_debug_live.py --android SERIAL
```

```jsonl
{"tool":"list_devices"}
{"tool":"connect","arguments":{"device":"device"}}
```

Verify `serial` and `crc`. If `state` is `running` and `caps` includes `pause`, try the following sequence. If the game was already stopped, leave that pause with its owner.

```jsonl
{"tool":"control_vm","arguments":{"device":"device","handle":"$handle","n":"$next","operation":"pause","arguments":{}}}
{"tool":"inspect_vm","arguments":{"device":"device","handle":"$handle","operation":"info","arguments":{}}}
{"tool":"control_vm","arguments":{"device":"device","handle":"$handle","n":"$next","operation":"resume","arguments":{"at":"$at"}}}
{"tool":"control_vm","arguments":{"device":"device","handle":"$handle","n":"$next","operation":"close","arguments":{}}}
```

The terminal client substitutes the latest `$handle`, `$next`, `$at`, `$capture`, `$search`, and `$cursor`. In an MCP client supply the actual values returned by the server. A control consumes a sequence number. An inspection uses the current stop token without consuming a number.

## Compare two stops

Connect and pause again. In the US version of Katamari Damacy (`SLUS-21008`, CRC `FA7E3081`), the ball diameter is a little-endian float at `004c2f00` in main memory. This example reads 256 bytes starting there. For another game choose a window and type that fit your gauge. Addresses use eight lowercase hexadecimal digits. Sizes count bytes in decimal.

```jsonl
{"tool":"capture","arguments":{"device":"device","handle":"$handle","at":"$at","space":"ee.ram","address":"004c2f00","size":256}}
{"tool":"analyze","arguments":{"device":"device","handle":"$handle","operation":"inspect","arguments":{"capture":"$capture","address":"004c2f00","type":"f32"}}}
{"tool":"analyze","arguments":{"device":"device","handle":"$handle","operation":"search","arguments":{"capture":"$capture","type":"f32","compare":"unknown"}}}
```

The first row of `inspect` gives the diameter in millimetres. Resume, collect an object, and pause again using the lines above. **Keep the connection open.** Capture the same range at the new stop and narrow the previous search.

```jsonl
{"tool":"capture","arguments":{"device":"device","handle":"$handle","at":"$at","space":"ee.ram","address":"004c2f00","size":256}}
{"tool":"analyze","arguments":{"device":"device","handle":"$handle","operation":"refine","arguments":{"capture":"$capture","search":"$search","compare":"increased"}}}
```

Check `total` and `rows`. Repeat with `unchanged` while the ball stays the same size. For a whole-number counter use `u16` or `u32` and try `decreasedBy` with `"value":1`. Each refinement returns a new search ID. Loading a state can change the memory epoch and invalidate a comparison. Start a new search after a load.

A capture covers at most 4 MiB. Use `inspect_vm` with `operation` set to `read` for a small direct read, for example `{"at":"$at","ranges":[["ee.ram","004c2f00",4]]}`. The result contains the bytes in memory order.

Resume, close, and press Ctrl+D to exit. Turn off PINE in Panel test. Restore the original display settings if you simulated a second screen.

## Recover a session

- **Transport unavailable**. Check the USB authorization, package name, running game, and port. Verify that you built the debug variant with `-Parmsx2.pineDebugger=true`. A regular release cannot replace Panel test.
- **Stale stop**. Call `inspect_vm` with `info`. Use the current `at` only while stopped.
- **Lost control reply**. Keep the server process open. Reconnect if disconnected. Call `receipt` with the current handle and the original `n` from `recoverable`. A completed receipt describes what already happened. Refresh `info`. Retry only if the reply explicitly permits it, with the identical request and number.
- **Expired session**. Check the game on the device before starting again. Old handles, captures, and search IDs will no longer work.

[Return to the panel guide](README.md)
