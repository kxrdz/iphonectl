# Tasks

## 1. Setting

- [x] 1.1 Add `settle_pixels: int = 0` to `Config` (comment: 0 = auto from `pointer_d`), validation `0 <= settle_pixels <= 50000`, and `Config.settle_threshold()` returning `settle_pixels or round(2 * math.pi * pointer_d)`; verify with new cases in `tests/test_config.py` (default threshold 377 at `pointer_d` 60, follows `pointer_d`, fixed value wins, `-1` and `50001` rejected, old config file without the key loads) and `uv run pytest tests/test_config.py`
- [x] 1.2 Add `settle_pixels` to the README settings table (0 = auto ≈ half a pointer ring; `1` = old behaviour) and update the "Speed" table row and tuning hint; verify `iphonectl config settle_pixels 1` and `iphonectl config settle_pixels 0` work as written against a temp config (`IPHONECTL_CONFIG=... uv run iphonectl config settle_pixels 1`)

## 2. Content-based settling in frames.py

- [x] 2.1 Add `changed_pixels(a, b) -> int` (pixels whose max per-channel absolute difference exceeds `PIXEL_DELTA = 32`) to `frames.py`; verify with unit tests in `tests/test_frames.py` (identical images → 0, noise of ±20 → 0, a 10×10 patch → 100)
- [x] 2.2 Extend `FrameSource.wait_settled` with `change_px: int | None = None` and `size`: track `t_change` and `changed_after_action` per design decisions 2–4, decode and diff outside the condition lock, `None` keeps arrival-only behaviour; verify the four existing `wait_settled` tests still pass unchanged
- [x] 2.3 Add `tests/test_frames.py` cases with `change_px` set: (a) small changes streamed every 50 ms plus one big change → returns ~`quiet` after the big change, well before `max_wait`; (b) big changes streamed → ends at `max_wait`; (c) `expect_change` with only small changes → ends at `max_wait`; (d) static screen (one big change, then nothing) → same end time as with `change_px=None`; verify `uv run pytest tests/test_frames.py`
- [x] 2.4 Measure decode + diff time of one 1920×1080 JPEG frame at point resolution in a test that asserts a generous bound (< 60 ms) and prints the time; verify `uv run pytest tests/test_frames.py -s` and note the number in the change summary

## 3. Tracker and simulator

- [x] 3.1 Pass `cfg.settle_threshold()` and `(screen_w, screen_h)` from `PointerTracker._settled()` to `wait_settled`; verify the existing `tests/test_tracker.py` and `tests/test_daemon.py` pass unchanged
- [x] 3.2 Add the optional animation to `tests/sim.py` (`SimPhone(animation=True)`: 10×10 grey patch moving around (160, 520), re-published at 20 fps by a daemon thread, render under a lock, `stop()`); verify the sim still starts and stops cleanly in the tests below (no thread left running: `threading.active_count()` back to its start value)
- [x] 3.3 Add a tracker test with the animation and the **default** `Config` (no `fast_timing`): record every `wait_settled` duration (wrapping the frame source), run `go_to` to 3 targets, assert each wait < 0.6 s (half of `max_wait`), each result error ≤ `tol` and the simulated real position within `tol + 2`; verify `uv run pytest tests/test_tracker.py`
- [x] 3.4 Add the same test with `settle_pixels = 1` asserting that waits hit `max_wait` (shows the old behaviour and that the test detects the problem); verify `uv run pytest tests/test_tracker.py`
- [x] 3.5 Update `CLAUDE.md` gotcha 9: the iPhone sends frames only on change, but small animations (Clock icon) stream frames constantly, so the wait counts only significantly changed frames (`settle_pixels`); verify by reading the diff

## 4. Integration

- [x] 4.1 Run `make check` (ruff, ruff format, shellcheck, `openspec validate --all --strict`, mypy --strict, pytest) and verify it passes
- [x] 4.2 Owner, on the phone (moves only, no taps): restart the daemon, run `iphonectl config max_wait 1.2` (back to default), show the home screen with the Clock icon visible, run `iphonectl bench 8`; verify the median time is clearly under 1.5 s and median/max error stay about as before (3 pt / ~5 pt). If it is still slow, report the output so `PIXEL_DELTA` or `settle_pixels` can be tuned

## 5. Pointer measurement robust against changing red icons (found in 4.2)

- [x] 5.1 On the phone, `bench` failed (27–48 pt off) and `pointer_d` drifted to ~100: red app icons in a home-screen folder change when the pointer hovers over it and merged into the ring's box. Add `vision.find_dot` (centre dot verified by the ring around it), `vision.fit_ring` (circle fit, fallback when the dot is merged) and `vision.ring_centre`; use them in `pointer_moved`, `find_ring` and the wiggle; verify by replaying the five recorded phone wiggles (dot or fit within 0.5 pt of each other; the contaminated ones moved back by 12–15 pt)
- [x] 5.2 Learn `pointer_d` only from a clean ring (`vision.clean_ring`: square box inside the screen, dot at its centre); verify with tests in `tests/test_vision.py` (icon touching the ring, dot merged with an icon, single frame next to a changing icon) and a sim test `SimPhone(hover_icon=...)` in `tests/test_tracker.py` that fails with the old code and passes with the new
- [x] 5.3 Learn the size from the ring measured around the dot (`Dot.ring_d`), and only if the box agrees within 4 pt (a box enlarged evenly on all sides stayed square and centred and taught ~92 pt on the phone); verify with `tests/test_vision.py` (square but too large box: old check learns, new does not)
- [x] 5.4 Run `make check` and, on the phone (moves only), `iphonectl bench 8` and `iphonectl where` ×4; verify no failures and that `pointer_d` moves towards the real ring size (78 → 74.4, ring ≈ 73 pt)

## Workflow follow-up

- Archive the change with `/openspec-archive-change` after the owner's bench run is accepted, so the main `pointer-control` spec gets the new requirement text.
