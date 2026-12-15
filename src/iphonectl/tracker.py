"""Closed-loop pointer control: move, look, correct.

Mouse movement is relative and iOS accelerates it, so we never trust a move.
After every move we measure where the pointer really is:
1. long move: compare the frame before and after (two separate rings);
2. single frame: a pointer-sized red ring near the expected spot that changed;
3. fallback: wiggle (move away and back, compare the two frames).
"""

from __future__ import annotations

import math
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from . import vision
from .config import Config
from .frames import Frame, FrameSource, VisionError
from .geometry import clamp

LONG_MOVE = 60.0  # points; longer moves use (and teach) the gain
POS_TTL = 600.0  # seconds a remembered position stays valid


class Mover(Protocol):
    def move(self, dx: int, dy: int) -> None: ...


@dataclass
class MoveStats:
    iterations: int = 0
    wiggles: int = 0
    single_frame: int = 0
    pair: int = 0
    started: float = field(default_factory=time.time)


@dataclass
class GoResult:
    x: float
    y: float
    error: float
    seconds: float
    iterations: int
    wiggles: int

    def as_dict(self) -> dict[str, float | int]:
        return {
            "x": round(self.x, 1),
            "y": round(self.y, 1),
            "error": round(self.error, 1),
            "seconds": round(self.seconds, 3),
            "iterations": self.iterations,
            "wiggles": self.wiggles,
        }


