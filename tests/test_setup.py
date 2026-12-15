"""`iphonectl setup` and `iphonectl device` against the simulated daemon."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from iphonectl import cli
from iphonectl.devices import Profile, Store
from test_daemon import A_ID, B_ID, Rig, connect, profile_store


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Store:
    s = profile_store(tmp_path)
    monkeypatch.setenv("IPHONECTL_SOCKET", str(tmp_path / "d.sock"))
    monkeypatch.setenv("IPHONECTL_CONFIG", str(s.config_path))
    monkeypatch.setenv("IPHONECTL_DEVICES", str(s.dir))
    monkeypatch.setenv("IPHONECTL_CLIENT", str(s.client_path))
    return s


def setup(*args: str) -> tuple[int, str]:
    """Run `iphonectl setup --yes ...` like the shell does; exit code."""
    with pytest.raises(SystemExit) as e:
        cli.main(["setup", "--yes", *args])
    return int(e.value.code or 0), ""


def test_setup_success(tmp_path: Path, store: Store, capsys: pytest.CaptureFixture[str]) -> None:
    connect(store, "My iPhone", "iPhone16,1", A_ID)
    rig = Rig(tmp_path, store=store, scale=(1.6, 1.5))
    code, _ = setup()
    out = capsys.readouterr().out
    assert code == 0, out
    assert "iPhone 15 Pro, 393x852" in out
    assert "Pointer Control: Colour Red" in out  # the checklist
    assert "Display Zoom: Standard" in out
    assert "benchmark passed" in out
    p = store.load(A_ID)
    assert p is not None
    assert p.calibrated
    assert p.scale_x == pytest.approx(1.6, rel=0.05)
    assert store.active_id() == A_ID
    rig.service.dev.link.close()


def test_setup_recalibration_keeps_name_and_screen(
    tmp_path: Path, store: Store, capsys: pytest.CaptureFixture[str]
) -> None:
    store.save(Profile(A_ID, "My iPhone", "iPhone16,1", 393, 852, calibrated="x"))
    store.set_active(A_ID)
    time.sleep(0.01)
    connect(store, "My iPhone", "iPhone16,1", A_ID)
    rig = Rig(tmp_path, store=store)
    assert setup()[0] == 0
    p = store.load(A_ID)
    assert p is not None
    assert (p.name, p.screen_w, p.screen_h) == ("My iPhone", 393, 852)
    assert p.calibrated != "x"
    capsys.readouterr()
    rig.service.dev.link.close()


def test_setup_mirror_not_running(
    tmp_path: Path, store: Store, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = Rig(tmp_path, store=store, mirror=False)
    assert setup()[0] == 1  # no phone connected
    err = capsys.readouterr().err
    assert "Screen Mirroring" in err
    connect(store, "My iPhone", "iPhone16,1", A_ID)  # connected, but no frames
    assert setup()[0] == 1
    err = capsys.readouterr().err
    assert err.startswith("Error: no mirrored frames arrive")
    assert "Screen Mirroring" in err
    rig.service.dev.link.close()


def test_setup_aspect_mismatch(
    tmp_path: Path, store: Store, capsys: pytest.CaptureFixture[str]
) -> None:
    connect(store, "Small", "iPhone14,6", B_ID)  # an SE (375x667), but the frames are 393x852
    rig = Rig(tmp_path, store=store)
    assert setup()[0] == 1
    err = capsys.readouterr().err
    assert "aspect 0.461" in err
    assert "375x667 points (aspect 0.562)" in err
    assert "--screen WxH" in err
    assert not any(x.startswith("MOVE") for x in rig.fw.log)  # stopped before calibrating
    rig.service.dev.link.close()


def test_setup_unknown_model(
    tmp_path: Path, store: Store, capsys: pytest.CaptureFixture[str]
) -> None:
    connect(store, "Future", "iPhone99,1", B_ID)
    rig = Rig(tmp_path, store=store)
    assert setup()[0] == 1
    err = capsys.readouterr().err
    assert "iPhone99,1" in err
    assert "--screen WxH" in err
    assert setup("--screen", "393x852")[0] == 0
    p = store.load(B_ID)
    assert p is not None
    assert (p.model, p.screen_w, p.screen_h) == ("iPhone99,1", 393, 852)
    capsys.readouterr()
    rig.service.dev.link.close()


# ------------------------------------------------------------ iphonectl device


def test_device_list_use_show_forget(
    tmp_path: Path, store: Store, capsys: pytest.CaptureFixture[str]
) -> None:
    store.save(Profile(A_ID, "My iPhone", "iPhone16,1", 393, 852, calibrated="2026-12-01"))
    store.save(Profile(B_ID, "Work", "iPhone17,1", 402, 874))
    connect(store, "Work", "iPhone17,1", B_ID)  # B mirrors
    assert cli.run(["device", "list"]) == 0
    lines = capsys.readouterr().out.splitlines()
    a_line = next(x for x in lines if A_ID in x)
    b_line = next(x for x in lines if B_ID in x)
    assert a_line == f"   {A_ID}  My iPhone (iPhone 15 Pro, 393x852)  calibrated 2026-12-01"
    assert b_line == f"*M {B_ID}  Work (iPhone 16 Pro, 402x874)  not calibrated"
    # Choose A by name while B mirrors: a warning.
    assert cli.run(["device", "use", "My iPhone"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("active: My iPhone")
    assert "warning: the active profile" in out
    assert store.active_id() == A_ID
    assert cli.run(["device", "list"]) == 0
    out = capsys.readouterr().out
    assert f"*  {A_ID}" in out
    assert f" M {B_ID}" in out
    assert "not the phone that is mirroring" in out
    assert cli.run(["device", "use", B_ID.replace(":", "-")]) == 0  # by deviceID
    assert store.active_id() == B_ID
    assert cli.run(["device", "show"]) == 0
    assert '"name": "Work"' in capsys.readouterr().out
    assert cli.run(["device", "forget", "Work"]) == 0
    assert store.load(B_ID) is None
    assert store.active_id() is None


def test_device_use_unknown(store: Store) -> None:
    with pytest.raises(SystemExit) as e:
        cli.main(["device", "use", "nope"])
    assert e.value.code == 1


def test_device_use_reaches_the_running_daemon(tmp_path: Path, store: Store) -> None:
    store.save(Profile(A_ID, "A", "iPhone16,1", 393, 852))
    store.save(Profile(B_ID, "B", "iPhone17,1", 402, 874))
    store.set_active(A_ID)
    rig = Rig(tmp_path, store=store)
    assert rig.cfg.screen_w == 393
    assert cli.run(["device", "use", "B"]) == 0
    with rig.client() as c:
        assert c.status()["device"]["name"] == "B"
    assert rig.cfg.screen_w == 402
    rig.service.dev.link.close()


# ------------------------------------------------------------ status and doctor


def test_doctor_phone_not_calibrated_and_not_mirroring(store: Store) -> None:
    from iphonectl import devices, doctor

    [check] = doctor.phone_checks(devices.resolve(store))
    assert check.ok is False
    assert "iphonectl setup" in check.fix
    store.save(Profile(A_ID, "A", "iPhone16,1", 393, 852))
    store.save(Profile(B_ID, "B", "iPhone17,1", 402, 874))
    connect(store, "B", "iPhone17,1", B_ID)
    time.sleep(0.01)
    store.set_active(A_ID)  # chosen by hand while B mirrors
    phone, mirroring = doctor.phone_checks(devices.resolve(store))
    assert phone.ok is None
    assert "never been calibrated" in phone.detail
    assert "iphonectl setup" in phone.fix
    assert mirroring.ok is None
    assert "B is mirroring" in mirroring.detail


def test_status_shows_active_and_mirroring_phone(
    tmp_path: Path, store: Store, capsys: pytest.CaptureFixture[str]
) -> None:
    store.save(Profile(A_ID, "A", "iPhone16,1", 393, 852))
    store.save(Profile(B_ID, "B", "iPhone17,1", 402, 874, calibrated="2026-12-01"))
    connect(store, "B", "iPhone17,1", B_ID)
    time.sleep(0.01)
    store.set_active(A_ID)
    rig = Rig(tmp_path, store=store)
    assert cli.run(["status"]) == 0
    out = capsys.readouterr().out
    assert "phone       A (iPhone 15 Pro, 393x852 points), NOT calibrated" in out
    assert "mirroring   B (iPhone17,1)" in out
    assert "not the one mirroring" in out
    connect(store, "B", "iPhone17,1", B_ID)  # B connects again: it becomes active
    assert cli.run(["status"]) == 0
    out = capsys.readouterr().out
    assert "phone       B (iPhone 16 Pro, 402x874 points), calibrated 2026-12-01" in out
    assert "not the one mirroring" not in out
    rig.service.dev.link.close()


def test_setup_migrates_old_values_before_the_daemon_does(store: Store) -> None:
    """setup can run before the daemon saw the connection: it must still migrate."""
    import json

    from iphonectl import phone_setup
    from test_devices import OWNER_CONFIG

    store.config_path.write_text(json.dumps(OWNER_CONFIG))
    connect(store, "My iPhone", "iPhone16,1", A_ID)
    p = phone_setup.identify(store, None, None, None)
    assert (p.gain_x, p.gain_y, p.pointer_d) == (1.192, 1.101, 74.4)
    assert "gain_x" not in json.loads(store.config_path.read_text())
    assert store.load(A_ID) == p


def test_old_daemon_gives_a_restart_hint(tmp_path: Path, store: Store) -> None:
    from iphonectl.client import DaemonError

    rig = Rig(tmp_path, store=store)
    del rig.service.ops["frame_check"]  # like a daemon from before this version
    with rig.client() as c, pytest.raises(DaemonError, match=r"older version\. Restart"):
        c.call("frame_check")
    rig.service.dev.link.close()
