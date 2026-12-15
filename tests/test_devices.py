from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from iphonectl import config as cm
from iphonectl import devices, models
from iphonectl.devices import Profile, Store

# Seen on the owner's machine (UxPlay 1.73.7)
REAL_LINE = "connection request from My iPhone (iPhone16,1) with deviceID = 02:00:00:AA:BB:CC"
OWNER_ID = "02:00:00:AA:BB:CC"
# The owner's config.json before profiles existed
OWNER_CONFIG = {
    "port": "/dev/ttyUSB0",
    "baud": 115200,
    "screen_w": 393,
    "screen_h": 852,
    "scale_x": 1.4,
    "scale_y": 1.34,
    "gain_x": 1.192,
    "gain_y": 1.101,
    "step": 10,
    "delay": 15,
    "clickms": 60,
    "tol": 8.0,
    "max_iter": 6,
    "wiggle": 120,
    "pointer_d": 74.4,
    "single_frame": True,
    "latency_floor": 0.15,
    "quiet": 0.1,
    "max_wait": 1.2,
    "settle_pixels": 0,
    "longpress_ms": 800,
    "doubletap_ms": 120,
}


def make_store(tmp: Path) -> Store:
    return Store(tmp / "devices", tmp / "config.json", tmp / "client.txt")


def connect(store: Store, line: str, t: float | None = None) -> None:
    """What scripts/uxplay-start.sh writes when a phone starts mirroring."""
    t = time.time() if t is None else t
    store.client_path.write_text(f"{t}\n{line}\n")


def line_for(name: str, model: str, device_id: str) -> str:
    return f"connection request from {name} ({model}) with deviceID = {device_id}"


# ------------------------------------------------------------------ model table


def test_model_table_knows_the_15_pro() -> None:
    m = models.lookup("iPhone16,1")
    assert m == models.Model("iPhone 15 Pro", 393, 852)


def test_model_table_sizes_are_plausible() -> None:
    assert len(models.MODELS) >= 30
    for model_id, m in models.MODELS.items():
        assert model_id.startswith("iPhone"), model_id
        assert 300 <= m.screen_w <= 500, model_id
        assert 600 <= m.screen_h <= 1000, model_id
        assert m.screen_w < m.screen_h, model_id  # portrait
    assert models.lookup("iPhone14,6") == models.Model("iPhone SE (3rd generation)", 375, 667)
    assert models.lookup("iPhone99,9") is None


# ------------------------------------------------------------------ profiles


