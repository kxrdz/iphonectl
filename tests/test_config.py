from __future__ import annotations

import json
from pathlib import Path

import pytest

from iphonectl import config as cm


def test_defaults_when_missing(tmp_path: Path) -> None:
    cfg = cm.load(tmp_path / "none.json")
    assert cfg.screen_w == 0  # no phone known: the size comes from a device profile
    assert cfg.tol == 8.0


def test_old_prototype_file_loads(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    p = tmp_path / "c.json"
    old = {"port": "/dev/ttyUSB0", "scale_x": 1.4, "gain_x": 1.229, "settle": 0.35, "vision": True}
    p.write_text(json.dumps(old))
    cfg = cm.load(p)
    assert cfg.gain_x == 1.229
    assert capsys.readouterr().err == ""  # legacy keys are ignored silently


def test_unknown_key_warns(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"bogus": 1}))
    cm.load(p)
    assert "bogus" in capsys.readouterr().err


def test_invalid_value_rejected(tmp_path: Path) -> None:
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"tol": 500}))
    with pytest.raises(cm.ConfigError, match="tol"):
        cm.load(p)


def test_set_validates_and_keeps_old_value() -> None:
    cfg = cm.Config()
    with pytest.raises(cm.ConfigError):
        cfg.set("tol", "abc")
    with pytest.raises(cm.ConfigError):
        cfg.set("quiet", "5")
    assert cfg.quiet == 0.10
    cfg.set("quiet", "0.08")
    assert cfg.quiet == 0.08
    cfg.set("single_frame", "off")
    assert cfg.single_frame is False
    with pytest.raises(cm.ConfigError, match="unknown key"):
        cfg.set("nope", "1")


def test_save_roundtrip_atomic(tmp_path: Path) -> None:
    p = tmp_path / "sub" / "c.json"
    cfg = cm.Config()
    cfg.quiet = 0.08
    cm.save(cfg, p)
    assert cm.load(p).quiet == 0.08
    assert [f.name for f in p.parent.iterdir()] == ["c.json"]  # no temp files left


def test_save_writes_machine_keys_only(tmp_path: Path) -> None:
    p = tmp_path / "c.json"
    cfg = cm.Config(gain_x=1.3, screen_w=393, screen_h=852)
    cm.save(cfg, p)
    assert not set(cm.PHONE_KEYS) & set(json.loads(p.read_text()))
    cm.save(cfg, p, keep=("gain_x",))  # a config that has not been migrated yet
    assert json.loads(p.read_text())["gain_x"] == 1.3


def test_read_reports_legacy_phone_keys(tmp_path: Path) -> None:
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"tol": 6, "gain_x": 1.2, "pointer_d": 74.4}))
    cfg, legacy = cm.read(p)
    assert cfg.tol == 6.0
    assert legacy == {"gain_x": 1.2, "pointer_d": 74.4}


def test_find_serial_port_falls_back_when_missing() -> None:
    from iphonectl.paths import find_serial_port

    port = find_serial_port("/dev/does-not-exist")
    assert port.startswith("/dev/")
    assert find_serial_port(__file__) == __file__  # an existing path is kept


def test_settle_threshold_auto_follows_pointer_d() -> None:
    cfg = cm.Config()
    assert cfg.settle_pixels == 0
    assert cfg.settle_threshold() == 377  # 60 pt pointer
    cfg.pointer_d = 40.0
    assert cfg.settle_threshold() == round(2 * 3.141592653589793 * 40)
    cfg.set("settle_pixels", "1")
    assert cfg.settle_threshold() == 1  # a fixed value wins


@pytest.mark.parametrize("bad", ["-1", "50001"])
def test_settle_pixels_range(bad: str) -> None:
    cfg = cm.Config()
    with pytest.raises(cm.ConfigError, match="settle_pixels"):
        cfg.set("settle_pixels", bad)
    assert cfg.settle_pixels == 0


def test_config_without_settle_pixels_loads(tmp_path: Path) -> None:
    p = tmp_path / "c.json"
    data = cm.Config().to_dict()
    del data["settle_pixels"]
    p.write_text(json.dumps(data))
    cfg = cm.load(p)
    assert cfg.settle_pixels == 0
    assert cfg.settle_threshold() == 377
