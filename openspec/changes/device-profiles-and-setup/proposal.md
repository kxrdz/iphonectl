# Proposal

## Why

iphonectl only works on the owner's iPhone 15 Pro. Its screen size (393x852 pt),
mouse scale (1.4 / 1.34 counts per point) and pointer-shape limits are hard-coded
defaults or were measured by hand once. Anyone who clones the repo, or the owner
with a second phone, has to know which values to change and how to measure them.
UxPlay already reports which phone connects (`connection request from <name>
(<model id>) with deviceID = <id>`), so the system can tell phones apart and
keep a calibrated profile for each one.

## What Changes

- The repo ships a **model table** that maps iPhone model identifiers
  (e.g. `iPhone16,1`) to a model name and screen size in points. There are no
  device values in the code any more. A model missing from the table asks for
  its size once.
- **Device profiles**: one file per phone, keyed by the AirPlay deviceID, holds
  the per-phone values (display name, model, screen size, scale, gain, pointer
  size). The machine-wide config keeps machine values (serial port, firmware
  pacing, frame waits, tolerances). **BREAKING** for the config file:
  `screen_w`, `screen_h`, `scale_x`, `scale_y`, `gain_x`, `gain_y` and
  `pointer_d` move into the device profile. The owner's current values are
  migrated automatically into the first profile.
- The mirror script records the **connected client** (name, model id,
  deviceID) in a runtime state file. The daemon switches to that phone's
  profile automatically. `iphonectl device list|use|show|forget` covers
  manual control.
- New **`iphonectl setup`** command: a guided setup per phone. It identifies the
  phone, checks the parts it can see (mirror frames, frame aspect matches the
  model, red pointer visible and moving with the ESP32), prints a checklist for
  the iPhone settings it cannot see, then **calibrates by moving only** (no
  click, tap or typing): it measures scale, gain and pointer size and finishes
  with a short benchmark. It also detects that the ESP32 is paired with a
  different phone than the one mirroring.
- Pointer recognition limits that are fixed in points today (dot size 6–16 pt,
  ring radius at least 15 pt, 6 pt ring band) become proportional to the
  learned pointer size, so other pointer-size settings work.
- CLI help, MCP instructions and the MCP screenshot use the active phone's model
  and size instead of the fixed "iPhone 15 Pro, 393 x 852".

Out of scope: landscape orientation, iPad, several ESP32s or simultaneous
phones (one phone is controlled at a time).

## Capabilities

### New Capabilities
- `device-setup`: identifying the connected phone, the model table, device
  profiles and switching between them, and the guided setup with move-only
  calibration.

### Modified Capabilities
- `screen-capture`: the phone crop and point screenshots use the active
  profile's screen size instead of a fixed 393:852.
- `pointer-control`: scale and gain are per phone and stored in the profile;
  pointer recognition limits follow the learned pointer size; the learned
  overshoot is stored in the device profile instead of the config file.
- `control-interfaces`: new `setup` and `device` commands; the configuration
  is split into a machine config and device profiles; status, doctor and MCP
  report and use the active phone; the MCP screenshot has the active phone's
  size.

## Impact

- Code: `config.py` (split, migration), new `devices.py` (model table, profiles,
  client state), `daemon.py` (profile follower, switching), `tracker.py` and
  `vision.py` (per-profile values, proportional limits), `screen.py`,
  `frames.py`, `geometry.py` users (no 393x852 defaults), `cli.py`, `mcp.py`,
  `doctor.py`, `view.py`, new calibration routine (in `tracker.py` or a new
  `calibrate.py`).
- Scripts: `scripts/uxplay-start.sh` parses UxPlay output and writes
  `$XDG_RUNTIME_DIR/iphone-client.json`; it must keep passing UxPlay's output
  through and keep UxPlay's exit status.
- Files: `~/.config/iphone-control/devices/<deviceID>.json` and an `active`
  marker; the machine config stays at `~/.config/iphone-control/config.json`.
- Tests: `tests/sim.py` gains configurable models and pointer sizes; new tests
  for the model table, profiles, migration, switching and calibration.
- Docs: README and CLAUDE.md lose the "iPhone 15 Pro" assumption and describe
  the setup.
