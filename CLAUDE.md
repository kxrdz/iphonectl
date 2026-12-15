# iphonectl: notes for agents working on this repo

Controls a real **iPhone (portrait)** from **Linux (Omarchy/Arch, Hyprland)**:
AirPlay mirror in (UxPlay), ESP32 BLE mouse+keyboard out. Any model from the
iPhone X on; the owner's phone is an iPhone 15 Pro (393x852 pt). No code assumes a
model or screen size: it comes from the active device profile. Successor of the prototype
in `~/repos/iphone-control` (kept for reference). Owner constraints: **no Mac, no
Apple ID, no WebDriverAgent, no Expo libraries.**
**Everything is English: chat replies, files, comments, output, commits.**

## Specs first (OpenSpec)
`openspec/specs/<capability>/spec.md` say what the system does:
`hid-bridge`, `screen-capture`, `pointer-control`, `device-actions`, `control-interfaces`,
`device-setup`.
Behaviour changes go through a change proposal (`/openspec-propose`, then
`/openspec-apply-change`, then `/openspec-archive-change`). Keep specs in sync.

## Layout
| Path | What |
|---|---|
| `src/iphonectl/daemon.py` | unix socket server (JSON lines, progress lines for `calibrate`), one lock per action, config/profile follower (switches phones) |
| `src/iphonectl/models.py` | model table: model id -> name, screen size in points (the only place with sizes) |
| `src/iphonectl/devices.py` | device profiles, `active` marker, client line parser, `resolve` (effective config, switching, migration) |
| `src/iphonectl/calibrate.py` | move-only calibration: visibility, scale, gain, pointer size, bench |
| `src/iphonectl/phone_setup.py` | `iphonectl setup` (identify, checks, checklist, calibrate) |
| `src/iphonectl/device.py` | actions: tap, double tap, long press, swipe, type, … |
| `src/iphonectl/tracker.py` | closed loop: move → settled frame → measure (pair / single frame / wiggle) |
| `src/iphonectl/vision.py` | red mask, blobs (scipy), ring detection, edge-aware centre; limits are fractions of `pointer_d` |
| `src/iphonectl/frames.py` | frame watcher thread, lazy decode, adaptive `wait_settled` |
| `src/iphonectl/serial_link.py` | ESP32 link: READY handling, settings re-apply, no auto-retry |
| `src/iphonectl/client.py` | stdlib-only client (keeps CLI start fast; a test enforces no numpy) |
| `src/iphonectl/cli.py`, `view.py`, `mcp.py`, `doctor.py`, `screen.py` | interfaces |
| `firmware/` | ESP32 PlatformIO project (firmware 2.0.0) |
| `scripts/` | `uxplay-start.sh` (mirror), `install.sh` |
| `system/` | systemd user units (`iphone-hid`, `iphone-mirror`) |
| `tests/sim.py` | simulated phone (any size, pointer size, ring, acceleration, latency) + fake firmware |

Runtime: socket `$XDG_RUNTIME_DIR/iphonectl.sock`, frame `$XDG_RUNTIME_DIR/iphone-frame.jpg`,
client `$XDG_RUNTIME_DIR/iphone-client.txt` (unix time + UxPlay's `connection request
from <name> (<model>) with deviceID = <id>` line, written by `scripts/uxplay-start.sh`).
Machine config `~/.config/iphone-control/config.json` (shared with the prototype);
per-phone values (`screen_w/h`, `scale_x/y`, `gain_x/y`, `pointer_d`) in
`~/.config/iphone-control/devices/<deviceID with - for :>.json`, active one named in
`devices/active`. The phone that mirrors wins when its connection is newer than
`active`. Env overrides: `IPHONECTL_SOCKET`, `IPHONECTL_FRAME`, `IPHONECTL_CONFIG`,
`IPHONECTL_DEVICES`, `IPHONECTL_CLIENT`.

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
   animations off. The pointer is a red ring + red centre dot, ~60 pt by default
   (`pointer_d`, learned per phone; 74 pt on the owner's). Dwell off. Display Zoom Standard.
7. The big grey circle bottom right is the AssistiveTouch button, not the pointer.
8. Keyboard layout on the iPhone must be US.
9. The iPhone only sends frames when the screen changes: "no new frame" = "no change".
   But small animations (the Clock icon's second hand) stream ~21 fps constantly, so
   the frame wait counts only significantly changed frames (`settle_pixels`, auto ≈
   half a pointer ring; `1` = every frame counts).
10. The ESP32 is paired with one phone at a time; mirroring can come from another.
    Only the frames tell (setup's visibility check: no red pointer moves).

## Testing
`make check` must pass (ruff, format, shellcheck, openspec validate, mypy --strict, pytest).
On the owner's phone: safe = `status`, `ping`, `screenshot`, `where`, `point`, `bench`,
`setup` (moves only). **Never tap/click/type on the owner's phone without being asked.**
