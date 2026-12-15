from __future__ import annotations

import math

import pytest

from iphonectl.config import Config
from iphonectl.frames import FrameSource, VisionError
from iphonectl.tracker import PointerTracker
from sim import SimPhone, fast_timing


def make(**phone_kw: object) -> tuple[PointerTracker, SimPhone, Config, list[Config]]:
    cfg = Config()
    fast_timing(cfg)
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
