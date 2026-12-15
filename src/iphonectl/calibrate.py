"""Move-only calibration of the active phone: scale, gain and pointer size.

Runs in the daemon under the action lock and only sends MOVE commands: no
click, tap, scroll or typing. Steps:
1. visibility: two wiggles must show a red pointer that moved (else the ESP32
   drives another phone, AssistiveTouch is off or the pointer is not red); the
   wiggle also gives a first scale and pointer size;
2. centre the pointer;
3. scale per axis: 8 short paced moves (about 40 pt; the new centre dot must
   not land on the old ring), median of counts/moved;
4. gain per axis: 4 long moves (about 40 % of the screen), median moved/planned;
5. pointer size: median of the clean rings seen in 3-4;
6. benchmark: 5 random targets, pass if none failed and the median error <= tol.
The caller stores the values only after a pass (or when forced).
"""

from __future__ import annotations

import random
import statistics
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import vision
from .frames import Frame, VisionError
from .geometry import clamp
from .tracker import PointerTracker

SHORT_MOVE = 40.0  # points, below LONG_MOVE: pure scale, no gain
LONG_FRACTION = 0.4  # long moves: this part of the screen size
SHORT_MOVES = 8
LONG_MOVES = 4
EDGE = 2.0  # a pointer this close to the border may have been stopped by it
VALUES = ("scale_x", "scale_y", "gain_x", "gain_y", "pointer_d")

NOT_VISIBLE = (
    "no red pointer moved in the mirror. Likely causes: (1) the ESP32 is paired with "
    "a different phone than the one mirroring: on this iPhone open Settings -> "
    "Bluetooth and connect 'ESP32-Maus' (forget it on the other phone); "
    "(2) AssistiveTouch is off: Settings -> Accessibility -> Touch -> AssistiveTouch; "
    "(3) the pointer colour is not Red: Settings -> Accessibility -> Pointer Control -> "
    "Colour: Red"
)


def short_move(pointer_d: float) -> float:
    """Length of the short moves for the scale: below LONG_MOVE, and such that the
    new centre dot is not on the old ring (it would not count as changed)."""
    outside = (0.5 + 1 / 12) * pointer_d + 3  # beyond the old ring and the dot
    if outside <= SHORT_MOVE:
        return SHORT_MOVE
    if outside <= 55:
        return outside
    return max(20.0, 0.35 * pointer_d - 3)  # inside the old ring


class CalibrationError(VisionError):
    """Calibration could not measure what it needs; nothing was stored."""


Progress = Callable[[str], None]


@dataclass
class Samples:
    scale: tuple[list[float], list[float]] = field(default_factory=lambda: ([], []))
    gain: tuple[list[float], list[float]] = field(default_factory=lambda: ([], []))
    diameters: list[float] = field(default_factory=list)


