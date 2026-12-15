"""Move-only calibration through the daemon, on a simulated phone."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from iphonectl.client import DaemonError
from iphonectl.devices import Profile
from sim import FakeFirmware
from test_daemon import A_ID, Rig, profile_store

NOT_ALLOWED = ("CLICK", "RCLICK", "DOWN", "UP", "SCROLL", "TYPE", "KEY", "DRAG")


def test_calibration_measures_scale_gain_and_pointer(tmp_path: Path) -> None:
    store = profile_store(tmp_path)
    store.save(Profile(A_ID, "A", "iPhone16,1", 393, 852))  # default values 1.4/1.34, 60 pt
    store.set_active(A_ID)
    rig = Rig(tmp_path, store=store, scale=(1.6, 1.5), pointer_d=80.0, start=(120.0, 500.0))
    lines: list[str] = []
    with rig.client() as c:
        r = c.calibrate(progress=lines.append, seed=4)
    assert r["saved"] is True
    assert r["bench"]["passed"] is True
    assert r["bench"]["failed"] == 0
    p = store.load(A_ID)
    assert p is not None
    assert p.scale_x == pytest.approx(1.6, rel=0.05)
    assert p.scale_y == pytest.approx(1.5, rel=0.05)
    assert p.pointer_d == pytest.approx(80, rel=0.10)
    assert p.gain_x == pytest.approx(1.2, rel=0.10)  # the simulator's overshoot
    assert p.gain_y == pytest.approx(1.1, rel=0.10)
    assert p.calibrated  # timestamp
    assert any("scale_x" in line for line in lines)  # progress reached the client
    assert any(line.startswith("bench 5/5") for line in lines)
    sent = [cmd.split()[0] for cmd in rig.fw.log]
    assert not set(NOT_ALLOWED) & set(sent)  # moves only
    rig.service.dev.link.close()


def test_pointer_not_moving_names_the_causes(tmp_path: Path) -> None:
    """The ESP32 drives another phone: the mirrored pointer never moves."""
    store = profile_store(tmp_path)
    store.save(Profile(A_ID, "A", "iPhone16,1", 393, 852))
    store.set_active(A_ID)
    before = store.profile_path(A_ID).read_text()
    rig = Rig(tmp_path, store=store)
    rig.fw.phone = None  # MOVE is accepted, but nothing moves on the mirrored phone
    with rig.client() as c, pytest.raises(DaemonError) as e:
        c.calibrate()
    msg = str(e.value)
    assert "different phone" in msg
    assert "AssistiveTouch" in msg
    assert "Red" in msg
    assert store.profile_path(A_ID).read_text() == before
    sent = {cmd.split()[0] for cmd in rig.fw.log}
    assert not set(NOT_ALLOWED) & sent
    rig.service.dev.link.close()


def test_calibration_needs_a_profile(tmp_path: Path) -> None:
    rig = Rig(tmp_path, store=profile_store(tmp_path))
    with rig.client() as c, pytest.raises(DaemonError, match="iphonectl setup"):
        c.calibrate()
    rig.service.dev.link.close()


def test_failed_bench_keeps_old_values_unless_forced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from iphonectl import calibrate

    def failing_bench(self: calibrate.Calibrator, n: int, seed: int | None) -> dict[str, Any]:
        return {"n": n, "failed": 1, "error_median": 3.0, "error_max": 50.0, "passed": False}

    monkeypatch.setattr(calibrate.Calibrator, "bench", failing_bench)
    store = profile_store(tmp_path)
    store.save(Profile(A_ID, "A", "iPhone16,1", 393, 852))
    store.set_active(A_ID)
    rig = Rig(tmp_path, store=store, scale=(1.6, 1.5))
    before = store.profile_path(A_ID).read_text()
    with rig.client() as c:
        r = c.calibrate(seed=1)
        assert r["bench"]["passed"] is False
        assert r["saved"] is False
        assert store.profile_path(A_ID).read_text() == before
        assert (rig.cfg.scale_x, rig.cfg.scale_y) == (1.4, 1.34)  # old values in use again
        r = c.calibrate(force=True, seed=1)
    assert r["saved"] is True
    p = store.load(A_ID)
    assert p is not None
    assert p.calibrated
    assert p.scale_x == pytest.approx(1.6, rel=0.05)
    rig.service.dev.link.close()


def test_fake_firmware_without_phone_is_still_an_esp32() -> None:
    fw = FakeFirmware(None)
    fw.write(b"MOVE 10 0\n")
    assert fw.log == ["MOVE 10 0"]
