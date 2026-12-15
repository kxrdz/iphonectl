# Proposal

## Why

The prototype in `~/repos/iphone-control` proved the idea: AirPlay mirroring
(UxPlay) brings the iPhone screen to Linux, and an ESP32 acting as a Bluetooth LE
mouse and keyboard drives it. But a single tap takes 1–4 s, every CLI call starts
Python with numpy and Pillow, the frame pipeline can hold back the newest frame,
there are no tests or linters, and there is no structured way for an AI agent to
use it. This change rebuilds it as a finished, testable product with specs.

## What Changes

- New repository `iphonectl`: an installable Python package (uv), with ruff, mypy
  and pytest. Code, docs and output are in English.
- The daemon now owns everything stateful: the serial link to the ESP32, a frame
  watcher that keeps the newest mirrored frame in memory, and the pointer tracker.
  Clients send JSON requests over a unix socket and import nothing heavy.
- Lower tap latency:
  - The pointer is found in a **single frame** (red ring of known size that moved)
    instead of a wiggle in most cases. The wiggle stays as the fallback.
  - Frame waits are **adaptive** (latency floor, then "no new frame for a short
    quiet time") instead of a fixed settle time.
  - The UxPlay pipeline writes **every** frame (no `videorate`), so the newest
    frame is never held back. The iPhone only sends frames when the screen changes.
- New actions: long press, double tap, a `bench` command that measures pointing
  latency and accuracy without clicking, and a `doctor` command that checks the
  whole setup.
- An **MCP server** (`iphonectl mcp`) so Claude and other agents can see and
  control the phone directly.
- Viewer improvements: long press, right click, double click, live status.
- Firmware 2.0: `VERSION` command, buttons and keys are released when the BLE link
  drops. The serial protocol stays backwards compatible.
- Installer script and systemd user units for the daemon and the mirror.

## Capabilities

### New Capabilities
- `hid-bridge`: the daemon's link to the ESP32 firmware: single owner of the serial
  port, request/response protocol, reconnection and settings re-apply.
- `screen-capture`: getting the mirrored iPhone screen: frame freshness, cropping
  to the phone, screenshots in point coordinates with an optional grid.
- `pointer-control`: finding the pointer and driving it to a target in iPhone
  points: closed loop, accuracy, latency, learning, fallbacks.
- `device-actions`: what a user or agent can do with the phone: tap, double tap,
  long press, swipe, scroll, type, keys, and their safety rules.
- `control-interfaces`: how humans and agents reach the actions: CLI, viewer,
  Python client, MCP server, diagnostics and install.

### Modified Capabilities
<!-- none: this is the first release -->

## Impact

- New repo at `~/repos/iphonectl`; the old prototype stays untouched.
- Same config file (`~/.config/iphone-control/config.json`), so learned values
  carry over; unknown keys are ignored, new keys get defaults.
- New socket name (`$XDG_RUNTIME_DIR/iphonectl.sock`), so old and new daemons
  cannot be confused.
- Dependencies: numpy, pillow, pyserial, scipy. Dev: ruff, mypy, pytest.
- Firmware should be reflashed to 2.0 to get `VERSION` and release-on-disconnect;
  the host also works with the old firmware.
