# iphonectl

Control a real iPhone from a Linux PC: see its screen and tap, swipe and type on
it, as a human (viewer window) or as an AI agent (CLI, Python, MCP).
No Mac, no Apple ID, no WebDriverAgent.

```
iPhone ──AirPlay mirroring──► UxPlay ──► $XDG_RUNTIME_DIR/iphone-frame.jpg (every frame)
iPhone ◄──Bluetooth LE HID─── ESP32 ◄──USB serial── iphonectl daemon ◄──unix socket── CLI / viewer / MCP / Python
```

The ESP32 is a Bluetooth mouse and keyboard ("ESP32-Maus"). iOS shows a pointer
because AssistiveTouch is on. Mouse movement is relative and accelerated, so the
daemon watches the pointer in the mirrored frames and corrects in a closed loop.

## Requirements

- Linux with [uv](https://docs.astral.sh/uv/), [UxPlay](https://github.com/FDH2/UxPlay)
  (Arch: `yay -S uxplay`), your user in the serial device's group (`uucp` on Arch).
- ESP32 DevKit flashed with `firmware/` (`make firmware-upload`, daemon stopped).
- iPhone settings:
  - Bluetooth: pair **ESP32-Maus**.
  - Accessibility → Touch → AssistiveTouch: **on**, Dwell **off**.
  - Accessibility → Pointer Control: colour **Red**, Increase Contrast **on**,
    Automatically Hide Pointer **off**, Pointer Animations **off**.
  - Hardware keyboard layout: **US** (otherwise y/z and symbols are wrong).

## Install

```
./scripts/install.sh          # venv, ~/.local/bin/iphonectl, systemd user units (not enabled)
iphonectl doctor              # checks everything and prints fixes
```

## Use

```
scripts/uxplay-start.sh       # mirror; then iPhone: Control Centre → Screen Mirroring → iPhone-Spiegel
iphonectl daemon              # or: systemctl --user enable --now iphone-hid

iphonectl status
iphonectl screenshot shot.png --points --grid 50   # pixel = tap coordinate
iphonectl tap 196 426
iphonectl doubletap 196 426
iphonectl longpress 60 120 [ms]
iphonectl swipe 196 600 0 -300                     # scroll content up
iphonectl scroll -5
iphonectl type "hello world"
iphonectl key ENTER            # also ESC, TAB, BACKSPACE, arrows, GUI+H (home), GUI+SPACE (search)
iphonectl rclick 196 426       # AssistiveTouch menu
iphonectl release              # emergency: let go of all buttons and keys
iphonectl view                 # window: click=tap, hold=long press, Ctrl+click=double tap,
                               #         drag=swipe, right click=menu, wheel=scroll, keys=type
iphonectl bench 10             # pointing speed and accuracy (moves only, no clicks)
iphonectl config [key [value]]
```

Coordinates are iPhone **points**: origin top left, portrait, **393 × 852**.
Add `--json` before the command for machine-readable output.

### Claude / MCP

```
claude mcp add iphone -- iphonectl mcp
```
Tools: `screenshot`, `tap`, `double_tap`, `long_press`, `swipe`, `scroll`,
`type_text`, `press_key`, `status`. See [AGENT.md](AGENT.md) for agent rules.

### Python

```python
from iphonectl.client import Client

phone = Client()
phone.tap(196, 426)
phone.type_text("hello")
phone.key("ENTER")
```

## Speed

The time of a tap goes to waiting for Bluetooth and AirPlay, not to computing
(detection takes milliseconds), so the work went into waiting less:

| | prototype | iphonectl |
|---|---|---|
| CLI start | Python + numpy + Pillow on every call | stdlib-only client; daemon keeps state |
| frame pipeline | `videorate` 10 fps, can hold the newest frame back | every frame (iPhone sends only changes) |
| frame wait | fixed 0.35 s | adaptive: floor 0.15 s, then 0.10 s without a significantly changed frame (small animations such as the Clock icon do not count) |
| measuring the pointer | wiggle (2 moves + 2 waits) after most moves | single frame; wiggle only as fallback |
| blob search | Python flood fill | scipy labelling |

Measure on your phone with `iphonectl bench 20`, then tune:
`iphonectl config latency_floor 0.1`, `iphonectl config quiet 0.08`. If `bench`
shows errors or many wiggles, raise them again. If moves take about `max_wait`
although only a small animation is on screen, raise `settle_pixels` (e.g.
`iphonectl config settle_pixels 600`); `iphonectl config settle_pixels 1` restores
the old behaviour (every changed frame counts), `0` goes back to automatic.

## Settings (`~/.config/iphone-control/config.json`)

| key | default | meaning |
|---|---|---|
| `port` | `auto` | ESP32 serial device; `auto` = stable /dev/serial/by-id link |
| `scale_x`, `scale_y` | 1.4, 1.34 | mouse counts per point (short moves) |
| `gain_x`, `gain_y` | learned | overshoot of long moves (≥ 60 pt) |
| `step`, `delay`, `clickms` | 10, 15, 60 | firmware pacing; changing step/delay changes the scales |
| `tol`, `max_iter` | 8, 6 | accepted error in points, corrections before giving up |
| `latency_floor`, `quiet`, `max_wait` | 0.15, 0.10, 1.2 | frame wait in seconds |
| `settle_pixels` | 0 (auto) | changed pixels that make a frame count as a change in the frame wait; 0 = auto ≈ half a pointer ring (377 at 60 pt), `1` = old behaviour (every changed frame) |
| `single_frame` | true | measure from one frame before falling back to a wiggle |
| `pointer_d` | 60 (learned) | pointer diameter in points |
| `wiggle` | 120 | counts for the fallback wiggle |
| `longpress_ms`, `doubletap_ms` | 800, 120 | action timing |

## Development

```
make check      # ruff, ruff format, shellcheck, openspec validate, mypy --strict, pytest
make firmware   # build the ESP32 firmware
```
Tests run without hardware: `tests/sim.py` simulates the iPhone screen (pointer
ring, acceleration, latency) and the ESP32 firmware.

Behaviour is specified with [OpenSpec](https://github.com/Fission-AI/OpenSpec) in
`openspec/specs/`. Propose changes with `/openspec-propose` before coding.
