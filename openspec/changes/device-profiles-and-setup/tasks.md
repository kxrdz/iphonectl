# Tasks

## 1. Model table and profiles

- [x] 1.1 Add `src/iphonectl/models.py` (model id -> name, portrait points; iPhone X through the current line-up, incl. SE) and verify with a test that `iPhone16,1` is iPhone 15 Pro 393x852 and every entry has a plausible size (300..500 x 600..1000)
- [x] 1.2 Add `src/iphonectl/devices.py` with the `Profile` dataclass (validation like `Config`), load/save (atomic), file naming (`:` -> `-`), the `active` marker and `IPHONECTL_DEVICES`; verify with pytest (round trip, invalid values rejected, unknown keys warned)
- [x] 1.3 Parse the client line (`connection request from <name> (<model>) with deviceID = <id>`, names with spaces and parentheses) from `iphone-client.txt`; verify with pytest using the real UxPlay 1.73.7 line and malformed lines (ignored)
- [x] 1.4 Split `Config` keys into machine vs per-phone, build the effective config (machine + profile overlay) and route `config.set` for per-phone keys to the active profile; verify with pytest and update `tests/test_config.py`

## 2. Migration and switching in the daemon

- [x] 2.1 Implement legacy-key migration (pending legacy profile used until a phone is identified; profile written before keys are removed from `config.json`); verify with pytest: the owner's current config migrates into a new `iPhone16,1` profile with `gain_x 1.192` and `pointer_d 74.4`
- [x] 2.2 Extend `ConfigFollower` to watch `config.json`, `active`, the active profile and `iphone-client.txt`; switch profile on a new client line, create a profile from the model table for a new phone, forget the tracker position on switch; verify with pytest (phone A -> B switch, new phone, no client -> last active, no profile and nothing to migrate -> clear error)
- [x] 2.3 Redirect the tracker's `on_learn` writes to the active profile only; verify with pytest that learning gain on phone A leaves `config.json` and phone B unchanged
- [x] 2.4 Make `scripts/uxplay-start.sh` pass UxPlay output through unchanged, write the connection line + timestamp atomically to `$XDG_RUNTIME_DIR/iphone-client.txt`, use `stdbuf -oL`, forward TERM/INT and return UxPlay's exit status; verify with shellcheck, a test that runs the script with a fake `uxplay` on PATH, and a manual run by the owner (by hand and via `systemctl --user start iphone-mirror`) that shows the file appears when mirroring starts

## 3. Remove fixed screen and pointer assumptions

- [x] 3.1 Remove the 393/852 defaults from `screen.py`, `frames.py` and other callers; pass the effective size everywhere; verify with `grep -rn "393\|852" src/` returning no code hits and with a screenshot test at 440x956
- [x] 3.2 Express the vision limits as fractions of `pointer_d` (equal to today's values at 60); add a `pointer_d` parameter to `tests/sim.py`; verify that the existing vision/tracker tests still pass and new sim tests at pointer sizes 40, 60, 74 and 110 point without wiggles on a normal screen
- [x] 3.3 Let `tests/sim.py` take any screen size and scale; verify with a tracker test on a simulated 402x874 phone with scale 1.6/1.5 (pointing within `tol`, off-screen targets clamped to that screen)

## 4. Calibration and setup

- [x] 4.1 Implement the visibility check (two wiggles, changed red ring required) with the three-cause error; verify with a sim test where the fake firmware moves nothing (profile unchanged, message names the ESP32 paired with another phone)
- [x] 4.2 Implement move-only calibration (find + first scale from the wiggle, centre, 8 short moves per axis for scale, 4 long moves for gain, pointer size from clean rings, 5-target bench; write values only after a pass or `--force`) as a daemon `calibrate` request with progress lines; verify with a sim test (true scale 1.6/1.5, pointer 80 pt: stored within 5 % / 10 %, bench passes) and assert the fake firmware received no CLICK, RCLICK, DOWN, UP, SCROLL, TYPE or KEY
- [x] 4.3 Add `iphonectl setup` (identify, create/update profile, `--screen WxH` for unknown models, frame/aspect/ESP32 checks with fixes, settings checklist, calibrate, bench result); verify with CLI tests against the simulated daemon for: mirror not running, aspect mismatch > 2 %, unknown model, success
- [x] 4.4 Add `iphonectl device list|show|use|forget`; verify with CLI tests (active and connected marked, `use` by name or deviceID, warning when the active profile is not the mirroring phone)
- [x] 4.5 Owner check on the real phone (moves only, no taps): run `iphonectl setup` on the iPhone 15 Pro, confirm the stored scale is close to 1.4/1.34 and `iphonectl bench 10` is as good as before the change

## 5. Interfaces and docs

- [x] 5.1 `status` reports the active phone (name, model, screen, calibrated) and the mirroring phone; `doctor` checks the active profile and calibration with fixes; verify with tests for "not calibrated" and "active != mirroring"
- [x] 5.2 MCP: build instructions from the active profile at `initialize`, add the size as text to the screenshot result, make tool descriptions model-neutral; verify with MCP tests at 393x852 and 402x874 and that no text names "iPhone 15 Pro"
- [x] 5.3 CLI help and viewer: remove model/size text from help; viewer relayouts when the size from `status` changes; verify with a help-text test and a viewer unit test of the size change
- [x] 5.4 Update README (new-user path: install, doctor, mirror, setup, bench; several phones; Display Zoom note) and CLAUDE.md (profiles, client file, no fixed model); verify the README commands match `iphonectl --help`
- [x] 5.5 Ask the owner to update the `context` in `openspec/config.yaml` so it no longer names only the iPhone 15 Pro; verify `openspec validate --all` passes

## 6. Integration

- [x] 6.1 Run `make check` (ruff, format, shellcheck, openspec validate, mypy --strict, pytest) and verify it passes
- [ ] 6.2 Owner switch test (moves only): with a second iPhone, start mirroring from it, run `iphonectl setup`, then mirror from the 15 Pro again and verify `iphonectl status` switches the profile and `iphonectl bench 5` passes on both

## Workflow follow-up

- Sync the delta specs and archive the change after implementation and the owner checks.
