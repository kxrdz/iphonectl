# iphonectl: notes for agents working on this repo

Controls a real **iPhone 15 Pro (portrait)** from **Linux (Omarchy/Arch, Hyprland)**:
AirPlay mirror in (UxPlay), ESP32 BLE mouse+keyboard out. Successor of the prototype
in `~/repos/iphone-control` (kept for reference). Owner constraints: **no Mac, no
Apple ID, no WebDriverAgent, no Expo libraries.**
**Everything is English: chat replies, files, comments, output, commits.**

## Specs first (OpenSpec)
`openspec/specs/<capability>/spec.md` say what the system does:
`hid-bridge`, `screen-capture`, `pointer-control`, `device-actions`, `control-interfaces`.
Behaviour changes go through a change proposal (`/openspec-propose`, then
`/openspec-apply-change`, then `/openspec-archive-change`). Keep specs in sync.

## Layout
| Path | What |
|---|---|
| `src/iphonectl/daemon.py` | unix socket server (JSON lines), one lock per action, config follower |
| `src/iphonectl/device.py` | actions: tap, double tap, long press, swipe, type, … |
| `src/iphonectl/tracker.py` | closed loop: move → settled frame → measure (pair / single frame / wiggle) |
| `src/iphonectl/vision.py` | red mask, blobs (scipy), ring detection, edge-aware centre |
| `src/iphonectl/frames.py` | frame watcher thread, lazy decode, adaptive `wait_settled` |
| `src/iphonectl/serial_link.py` | ESP32 link: READY handling, settings re-apply, no auto-retry |
| `src/iphonectl/client.py` | stdlib-only client (keeps CLI start fast; a test enforces no numpy) |
| `src/iphonectl/cli.py`, `view.py`, `mcp.py`, `doctor.py`, `screen.py` | interfaces |
| `firmware/` | ESP32 PlatformIO project (firmware 2.0.0) |
| `scripts/` | `uxplay-start.sh` (mirror), `install.sh` |
| `system/` | systemd user units (`iphone-hid`, `iphone-mirror`) |
| `tests/sim.py` | simulated phone (ring, acceleration, latency) + fake firmware |

Runtime: socket `$XDG_RUNTIME_DIR/iphonectl.sock`, frame `$XDG_RUNTIME_DIR/iphone-frame.jpg`,
config `~/.config/iphone-control/config.json` (shared with the prototype). Env overrides:
`IPHONECTL_SOCKET`, `IPHONECTL_FRAME`, `IPHONECTL_CONFIG`.

## Serial protocol (115200 baud, one line each way)
`PING`→`PONG`, `STATUS`→`OK CONNECTED|OK DISCONNECTED`, `VERSION` (2.0+), `MOVE dx dy`
(paced: STEP counts every DELAY ms), `HOME`, `PUSH sx sy n`, `CLICK`, `RCLICK`, `DOWN`,
`UP`, `DRAG dx dy`, `SCROLL n`, `TYPE text` (US, ASCII), `KEY A+B`, `WAIT ms`,
`SET STEP|DELAY|CLICKMS v`, `GET`, `RELEASE`. Without BLE link: `ERR iPhone not connected`.

## Gotchas (learned on the hardware)
1. Opening `/dev/ttyUSB0` resets the ESP32 (CP210x toggles DTR/RTS). Only the daemon opens it.
2. Serial group (`uucp`) needs a re-login; in an old shell: `printf 'cmd\n' | newgrp uucp`.
3. UxPlay renames the first `-vs` element, so the string starts with `queue ! tee name=t`.
4. Rounded display corners: iOS keeps the pointer inside them; edges are exact.
5. iOS accelerates the pointer non-linearly; BLE bundles reports. Long moves overshoot
   10–25 % (learned `gain_x/gain_y`). Never assume a move landed: measure.
6. Pointer settings the code depends on: colour Red, contrast on, auto-hide off,
   animations off. The pointer is ~60 pt, red ring + red centre dot. Dwell off.
7. The big grey circle bottom right is the AssistiveTouch button, not the pointer.
8. Keyboard layout on the iPhone must be US.
9. The iPhone only sends frames when the screen changes: "no new frame" = "no change".
   But small animations (the Clock icon's second hand) stream ~21 fps constantly, so
   the frame wait counts only significantly changed frames (`settle_pixels`, auto ≈
   half a pointer ring; `1` = every frame counts).

## Testing
`make check` must pass (ruff, format, shellcheck, openspec validate, mypy --strict, pytest).
On the owner's phone: safe = `status`, `ping`, `screenshot`, `where`, `point`, `bench`
(moves only). **Never tap/click/type on the owner's phone without being asked.**
