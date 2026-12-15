from __future__ import annotations

import math
import threading
import time
from typing import Any

import pytest

from iphonectl.config import Config
from iphonectl.frames import Frame, FrameSource, VisionError
from iphonectl.tracker import PointerTracker
from sim import SimPhone, phone_config


def make(**phone_kw: object) -> tuple[PointerTracker, SimPhone, Config, list[Config]]:
    cfg = phone_config()
    frames = FrameSource()
    phone = SimPhone(frames, **phone_kw)  # type: ignore[arg-type]
    learned: list[Config] = []
    return PointerTracker(cfg, phone, frames, on_learn=learned.append), phone, cfg, learned


@pytest.mark.parametrize("target", [(196, 426), (40, 80), (350, 800), (200, 430)])
def test_go_to_reaches_target(target: tuple[int, int]) -> None:
    trk, phone, cfg, _ = make()
    r = trk.go_to(*target)
    real = math.hypot(phone.x - target[0], phone.y - target[1])
    assert real <= cfg.tol + 2  # measured within tol, real position too
    assert r.error <= cfg.tol


def test_first_move_locates_then_uses_single_frame() -> None:
    trk, _phone, _cfg, _ = make()
    trk.go_to(300, 700)
    assert trk.stats.wiggles == 1  # only the initial search
    trk.go_to(80, 150)
    assert trk.stats.wiggles == 0  # remembered start, single-frame measurements


def test_gain_is_learned_towards_overshoot() -> None:
    trk, _phone, cfg, learned = make(gain=(1.3, 1.0), noise=0.5)
    for t in [(330, 300), (60, 300), (330, 300), (60, 300), (330, 300)]:
        trk.go_to(*t)
    assert cfg.gain_x > 1.15
    assert learned  # persisted through the callback


def test_target_is_clamped() -> None:
    trk, phone, _cfg, _ = make()
    r = trk.go_to(500, -20)
    assert r.x > 380
    assert r.y < 12
    assert phone.x > 380


def test_invisible_pointer_raises() -> None:
    trk, _phone, _cfg, _ = make(visible=False)
    with pytest.raises(VisionError, match="pointer not found"):
        trk.go_to(200, 400)


def test_single_frame_can_be_disabled() -> None:
    trk, _phone, cfg, _ = make()
    cfg.single_frame = False
    trk.go_to(300, 700)
    trk.go_to(280, 690)  # short correction -> needs a wiggle without single-frame
    assert trk.stats.wiggles >= 1


def test_bench_returns_runs_without_clicks() -> None:
    trk, phone, _cfg, _ = make()
    runs = trk.bench(3, seed=1)
    assert len(runs) == 3
    assert all(r["error"] <= 8 for r in runs)
    assert all(isinstance(m, tuple) for m in phone.moves)  # only moves reached the phone


# ------------------------------------------------------------ small animation on screen


class TimedFrames(FrameSource):
    """FrameSource that records how long every wait_settled took."""

    def __init__(self) -> None:
        super().__init__()
        self.waits: list[float] = []

    def wait_settled(self, *args: Any, **kwargs: Any) -> Frame | None:
        t = time.time()
        try:
            return super().wait_settled(*args, **kwargs)
        finally:
            self.waits.append(time.time() - t)


def run_with_animation(
    cfg: Config, targets: list[tuple[int, int]]
) -> tuple[list[float], list[tuple[float, float]]]:
    """go_to each target with the default timing while the sim animates; waits, errors."""
    threads = threading.active_count()
    frames = TimedFrames()
    phone = SimPhone(frames, animation=True)
    try:
        trk = PointerTracker(cfg, phone, frames)
        errors = []
        for tx, ty in targets:
            r = trk.go_to(tx, ty)
            errors.append((r.error, math.hypot(phone.x - tx, phone.y - ty)))
    finally:
        phone.stop()
    deadline = time.time() + 1  # Timer threads of the last publish finish quickly
    while threading.active_count() > threads and time.time() < deadline:
        time.sleep(0.01)
    assert threading.active_count() == threads  # the animation thread is gone
    return frames.waits, errors


def test_small_animation_does_not_slow_down_moves() -> None:
    cfg = phone_config(fast=False)  # default timing: floor 0.15, quiet 0.10, max_wait 1.2
    waits, errors = run_with_animation(cfg, [(300, 700), (80, 150), (200, 430)])
    assert waits
    assert max(waits) < cfg.max_wait / 2
    for measured, real in errors:
        assert measured <= cfg.tol
        assert real <= cfg.tol + 2


def test_old_behaviour_waits_for_max_wait_with_animation() -> None:
    cfg = phone_config(fast=False)
    cfg.settle_pixels = 1  # every changed frame counts, as before
    waits, _ = run_with_animation(cfg, [(300, 700)])
    assert waits
    assert min(waits) >= cfg.max_wait - 0.02


def test_hover_icon_does_not_teach_a_wrong_size() -> None:
    """A red icon that changes under the pointer must not grow pointer_d (seen on the phone)."""
    trk, phone, cfg, _ = make(start=(150.0, 400.0), hover_icon=(175, 434), noise=0.5)
    for _ in range(3):
        trk.forget()
        trk.locate()
        assert math.hypot(trk.pos[0] - phone.x, trk.pos[1] - phone.y) < 3  # type: ignore[index]
    assert 55 <= cfg.pointer_d <= 65
    r = trk.go_to(200, 400)
    assert r.error <= cfg.tol
    assert math.hypot(phone.x - 200, phone.y - 400) <= cfg.tol + 2


# ------------------------------------------------------------ other phones and pointer sizes


@pytest.mark.parametrize("pointer_d", [40.0, 60.0, 74.0, 110.0])
def test_other_pointer_sizes_point_without_wiggles(pointer_d: float) -> None:
    """With the learned pointer size, rings of 40..110 pt are found in single frames."""
    cfg = phone_config(pointer_d=pointer_d)
    frames = FrameSource()
    phone = SimPhone(frames, pointer_d=pointer_d, start=(200.0, 400.0))
    trk = PointerTracker(cfg, phone, frames)
    trk.go_to(100, 200)  # the first move searches the pointer
    for r in trk.bench(5, seed=3):
        assert r["wiggles"] == 0
        assert r["error"] <= cfg.tol
    assert math.hypot(phone.x - trk.pos[0], phone.y - trk.pos[1]) <= 3  # type: ignore[index]
    assert abs(cfg.pointer_d - pointer_d) <= 0.1 * pointer_d  # not taught a wrong size


def test_another_phone_size_and_scale() -> None:
    """A simulated 402x874 phone with scale 1.6/1.5 (its profile holds those values)."""
    size = (402, 874)
    cfg = phone_config(size, scale_x=1.6, scale_y=1.5)
    frames = FrameSource()
    phone = SimPhone(frames, size=size, scale=(1.6, 1.5), start=(300.0, 700.0))
    trk = PointerTracker(cfg, phone, frames)
    for target in [(201, 437), (30, 60), (380, 850), (120, 300)]:
        r = trk.go_to(*target)
        assert r.error <= cfg.tol
        assert math.hypot(phone.x - target[0], phone.y - target[1]) <= cfg.tol + 2
    r = trk.go_to(600, 1000)  # off screen: clamped to this phone's screen
    assert (r.x, r.y) > (390, 860)
    assert phone.x > 390
    assert phone.y > 860
