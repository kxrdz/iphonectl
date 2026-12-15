from __future__ import annotations

import json
from pathlib import Path

import pytest

from iphonectl import config as cm


def test_defaults_when_missing(tmp_path: Path) -> None:
    cfg = cm.load(tmp_path / "none.json")
    assert cfg.screen_w == 393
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
    cfg.gain_x = 1.3
    cm.save(cfg, p)
    assert cm.load(p).gain_x == 1.3
    assert [f.name for f in p.parent.iterdir()] == ["c.json"]  # no temp files left


def test_find_serial_port_falls_back_when_missing() -> None:
    from iphonectl.paths import find_serial_port

    port = find_serial_port("/dev/does-not-exist")
    assert port.startswith("/dev/")
    assert find_serial_port(__file__) == __file__  # an existing path is kept
