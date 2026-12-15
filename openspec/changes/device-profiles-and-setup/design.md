# Design

## Context

See proposal.md for why. Current state that shapes the approach:

- `Config` is one dataclass that every part reads (`tracker`, `vision` callers,
  `device`, `screen`, `view`, `mcp`). `ConfigFollower` in the daemon reloads it
  when the file's mtime changes (checked before each request) and writes it
  when the tracker learns `gain_x/gain_y/pointer_d` (`on_learn`).
- The mirror is started by `scripts/uxplay-start.sh` via `exec uxplay ...`,
  either by hand or by the `iphone-mirror` systemd user unit. When run by hand
  there is no journal, so the daemon cannot rely on journald.
- UxPlay 1.73.7 prints, when a phone connects:
  `connection request from <name> (<model id>) with deviceID = <id>`.
  The disconnect message has not been observed yet.
- One ESP32 is paired with one phone at a time. Mirroring and BLE can be on
  different phones; nothing but the frames can tell.

## Goals / Non-Goals

**Goals:**
- Tracker, vision and action code keep reading one `Config` object; the
  profile split is invisible to them.
- Calibration is reproducible in `tests/sim.py` with non-15-Pro values.
- The owner's setup keeps working after the upgrade without running setup.

**Non-Goals:**
- Detecting Display Zoom or the pointer-size setting automatically
  (the checklist and learning cover them).
- Running two phones at once, or one ESP32 per phone.
- Detecting the disconnect (frame age already shows a stale mirror).

## Decisions

### 1. Effective config = machine config + active profile, merged in memory
`Config` keeps all fields. A new `Profile` dataclass holds the per-phone keys
(`name`, `model`, `screen_w`, `screen_h`, `scale_x`, `scale_y`, `gain_x`,
`gain_y`, `pointer_d`, `calibrated` timestamp). The follower builds the
effective `Config` by loading the machine file and overlaying the active
profile, and writes learned per-phone keys back to the profile file only.
*Alternative:* pass a `Profile` object through tracker, vision and device.
Rejected: touches every call site for no behaviour gain, and the tracker's
learning callback already gives one write path to redirect.

### 2. Files
```
~/.config/iphone-control/
  config.json                    machine: port, baud, step, delay, clickms,
                                 tol, max_iter, wiggle, single_frame, waits,
                                 settle_pixels, longpress_ms, doubletap_ms
  devices/02-00-00-AA-BB-CC.json one per phone (':' -> '-' in the file name)
  devices/active                 deviceID of the active profile (one line)
$XDG_RUNTIME_DIR/iphone-client.txt  last connection line + unix time
```
The directory stays `iphone-control` (shared with the prototype) so no path
moves. `active` is its own file so switching does not rewrite `config.json`.
Env override `IPHONECTL_DEVICES` for tests, like the existing ones.

### 3. The mirror script records the raw line; Python parses it
`uxplay-start.sh` stops using `exec`. It pipes UxPlay's output through a
`while read` loop that prints every line unchanged and, on a line containing
`connection request from`, writes that line plus a timestamp atomically
(temp file + `mv`) to `iphone-client.txt`. UxPlay runs under `stdbuf -oL`
so lines arrive at once; the script returns UxPlay's exit status
(`PIPESTATUS`) and forwards SIGTERM so systemd can stop it.
Parsing (regex, name may contain spaces and parentheses: the model id is the
last `(...)` before `with deviceID`) lives in Python, where it is unit-tested.
*Alternative:* write JSON from bash. Rejected: escaping arbitrary device
names in bash is fragile and untestable with pytest.

### 4. Model table in Python
`src/iphonectl/models.py`: `MODELS: dict[str, Model]` with name and portrait
points, from iPhone X (`iPhone10,3`) to the current line-up, including SE
models (375x667). A Python module rather than a JSON data file: no package
data to ship, typed, and mypy-checked. Entries are cross-checked by the setup
aspect check (Decision 7), so a wrong entry is caught on first use.

### 5. Switching
On each request the follower checks the mtimes of `config.json`, `active`, the
active profile and `iphone-client.txt`. A new client line with a deviceID that
differs from the active one makes that phone active (creating its profile from
the model table if needed), writes `active`, and calls the tracker's
"forget position" (as raw moves already do). Without a client line, `active`
decides. Manual `device use` writes `active`; a later *new* connection line
(newer timestamp) overrides it again, which matches "the phone that mirrors
wins".

### 6. Migration of legacy keys
If `config.json` contains any per-phone key, those values are held as a
pending legacy profile. Until a phone is identified, the effective config uses
them (so a daemon started before the mirror works as today). The first phone
identified that has no profile gets them, the profile is saved, and only then
are the keys removed from `config.json` (two atomic writes, profile first, so
a crash leaves the values in at least one place). Values equal to the old
defaults are migrated too; no guessing about which were measured.