class PointerTracker:
    def __init__(
        self,
        cfg: Config,
        mover: Mover,
        frames: FrameSource,
        on_learn: Callable[[Config], None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.mover = mover
        self.frames = frames
        self.on_learn = on_learn
        self.pos: tuple[float, float] | None = None
        self.pos_t = 0.0
        self.pos_frame: Frame | None = None  # a frame showing the pointer at pos
        self.last_action = 0.0
        self.stats = MoveStats()

    # ---------------------------------------------------------------- helpers
    def forget(self) -> None:
        self.pos = None
        self.pos_frame = None

    def _move(self, dx: int, dy: int) -> None:
        if dx or dy:
            self.mover.move(dx, dy)
        self.last_action = time.time()

    def _settled(self, expect_change: bool = True) -> Frame:
        c = self.cfg
        f = self.frames.wait_settled(
            self.last_action,
            c.latency_floor,
            c.quiet,
            c.max_wait,
            expect_change,
            change_px=c.settle_threshold(),
            size=(c.screen_w, c.screen_h),
        )
        if f is None:
            raise VisionError("no mirrored frames are arriving")
        return f

    def _pts(self, f: Frame) -> vision.Image:
        return f.points(self.cfg.screen_w, self.cfg.screen_h)

    def _remember(self, p: tuple[float, float], f: Frame) -> None:
        self.pos, self.pos_t, self.pos_frame = p, time.time(), f

    # ---------------------------------------------------------------- locate
    def locate(self, hint_x: float | None = None) -> tuple[float, float]:
        """Current pointer position via a wiggle (always measures, ignores memory)."""
        c = self.cfg
        first = -1 if hint_x is not None and hint_x > c.screen_w / 2 else 1
        wiggle = self.wiggle_counts()
        for direction in (first, -first, first):
            self.stats.wiggles += 1
            self._move(direction * wiggle, 0)  # away
            b = self._settled()
            self._move(-direction * wiggle, 0)  # back
            f = self._settled()
            bp, fp = self._pts(b), self._pts(f)
            pair = vision.pointer_pair_red(bp, fp, -direction, c.pointer_d)
            if pair is not None:
                new = pair[1]
                p, dot = vision.ring_centre(fp, bp, new, c.pointer_d)
                # Learn the size only from a box that is the pointer alone (red UI
                # that changed under the pointer can merge into it).
                if dot is not None and vision.clean_ring(
                    new, dot, c.screen_w, c.screen_h, c.pointer_d
                ):
                    self._learn_size(dot.ring_d)
                self._remember(p, f)
                return p
            loose = vision.pointer_pair(bp, fp, -direction)
            if loose is not None:
                self._remember(loose[1], f)
                return loose[1]
        raise VisionError(
            "pointer not found. Check on the iPhone: AssistiveTouch on; Pointer Control: "
            "colour Red, 'Automatically Hide Pointer' off; Screen Mirroring running"
        )

    def wiggle_counts(self) -> int:
        """Wiggle length in counts: the configured one, longer for a large pointer
        (the two rings must not overlap)."""
        c = self.cfg
        return max(c.wiggle, round(1.2 * c.pointer_d * c.scale_x))

    def _known_position(self) -> tuple[float, float]:
        if self.pos is not None and time.time() - self.pos_t < POS_TTL:
            return self.pos
        self._move(1, 0)  # wake the pointer in case iOS hid it
        self._move(-1, 0)
        return self.locate()

    # ---------------------------------------------------------------- go_to
    def go_to(self, tx: float, ty: float) -> GoResult:
        """Drive the pointer to (tx, ty) points; raises VisionError if it cannot."""
        c = self.cfg
        self.stats = MoveStats()
        tx = clamp(tx, 0, c.screen_w - 1)
        ty = clamp(ty, 0, c.screen_h - 1)
        p = self._known_position()
        # The newest frame shows the current screen with the pointer (still) at p.
        ref = self.frames.latest() or self.pos_frame
        for i in range(c.max_iter + 1):
            ex, ey = tx - p[0], ty - p[1]
            dist = math.hypot(ex, ey)
            if dist <= c.tol:
                break
            if i == c.max_iter:
                self.forget()
                raise VisionError(
                    f"could not reach ({tx:.0f}, {ty:.0f}): still {dist:.0f} pt off "
                    f"after {c.max_iter} corrections"
                )
            self.stats.iterations += 1
            long = dist >= LONG_MOVE
            gx, gy = (c.gain_x, c.gain_y) if long else (1.0, 1.0)
            self._move(round(ex * c.scale_x / gx), round(ey * c.scale_y / gy))
            f = self._settled()
            q = self._measure(ref, f, (tx, ty), dist)
            if q is None:
                p = self.locate(hint_x=tx)
                ref = self.pos_frame
                continue
            if long:
                self._learn_gain(p, q, ex, ey)
            p, ref = q, f
            self._remember(p, f)
        err = math.hypot(tx - p[0], ty - p[1])
        return GoResult(
            p[0],
            p[1],
            err,
            time.time() - self.stats.started,
            self.stats.iterations,
            self.stats.wiggles,
        )

    def _measure(
        self, ref: Frame | None, f: Frame, expect: tuple[float, float], dist: float
    ) -> tuple[float, float] | None:
        c = self.cfg
        cur = self._pts(f)
        before = self._pts(ref) if ref is not None and ref is not f else None
        if before is not None and dist >= LONG_MOVE:
            q = vision.pointer_moved(before, cur, expect, c.pointer_d)
            if q is not None:
                self.stats.pair += 1
                return q
        if c.single_frame:
            search = max(1.2 * c.pointer_d, 0.35 * dist + 30)
            ring = vision.find_ring(cur, before, expect, c.pointer_d, search)
            if ring is not None:
                self.stats.single_frame += 1
                return ring.x, ring.y
        return None

    # ---------------------------------------------------------------- learning
    def _learn_gain(
        self, p: tuple[float, float], q: tuple[float, float], ex: float, ey: float
    ) -> None:
        """Update actual/expected ratio of long moves per axis (EMA 0.6 / 0.4)."""
        c = self.cfg
        changed = False
        if abs(ex) >= LONG_MOVE:
            g = c.gain_x * (q[0] - p[0]) / ex
            if 0.5 < g < 2:
                c.gain_x = round(0.6 * c.gain_x + 0.4 * g, 3)
                changed = True
        if abs(ey) >= LONG_MOVE:
            g = c.gain_y * (q[1] - p[1]) / ey
            if 0.5 < g < 2:
                c.gain_y = round(0.6 * c.gain_y + 0.4 * g, 3)
                changed = True
        if changed and self.on_learn:
            self.on_learn(c)

    def _learn_size(self, measured: float) -> None:
        c = self.cfg
        if 0.5 * c.pointer_d < measured < 1.6 * c.pointer_d:
            new = round(0.7 * c.pointer_d + 0.3 * measured, 1)
            new = clamp(new, 20, 150)
            if abs(new - c.pointer_d) >= 0.5:
                c.pointer_d = new
                if self.on_learn:
                    self.on_learn(c)

    # ---------------------------------------------------------------- bench
    def bench(
        self, n: int, seed: int | None = None, margin: float = 40.0
    ) -> list[dict[str, float | int]]:
        """Point at n random targets (no clicks); one result dict per move."""
        rnd = random.Random(seed)
        c = self.cfg
        out = []
        for _ in range(n):
            tx = rnd.uniform(margin, c.screen_w - margin)
            ty = rnd.uniform(margin + 40, c.screen_h - margin - 40)
            r = self.go_to(tx, ty)
            d = r.as_dict()
            d["tx"], d["ty"] = round(tx, 1), round(ty, 1)
            d["single_frame"] = self.stats.single_frame
            out.append(d)
        return out