class Calibrator:
    def __init__(self, tracker: PointerTracker, progress: Progress | None = None) -> None:
        self.trk = tracker
        self.cfg = tracker.cfg
        self.say: Progress = progress or (lambda msg: None)
        self.samples = Samples()

    # ------------------------------------------------------------ helpers
    def _near_edge(self, p: tuple[float, float]) -> bool:
        c = self.cfg
        return not (EDGE < p[0] < c.screen_w - 1 - EDGE and EDGE < p[1] < c.screen_h - 1 - EDGE)

    def _ring_size(self, ref: Frame | None, f: Frame, at: tuple[float, float]) -> None:
        """Remember the pointer diameter at `at` if the ring is clean in frame f."""
        if ref is None or ref is f:
            return
        d = vision.measure_ring(self.trk._pts(f), self.trk._pts(ref), at, self.cfg.pointer_d)
        if d is not None:
            self.samples.diameters.append(d)

    def _step(
        self, axis: int, counts: int, expect_pt: float, dist: float
    ) -> tuple[tuple[float, float], tuple[float, float], bool]:
        """Move `counts` along `axis`; (from, to, measured without a wiggle)."""
        trk = self.trk
        p = trk.pos
        assert p is not None
        ref = trk.pos_frame
        dx, dy = (counts, 0) if axis == 0 else (0, counts)
        expect = (p[0] + expect_pt, p[1]) if axis == 0 else (p[0], p[1] + expect_pt)
        expect = (
            clamp(expect[0], 0, self.cfg.screen_w - 1),
            clamp(expect[1], 0, self.cfg.screen_h - 1),
        )
        trk._move(dx, dy)
        f = trk._settled()
        q = trk._measure(ref, f, expect, dist)
        if q is None:
            q = trk.locate(hint_x=expect[0])
            return p, q, False
        self._ring_size(ref, f, q)
        trk._remember(q, f)
        return p, q, True

    # ------------------------------------------------------------ steps
    def check_visible(self) -> tuple[float, float]:
        """Two wiggles; the pointer must be a red ring that moved. Gives a first
        scale (counts per point, gain included) and pointer size."""
        trk, c = self.trk, self.cfg
        counts = trk.wiggle_counts()
        best: tuple[float, float, float, Frame] | None = None  # moved, x, y, frame
        size: float | None = None
        for direction in (1, -1):
            trk.stats.wiggles += 1
            trk._move(direction * counts, 0)
            b = trk._settled()
            trk._move(-direction * counts, 0)
            f = trk._settled()
            bp, fp = trk._pts(b), trk._pts(f)
            pair = vision.pointer_pair_red(bp, fp, -direction, c.pointer_d)
            if pair is None:
                continue
            old, new = pair
            # A horizontal wiggle keeps the ring's full height even when the two
            # rings overlap; the ring measured around a clean dot is better.
            guess = clamp(float(new.h), 20, 150)
            (x, y), dot = vision.ring_centre(fp, bp, new, guess)
            if dot is not None and vision.clean_ring(new, dot, c.screen_w, c.screen_h, guess):
                size = dot.ring_d
            elif size is None and new.y0 > 0 and new.y1 < c.screen_h:
                size = guess
            moved = abs(new.x - old.x)
            if best is None or moved > best[0]:
                best = (moved, x, y, f)
        if best is None:
            raise CalibrationError(NOT_VISIBLE)
        moved, x, y, f = best
        trk._remember((x, y), f)
        est = counts / moved if moved > 0 else 0.0
        if 0.5 <= est <= 3:
            ratio = c.scale_y / c.scale_x
            c.scale_x, c.scale_y = round(est, 3), round(est * ratio, 3)
        if size is not None and 20 <= size <= 150:
            c.pointer_d = round(size, 1)
        self.say(
            f"pointer visible at ({x:.0f}, {y:.0f}); first guess: scale {c.scale_x:.2f}, "
            f"pointer {c.pointer_d:.0f} pt"
        )
        return x, y

    def measure_scale(self, axis: int) -> float:
        c = self.cfg
        key = ("scale_x", "scale_y")[axis]
        samples = self.samples.scale[axis]
        step = short_move(c.pointer_d)
        for i in range(SHORT_MOVES):
            sign = 1 if i % 2 == 0 else -1
            scale = float(getattr(c, key))
            counts = round(sign * step * scale)
            p, q, clean = self._step(axis, counts, sign * step, step)
            moved = (q[axis] - p[axis]) * sign
            if clean and moved > 0.25 * step and not (self._near_edge(p) or self._near_edge(q)):
                samples.append(abs(counts) / moved)
                setattr(c, key, round(statistics.median(samples), 3))  # keep the step length
        if len(samples) < SHORT_MOVES // 2:
            raise CalibrationError(
                f"could not measure {key}: only {len(samples)} of {SHORT_MOVES} short moves "
                "were measured. Use a calm screen (the home screen) and try again"
            )
        value = round(statistics.median(samples), 3)
        setattr(c, key, value)
        self.say(f"{key} = {value:.3f} counts per point ({len(samples)} moves)")
        return value

    def measure_gain(self, axis: int) -> float:
        c = self.cfg
        key = ("gain_x", "gain_y")[axis]
        size = (c.screen_w, c.screen_h)[axis]
        scale = float(getattr(c, ("scale_x", "scale_y")[axis]))
        planned = LONG_FRACTION * size
        samples = self.samples.gain[axis]
        for sign in (1, -1, -1, 1)[:LONG_MOVES]:  # centre -> out -> centre -> out -> centre
            gain = float(getattr(c, key))
            counts = round(sign * planned * scale)
            p, q, _clean = self._step(axis, counts, sign * planned * gain, planned)
            moved = (q[axis] - p[axis]) * sign
            if moved > 0 and not (self._near_edge(p) or self._near_edge(q)):
                samples.append(moved / planned)
                setattr(c, key, round(clamp(statistics.median(samples), 0.5, 2), 3))
        if len(samples) < 2:
            raise CalibrationError(
                f"could not measure {key}: the long moves hit the screen edge or were lost"
            )
        value = round(clamp(statistics.median(samples), 0.5, 2), 3)
        setattr(c, key, value)
        self.say(f"{key} = {value:.3f} (long moves of {planned:.0f} pt)")
        return value

    def measure_pointer(self) -> float:
        c = self.cfg
        d = self.samples.diameters
        if d:
            c.pointer_d = round(clamp(statistics.median(d), 20, 150), 1)
            self.say(f"pointer_d = {c.pointer_d:.1f} pt ({len(d)} clean rings)")
        else:
            self.say(f"pointer_d = {c.pointer_d:.1f} pt (no clean ring seen; kept)")
        return c.pointer_d

    def bench(self, n: int, seed: int | None) -> dict[str, Any]:
        c, trk = self.cfg, self.trk
        rnd = random.Random(seed)
        errors: list[float] = []
        failed = 0
        for i in range(n):
            margin = 40.0
            tx = rnd.uniform(margin, c.screen_w - margin)
            ty = rnd.uniform(margin + 40, c.screen_h - margin - 40)
            try:
                r = trk.go_to(tx, ty)
                errors.append(r.error)
                self.say(f"bench {i + 1}/{n}: ({tx:.0f}, {ty:.0f}) error {r.error:.1f} pt")
            except VisionError as e:
                failed += 1
                self.say(f"bench {i + 1}/{n}: ({tx:.0f}, {ty:.0f}) FAILED: {e}")
        median = round(statistics.median(errors), 1) if errors else None
        passed = failed == 0 and median is not None and median <= c.tol
        return {
            "n": n,
            "failed": failed,
            "error_median": median,
            "error_max": round(max(errors), 1) if errors else None,
            "tol": c.tol,
            "passed": passed,
        }

    # ------------------------------------------------------------ all
    def run(self, bench_n: int = 5, seed: int | None = None) -> dict[str, Any]:
        """Measure everything and benchmark. Leaves the measured values in the
        config; the caller stores or restores them."""
        c, trk = self.cfg, self.trk
        self.say("checking that the pointer moves (two wiggles) …")
        trk.forget()
        self.check_visible()
        self.say("centring the pointer …")
        trk.go_to(c.screen_w / 2, c.screen_h / 2)
        self.say("measuring the scale with short moves …")
        self.measure_scale(0)
        self.measure_scale(1)
        self.say("measuring the gain with long moves …")
        trk.go_to(c.screen_w / 2, c.screen_h / 2)
        self.measure_gain(0)
        trk.go_to(c.screen_w / 2, c.screen_h / 2)
        self.measure_gain(1)
        self.measure_pointer()
        values = {k: getattr(c, k) for k in VALUES}
        self.say(f"benchmark: {bench_n} random targets …")
        bench = self.bench(bench_n, seed)
        for k, v in values.items():  # the bench may have learned; keep the measurement
            setattr(c, k, v)
        return {"values": values, "bench": bench}


def calibrate(
    tracker: PointerTracker,
    store: Callable[[dict[str, float]], Any],
    progress: Progress | None = None,
    force: bool = False,
    bench_n: int = 5,
    seed: int | None = None,
) -> dict[str, Any]:
    """Calibrate and call `store(values)` if the bench passed (or `force`).

    On failure or a failed bench (without force) the config keeps its old values.
    Learning callbacks are off while it runs, so nothing is written half-way.
    """
    c = tracker.cfg
    old = {k: getattr(c, k) for k in VALUES}
    on_learn, tracker.on_learn = tracker.on_learn, None
    saved = False
    try:
        result = Calibrator(tracker, progress).run(bench_n, seed)
        if result["bench"]["passed"] or force:
            store(result["values"])
            saved = True
    finally:
        tracker.on_learn = on_learn
        if not saved:
            for k, v in old.items():
                setattr(c, k, v)
            tracker.forget()
    result["saved"] = saved
    result["old"] = old
    return result
