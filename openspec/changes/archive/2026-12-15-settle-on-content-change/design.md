# Design

## Context

See proposal.md (Why). Current state:

- `FrameWatcher` polls the UxPlay JPEG and publishes raw bytes with their write
  time; decoding is lazy (`Frame.points()` crops, resizes to 393×852 and caches).
- `FrameSource.wait_settled(t_action, latency_floor, quiet, max_wait,
  expect_change)` looks only at frame arrival times. It holds the condition lock
  while it evaluates and sleeps on the condition until the next moment the result
  could change.
- `PointerTracker._settled()` is the only caller. Every frame it gets back is
  turned into points anyway (`_pts`) for the measurement, so the newest frame of
  a wait is always decoded.
- Measured on the phone: first frame ~0.05 s after `MOVE` returns; frame gaps
  ≤ 0.11 s while streaming; a moving 60 pt pointer changes ~1500 px at point
  resolution per frame, the Clock icon's second hand ~180 px.

## Goals / Non-Goals

**Goals:**
- A wait ends shortly after the pointer stops, even while small animations stream frames.
- No CPU cost while no wait is running; little cost during a wait.
- Identical timing on a static screen; old behaviour reachable by a setting.

**Non-Goals:**
- Masking known animated regions (e.g. learning where the clock is).
- Speeding up waits while a large animation or video plays (still capped by `max_wait`).
- Changing the defaults of `latency_floor`, `quiet`, `max_wait`.

## Decisions

### 1. Significance = changed-pixel count between consecutive frames, at point resolution
A pixel counts as changed if its largest per-channel absolute difference exceeds
`PIXEL_DELTA = 32` (a module constant; ignores h264/JPEG re-encoding noise on
static content). A frame is significant if `changed >= threshold`.
Comparison uses the cached `Frame.points()` image (393×852 int16, ~1 ms of numpy).

*Alternatives:* a separate downscaled/greyscale or Pillow draft-mode decode
would be cheaper per frame, but the newest frame needs full point resolution for
the measurement anyway, so the final frame would be decoded twice. Comparing
against the pre-action frame (instead of the previous one) would let slow
animations accumulate past the threshold over a long wait.

### 2. Compare each frame with the previous frame the waiter examined
The baseline is the newest frame at the start of the wait (the frame before the
action). For each newer frame the waiter sees, it compares with the last frame
it examined. If several frames arrive while it is decoding, it jumps to the
newest one; the skipped changes are included in that diff, so nothing is missed.

### 3. Timing rule, otherwise as today
State inside one wait: `t_change` = write time of the newest significant frame
(initialised to the baseline frame's time, which keeps today's "quiet after the
last frame" semantics on a static screen) and `changed_after_action`.
Return when `now >= t_action + latency_floor`, `now - t_change >= quiet` and
(`changed_after_action` or not `expect_change`); always return the newest frame
at `t_action + max_wait`. The newest frame is returned even if it was
insignificant (it is the most current picture). On a static screen every new
frame is a real change, so `t_change` equals the newest frame's time and the
result is the same as today.

### 4. Decode outside the lock
`wait_settled` takes a snapshot of the newest frame under the condition lock,
releases it to call `points()` and diff, then re-acquires it to wait. This keeps
the watcher thread publishing without delay. Frames are only decoded by the
waiting thread, so with no wait running nothing is decoded (requirement: no
constant CPU cost).

### 5. API and setting
- `wait_settled(..., change_px: int | None = None, size: tuple[int, int] = (393, 852))`.
  `None` = arrival-only behaviour (no decoding); existing callers and tests keep
  working unchanged.
- `Config.settle_pixels: int = 0`, validated `0..50000`; `0` = auto.
  `Config.settle_threshold()` returns `settle_pixels or round(2 * math.pi * pointer_d)`
  (half the outline of a ring with a 4 pt stroke: 377 px at 60 pt — about 2× the
  clock hand, 1/4 of a moving pointer). Auto follows the learned `pointer_d`.
- `PointerTracker._settled()` passes `cfg.settle_threshold()` and the screen size.

*Alternative:* a separate "disabled" value (e.g. `-1`). Rejected: `1` already
means "every differing frame counts", which is the old behaviour in effect.

### 6. Simulator animation
`SimPhone(animation=True)` starts a daemon thread that moves a 10×10 grey patch
back and forth around (160, 520) (like the Clock icon) and re-publishes the
rendered frame at 20 fps; `stop()` ends it. Rendering takes a lock so pointer
moves and animation frames do not interleave. The patch is not red, so it
cannot be taken for the pointer.

### 7. Baseline from a short frame history
`FrameSource` keeps the last 8 frames; the wait's baseline is the newest frame
written at or before `t_action`. Without it, an animation frame that arrives
between the action and the start of the wait became the baseline, counted as a
change, and could end the wait before the pointer's frame (found by a test).

### 8. Position from the centre dot (found during the bench on the phone)
Hovering over a home-screen folder dims it, so red app icons in it change and
their changed red pixels merge into the ring's bounding box (seen: 73×102 pt
boxes, centres 12–15 pt off, `pointer_d` learned up to ~100). The pointer's red
centre dot is a filled ~10 pt disc at the ring's centre; a candidate counts as
the dot only if a ring of red pixels lies around it at one radius. If the dot
itself merged with red content, a circle fit (the centre that puts the most red
pixels on one circle, 2 pt grid then 0.5 pt) is the fallback, then the bounding
box as before. The pointer size is learned from the ring's diameter measured around the dot,
and only if the bounding box is square, centred on the dot and of that size
(a box enlarged evenly on all sides passed the first two checks on the phone). Cost: the dot test ~1 ms; the circle fit 25–70 ms, only when no dot is found.

## Risks / Trade-offs

- [Pointer still creeping by ~1 pt when the wait ends: such a frame is below the
  threshold] → The measurement uses the newest frame anyway and the closed loop
  corrects; `tol` is 8 pt. Verified by the sim test and `bench` accuracy.
- [An animation larger than the threshold (video, scrolling ticker)] → Same as
  today: the wait ends at `max_wait`. No regression.
- [Decode + diff (~10–20 ms per 1080p frame) during a wait at ~21 fps] → Only
  during waits; if the waiter falls behind it skips to the newest frame. A test
  task measures the per-frame cost.
- [`PIXEL_DELTA` too low on real h264 noise, so static frames count as changes]
  → Static screens send no frames, so noise only matters during animations;
  tune the constant if `bench` stays slow (see Open Questions).

## Migration Plan

New optional config key with a default; existing config files load unchanged.
Rollback without a code change: `iphonectl config settle_pixels 1`.

## Open Questions

- Whether `PIXEL_DELTA = 32` is right for the real mirror's compression noise.
  Only `bench` on the phone can tell; changing it does not affect the spec or tasks.
