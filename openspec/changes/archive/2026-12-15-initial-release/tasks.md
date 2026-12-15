# Tasks

## 1. Project setup

- [x] 1.1 Create the uv project (pyproject, src layout, entry point `iphonectl`) — verify: `uv run iphonectl --help` works
- [x] 1.2 Configure ruff, mypy and pytest plus a `make check` target — verify: `make check` passes

## 2. Core library

- [x] 2.1 Config module: defaults, validation, atomic save, unknown-key warning — verify: `tests/test_config.py`
- [x] 2.2 Vision module: phone rect, red mask, blobs via scipy, pair and moved detection, single-frame ring detection — verify: `tests/test_vision.py` with synthetic rings on noisy and static-red backgrounds
- [x] 2.3 Frame watcher with lazy decode and adaptive settled wait — verify: `tests/test_frames.py` with a fake writer thread
- [x] 2.4 Pointer tracker: single-frame first, wiggle fallback, gain and size learning, clamping — verify: `tests/test_tracker.py` with a simulated phone

## 3. Daemon and client

- [x] 3.1 Serial link with READY handling, reopen, no auto-retry — verify: `tests/test_serial_link.py` with a fake port
- [x] 3.2 Daemon: JSON socket protocol, action lock, stale socket, SIGTERM — verify: `tests/test_daemon.py` end to end over a real socket with a fake ESP32
- [x] 3.3 Actions: tap, double tap, long press (release in finally), swipe, scroll, type, key, release — verify: daemon tests check the serial command sequence
- [x] 3.4 Thin stdlib-only client — verify: test asserts numpy is not imported by `iphonectl ping`

## 4. Interfaces

- [x] 4.1 CLI with all commands, `status`, `doctor`, `bench`, `config` — verify: `tests/test_cli.py`
- [x] 4.2 Screenshot with points scaling and grid (client side) — verify: test on a synthetic frame
- [x] 4.3 Viewer: tap, drag, hold, Ctrl+click, right click, wheel, keys, status — verify: module imports; interactive check by the owner (see follow-up)
- [x] 4.4 MCP server over stdio — verify: `tests/test_mcp.py` drives initialize, tools/list, tools/call

## 5. Firmware, mirror, install, docs

- [x] 5.1 Firmware 2.0: VERSION, release on disconnect — verify: `uvx platformio run` builds
- [x] 5.2 UxPlay start script without videorate — verify: shellcheck passes
- [x] 5.3 Install script and systemd user units — verify: script runs idempotently
- [x] 5.4 README, AGENT.md, CLAUDE.md — verify: commands in docs match `iphonectl --help`

## Workflow follow-up

- Done 2026-12-15: offline detection on a real home-screen frame (200/200 correct, ~5 ms); live daemon start, status, doctor and clean SIGTERM shutdown on the hardware.

- Archive this change with `openspec archive initial-release` so `openspec/specs/` holds the five capabilities.
- Hardware acceptance by the owner: `iphonectl doctor`, `iphonectl bench`, taps in the viewer.