def test_profile_round_trip(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    p = Profile(OWNER_ID, "My iPhone", "iPhone16,1", 393, 852, gain_x=1.192)
    path = store.save(p)
    assert path.name == "02-00-00-AA-BB-CC.json"  # ':' -> '-'
    assert store.load(OWNER_ID) == p
    assert [f.name for f in store.dir.iterdir()] == [path.name]  # no temp files left
    assert store.profiles() == [p]


def test_profile_invalid_values_rejected(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    with pytest.raises(cm.ConfigError, match="screen"):
        store.save(Profile(OWNER_ID, screen_w=0, screen_h=0))
    p = Profile(OWNER_ID, screen_w=393, screen_h=852)
    with pytest.raises(cm.ConfigError, match="gain_x"):
        p.set("gain_x", "3")
    assert p.gain_x == 1.0
    with pytest.raises(cm.ConfigError):
        p.set("scale_x", "abc")
    with pytest.raises(cm.ConfigError, match="deviceID"):
        Profile("../x", screen_w=393, screen_h=852).validate()
    bad = store.profile_path(OWNER_ID)
    bad.parent.mkdir(parents=True)
    bad.write_text(
        json.dumps({"device_id": OWNER_ID, "screen_w": 393, "screen_h": 852, "pointer_d": 5})
    )
    with pytest.raises(cm.ConfigError, match="pointer_d"):
        store.load(OWNER_ID)


def test_profile_unknown_key_warns(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = make_store(tmp_path)
    store.dir.mkdir()
    data = {"device_id": OWNER_ID, "screen_w": 393, "screen_h": 852, "bogus": 1}
    store.profile_path(OWNER_ID).write_text(json.dumps(data))
    assert store.load(OWNER_ID) is not None
    assert "bogus" in capsys.readouterr().err


def test_active_marker_and_find(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    assert store.active_id() is None
    store.save(Profile(OWNER_ID, "My iPhone", "iPhone16,1", 393, 852))
    store.save(Profile("11:22:33:44:55:66", "Work", "iPhone17,1", 402, 874))
    store.set_active(OWNER_ID)
    assert store.active_id() == OWNER_ID
    assert store.find("Work").device_id == "11:22:33:44:55:66"
    assert store.find("11-22-33-44-55-66").name == "Work"
    assert store.find("my iphone").device_id == OWNER_ID
    with pytest.raises(cm.ConfigError, match="no profile"):
        store.find("nope")
    store.forget(OWNER_ID)
    assert store.active_id() is None
    assert [p.name for p in store.profiles()] == ["Work"]


def test_devices_dir_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from iphonectl import paths

    monkeypatch.setenv("IPHONECTL_DEVICES", str(tmp_path / "d"))
    assert paths.devices_dir() == tmp_path / "d"
    monkeypatch.delenv("IPHONECTL_DEVICES")
    monkeypatch.setenv("IPHONECTL_CONFIG", str(tmp_path / "c" / "config.json"))
    assert paths.devices_dir() == tmp_path / "c" / "devices"


# ------------------------------------------------------------------ client line


def test_parse_real_uxplay_line() -> None:
    c = devices.parse_client_line(REAL_LINE, 12.5)
    assert c == devices.MirrorClient("My iPhone", "iPhone16,1", OWNER_ID, 12.5)


def test_parse_name_with_parentheses() -> None:
    line = line_for("Anna's iPhone (work) (2)", "iPhone17,1", "aa:bb:cc:dd:ee:ff")
    c = devices.parse_client_line("prefix: " + line)
    assert c is not None
    assert (c.name, c.model, c.device_id) == (
        "Anna's iPhone (work) (2)",
        "iPhone17,1",
        "AA:BB:CC:DD:EE:FF",
    )


@pytest.mark.parametrize(
    "line",
    [
        "",
        "connection request from My iPhone with deviceID = 02:00:00:AA:BB:CC",
        "connection request from x (iPhone16,1) with deviceID = 02:00:00",
        "connection request from x (iPhone16,1)",
        "Accepted IPv4 client on socket 31",
    ],
)
def test_parse_malformed_lines_ignored(line: str) -> None:
    assert devices.parse_client_line(line) is None


def test_parse_client_file() -> None:
    assert devices.parse_client_file(f"1700000000.25\n{REAL_LINE}\n") == devices.MirrorClient(
        "My iPhone", "iPhone16,1", OWNER_ID, 1700000000.25
    )
    assert devices.parse_client_file(REAL_LINE) is None  # no timestamp
    assert devices.parse_client_file("1.0\ngarbage\n") is None


# ------------------------------------------------------------------ effective config


def test_effective_config_overlays_the_active_profile(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    cm.save(cm.Config(tol=6.0), store.config_path)
    store.save(Profile(OWNER_ID, "A", "iPhone16,1", 393, 852, scale_x=1.5, pointer_d=70.0))
    store.set_active(OWNER_ID)
    res = devices.resolve(store)
    assert res.problem is None
    assert res.source == "profile"
    assert (res.cfg.tol, res.cfg.scale_x, res.cfg.pointer_d) == (6.0, 1.5, 70.0)
    assert (res.cfg.screen_w, res.cfg.screen_h) == (393, 852)


def test_config_set_routes_per_phone_keys_to_the_profile(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.save(Profile(OWNER_ID, "A", "iPhone16,1", 393, 852))
    store.save(Profile("11:22:33:44:55:66", "B", "iPhone17,1", 402, 874))
    store.set_active(OWNER_ID)
    cm.save(cm.Config(), store.config_path)
    machine_before = store.config_path.read_text()
    b_before = store.profile_path("11:22:33:44:55:66").read_text()
    value, path = devices.set_value(store, "scale_x", "1.5")
    assert value == 1.5
    assert path == store.profile_path(OWNER_ID)
    assert store.load(OWNER_ID).scale_x == 1.5  # type: ignore[union-attr]
    assert store.config_path.read_text() == machine_before
    assert store.profile_path("11:22:33:44:55:66").read_text() == b_before
    devices.set_value(store, "quiet", "0.08")
    data = json.loads(store.config_path.read_text())
    assert data["quiet"] == 0.08
    assert not set(cm.PHONE_KEYS) & set(data)


def test_config_set_per_phone_without_any_phone_fails(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    with pytest.raises(cm.ConfigError, match="iphonectl setup"):
        devices.set_value(store, "scale_x", "1.5")


# ------------------------------------------------------------------ migration


def test_owner_config_migrates_into_a_new_profile(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.config_path.write_text(json.dumps(OWNER_CONFIG))
    # Daemon started before the mirror: the legacy values are used as they are.
    res = devices.resolve(store, apply=True)
    assert res.source == "legacy"
    assert (res.cfg.gain_x, res.cfg.pointer_d, res.cfg.screen_w) == (1.192, 74.4, 393)
    assert json.loads(store.config_path.read_text())["gain_x"] == 1.192  # not moved yet
    # The 15 Pro connects for the first time.
    connect(store, REAL_LINE)
    res = devices.resolve(store, apply=True)
    assert res.migrated
    assert res.switched
    p = store.load(OWNER_ID)
    assert p is not None
    assert (p.name, p.model, p.screen_w, p.screen_h) == ("My iPhone", "iPhone16,1", 393, 852)
    assert (p.scale_x, p.scale_y, p.gain_x, p.gain_y, p.pointer_d) == (
        1.4,
        1.34,
        1.192,
        1.101,
        74.4,
    )
    data = json.loads(store.config_path.read_text())
    assert not set(cm.PHONE_KEYS) & set(data)
    assert data["port"] == "/dev/ttyUSB0"
    assert store.active_id() == OWNER_ID
    # The effective config is unchanged by the move.
    again = devices.resolve(store, apply=True)
    assert (again.cfg.gain_x, again.cfg.pointer_d) == (1.192, 74.4)
    assert not again.switched


def test_read_only_resolve_writes_nothing(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.config_path.write_text(json.dumps(OWNER_CONFIG))
    connect(store, REAL_LINE)
    res = devices.resolve(store)
    assert res.profile is not None
    assert res.cfg.gain_x == 1.192
    assert not store.dir.exists()
    assert json.loads(store.config_path.read_text())["gain_x"] == 1.192


def test_profile_written_before_config_keys_are_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path)
    store.config_path.write_text(json.dumps(OWNER_CONFIG))
    connect(store, REAL_LINE)

    def crash(*a: object, **k: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(cm, "save", crash)  # crash between the two writes
    with pytest.raises(OSError, match="disk full"):
        devices.resolve(store, apply=True)
    assert store.load(OWNER_ID).gain_x == 1.192  # type: ignore[union-attr]
    assert json.loads(store.config_path.read_text())["gain_x"] == 1.192


# ------------------------------------------------------------------ switching


def test_switch_to_new_phone_and_back(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.save(Profile(OWNER_ID, "A", "iPhone16,1", 393, 852, scale_x=1.4))
    store.set_active(OWNER_ID)
    past = time.time() - 100
    os.utime(store.active_path, (past, past))
    b = "11:22:33:44:55:66"
    connect(store, line_for("B phone", "iPhone17,1", b))
    res = devices.resolve(store, apply=True)
    assert res.switched
    assert (res.cfg.screen_w, res.cfg.screen_h) == (402, 874)  # from the model table
    assert res.cfg.scale_x == cm.Config.scale_x  # defaults for a new phone
    assert store.active_id() == b
    assert store.load(OWNER_ID).scale_x == 1.4  # type: ignore[union-attr]
    # Phone A mirrors again later.
    connect(store, REAL_LINE, time.time() + 1)
    res = devices.resolve(store, apply=True)
    assert res.switched
    assert res.profile is not None
    assert res.profile.device_id == OWNER_ID


def test_manual_choice_wins_until_a_new_connection(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.save(Profile(OWNER_ID, "A", "iPhone16,1", 393, 852))
    store.save(Profile("11:22:33:44:55:66", "B", "iPhone17,1", 402, 874))
    connect(store, REAL_LINE, time.time() - 10)  # A mirrors
    store.set_active("11:22:33:44:55:66")  # chosen by hand afterwards
    res = devices.resolve(store, apply=True)
    assert res.profile is not None
    assert res.profile.name == "B"
    assert res.mirroring_other


def test_no_client_uses_last_active(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.save(Profile(OWNER_ID, "A", "iPhone16,1", 393, 852))
    store.set_active(OWNER_ID)
    res = devices.resolve(store, apply=True)
    assert res.profile is not None
    assert res.profile.name == "A"
    assert res.client is None


def test_nothing_known_is_a_clear_error(tmp_path: Path) -> None:
    res = devices.resolve(make_store(tmp_path), apply=True)
    assert res.profile is None
    assert res.problem is not None
    assert "Screen Mirroring" in res.problem
    assert "iphonectl setup" in res.problem


def test_unknown_model_asks_for_the_size(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    connect(store, line_for("Future", "iPhone99,1", "11:22:33:44:55:66"))
    res = devices.resolve(store, apply=True)
    assert res.problem is not None
    assert "--screen" in res.problem
    assert store.active_id() is None
