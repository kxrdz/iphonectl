# Proposal

## Why

The frame wait treats "no new frame for `quiet` seconds" as "settled". On the
real phone (measured 2026-12-15) any animation, even the Clock icon's second hand
on the home screen (~180 changed pixels), keeps the mirror streaming at ~21 fps,
so every wait runs to `max_wait` (1.2 s). `iphonectl bench 8` then shows good
accuracy (median 3 pt, max 5.2 pt, no wiggles after the first search) but takes
1–3.5 s per move instead of under 1 s. Small, constant animations are normal on
iOS, so "settled" has to mean "the content stopped changing significantly".

## What Changes

- "Settled" now means: no frame that differs **significantly** from its
  predecessor for `quiet` seconds. A frame is significant if more than a pixel
  threshold of its pixels changed (compared at iPhone point resolution). Frames
  below the threshold (small animations, compression noise) count as quiet.
- New setting `settle_pixels` (integer). `0` (default) = automatic, derived from
  the pointer size `pointer_d` (about half a pointer ring: `round(2·π·pointer_d)`,
  377 px for the default 60 pt pointer). A positive value is a fixed threshold;
  `1` restores the old behaviour (every changed frame counts).
- After a pointer move, the wait requires at least one **significant** frame
  after the action (before: any new frame). A pointer pinned at an edge still
  ends at `max_wait`.
- Frames are decoded and compared only while a wait is running, not for every
  frame all the time.
- Unchanged: latency floor, quiet time, maximum wait and their defaults; without
  animation on screen, waits end at the same time as before.
- Simulator (`tests/sim.py`) gets an optional small background animation, so the
  behaviour is tested without hardware.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `pointer-control`: requirement "Adaptive frame wait" changes its definition of
  "quiet" from "no new frame" to "no significantly changed frame", adds the pixel
  threshold setting, and gains scenarios for a small animation, a playing video
  and a static screen.

## Impact

- Code: `src/iphonectl/frames.py` (`FrameSource.wait_settled`, frame
  comparison), `src/iphonectl/config.py` (new key `settle_pixels` + validation),
  `src/iphonectl/tracker.py` (passes the threshold and screen size to the wait).
- Docs: README settings table and "Speed" section; `CLAUDE.md` gotcha 9
  ("no new frame" = "no change") gets the animation caveat.
- Tests: `tests/sim.py` (animation), `tests/test_frames.py`, `tests/test_tracker.py`,
  `tests/test_config.py`.
- Config file: one new optional key; old config files load unchanged.
- No new dependencies, no firmware or protocol change, no clicks or typing on
  the phone (verification uses `iphonectl bench`, which only moves the pointer).