### 7. Setup flow (`iphonectl setup`, runs through the daemon)
```
 identify ---> profile ---> observable checks ---> checklist ---> calibrate ---> bench
 (client       (create /    - frames arrive        (printed,     (moves only)   pass/fail
  line or       update;     - aspect within 2 %     user presses
  --device)     --screen    - ESP32 + BLE OK        Enter)
                WxH for     - pointer visible
                unknown)      and moving
```
Calibration runs as one daemon request (`calibrate`) holding the action lock,
so nothing else moves the pointer meanwhile. It reports progress lines that the
CLI prints.

### 8. Calibration algorithm (moves only)
1. **Find** the pointer with the existing wiggle locate. The wiggle moves a
   known number of counts, so the pair measurement already gives a first scale
   estimate per axis; use it if it is within 0.5..3 counts/pt.
2. **Centre**: closed-loop point to the screen centre with that estimate.
3. **Scale**: per axis, 8 paced moves of about 40 pt (below `LONG_MOVE`),
   alternating direction, each measured; `scale = median(counts / moved)`.
   Moves that hit an edge (measured near the border) are discarded.
4. **Gain**: per axis, 4 long moves of about 40 % of the screen size;
   `gain = median(moved_long / planned)`, clamped to 0.5..2.
5. **Pointer size**: median of the clean-ring diameters seen in 3–5.
6. **Bench** 5 random targets: pass if median error <= `tol` and none failed.
Values are written to the profile only after step 6 passes or the user
accepts a failed bench (`--force`), so an aborted run leaves the old values.
Typical time: about 30–40 moves, under a minute.

### 9. Visibility check = ESP32-on-another-phone check
Before step 1, send two wiggles and compare frames. No changed red ring in
either means "no visible pointer": stop with the three causes from the spec.
This reuses `pointer_pair_red`; no new vision code.

### 10. Vision limits relative to `pointer_d`
Replace the point constants in `vision.py` with fractions of `pointer_d`,
chosen so that they equal today's values at `pointer_d = 60`:
dot size `0.10d .. 0.27d` (6..16), dot/ring centre tolerance `0.05d` (3),
minimum ring radius `0.25d` (15), dot cut-off `0.23d` (14), band
`max(6, 0.1d)`. Histogram bin width stays 3 pt (resolution, not shape).
`tests/sim.py` gets a `pointer_d` parameter; tests run at 40, 60, 74 and 110.

### 11. Interfaces
- `screen.screenshot`, `frames` and `geometry` lose their 393/852 defaults;
  callers pass the effective size.
- MCP: `instructions` are built at `initialize` from the active profile; the
  screenshot result adds a text part with the size. Tool descriptions say
  "the active phone's size" (clients cache tool lists).
- Viewer: re-reads the size from `status` every few seconds and relayouts when
  it changes.
- `status` gains `device: {name, model, screen, calibrated}` and `mirroring:
  {name, model, device_id}`; `doctor` checks active profile and calibration.
- `iphonectl config <per-phone key> v` writes the active profile.

## Risks / Trade-offs

- [Display Zoom changes the points (15 Pro zoomed is 375x812, same aspect)]
  → checklist item "Display Zoom: Standard"; `setup --screen WxH` override;
  documented in README.
- [Model table entries wrong or missing for new phones] → aspect check in
  setup; unknown model asks for the size once; table is one small file to
  extend.
- [UxPlay changes its connection message] → unrecognised lines are ignored,
  the last active profile keeps working; a test pins the known format.
- [Piping UxPlay's output changes buffering or signal handling] → `stdbuf
  -oL`, trap and forward TERM/INT, return UxPlay's status; manual check under
  systemd and by hand.
- [Mirroring phone != BLE phone after a switch] → visibility check in setup;
  during normal use the tracker already fails with "pointer not found";
  doctor/status warn when the active profile is not the mirroring phone.
- [Prototype in `~/repos/iphone-control` reads the same `config.json`] → after
  migration it falls back to its own defaults (393x852, 1.4/1.34), which equal
  the migrated values except gain and pointer size. Acceptable: the prototype
  is reference only.
- [Calibration on a busy screen (animations, red content)] → setup asks for
  the home screen; edge hits and outliers are dropped via medians.

## Migration Plan

1. Ship with automatic migration (Decision 6); no manual step for the owner.
2. Owner check after upgrade: `iphonectl status` shows the 15 Pro profile with
   the old values; `iphonectl bench 10` matches the earlier results.
3. Rollback: the old version ignores `devices/` and uses defaults for the
   removed keys; restore them with `iphonectl config` or from the profile file.
