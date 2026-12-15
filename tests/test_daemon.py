from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from iphonectl import daemon
from iphonectl.client import Client, DaemonError, DaemonNotRunningError
from iphonectl.config import Config
from iphonectl.frames import FrameSource
from sim import FakeFirmware, SimPhone, fast_timing


class Rig:
    def __init__(self, tmp: Path, connected: bool = True) -> None:
        self.cfg = Config()
        fast_timing(self.cfg)
        self.frames = FrameSource()
        self.phone = SimPhone(self.frames)
        self.fw = FakeFirmware(self.phone, connected=connected)
        self.service = daemon.build(self.cfg, self.frames, opener=lambda cfg: self.fw)
        self.sock = tmp / "d.sock"
        ready = threading.Event()
        self.thread = threading.Thread(
            target=daemon.serve, args=(self.service, self.sock, ready), daemon=True
        )
        self.thread.start()
        assert ready.wait(5)

    def client(self) -> Client:
        return Client(self.sock, timeout=20)

    def hid_log(self) -> list[str]:
        """Commands after the setup, without MOVEs."""
        return [c for c in self.fw.log if not c.startswith(("SET", "VERSION", "MOVE"))]


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    r = Rig(tmp_path)
    yield r
    r.service.dev.link.close()


def test_status_and_ping(rig: Rig) -> None:
    with rig.client() as c:
        assert c.ping()
        st = c.status()
    assert st["esp32"] is True
    assert st["connected"] is True
    assert st["firmware"] == "2.0.0"


def test_tap_points_then_clicks(rig: Rig) -> None:
    with rig.client() as c:
        r = c.tap(196, 426)
    assert r["error"] <= 8
    assert rig.hid_log()[-1] == "CLICK"
    assert any(x.startswith("MOVE") for x in rig.fw.log)


def test_double_tap_and_long_press(rig: Rig) -> None:
    with rig.client() as c:
        c.double_tap(100, 200)
        assert rig.hid_log()[-2:] == ["CLICK", "CLICK"]
        c.long_press(100, 200, 150)
        assert rig.hid_log()[-2:] == ["DOWN", "UP"]


def test_long_press_too_long_is_rejected_before_moving(rig: Rig) -> None:
    n = len(rig.fw.log)
    with rig.client() as c, pytest.raises(DaemonError, match="long press"):
        c.long_press(100, 200, 60_000)
    assert len(rig.fw.log) == n


def test_swipe_forgets_pointer(rig: Rig) -> None:
    with rig.client() as c:
        c.swipe(196, 600, 0, -300)
        assert rig.hid_log()[-1].startswith("DRAG 0 -")
        assert c.status()["pointer"] is None


def test_type_reports_skipped(rig: Rig) -> None:
    with rig.client() as c:
        r = c.type_text("Grüße\nok")
    assert r == {"typed": 5, "skipped": 2}
    assert rig.hid_log()[-3:] == ["TYPE Gre", "KEY ENTER", "TYPE ok"]


def test_errors_have_kinds(rig: Rig) -> None:
    with rig.client() as c:
        with pytest.raises(DaemonError) as e:
            c.key("FOO")
        assert e.value.kind == "hid"
        with pytest.raises(DaemonError) as e:
            c.call("nonsense")
        assert e.value.kind == "usage"
        with pytest.raises(DaemonError) as e:
            c.call("tap", x="a", y=1)
        assert e.value.kind == "usage"
        assert c.ping()  # still alive


def test_not_connected(tmp_path: Path) -> None:
    rig = Rig(tmp_path, connected=False)
    with rig.client() as c, pytest.raises(DaemonError) as e:
        c.tap(10, 10)
    assert e.value.kind == "not_connected"
    assert "not connected" in str(e.value)


def test_actions_do_not_interleave(rig: Rig) -> None:
    errors: list[Exception] = []

    def tapper(x: float) -> None:
        try:
            with rig.client() as c:
                c.tap(x, 400)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    ts = [threading.Thread(target=tapper, args=(x,)) for x in (100, 300)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errors
    clicks = [i for i, c in enumerate(rig.fw.log) if c == "CLICK"]
    assert len(clicks) == 2
    # no MOVE of the second tap before the first CLICK finished it: the moves
    # between the two clicks all belong to the second tap
    assert all(c.startswith("MOVE") for c in rig.fw.log[clicks[0] + 1 : clicks[1]])


def test_second_daemon_refused(rig: Rig) -> None:
    with pytest.raises(daemon.DaemonRunningError):
        daemon.claim_socket(rig.sock)


def test_stale_socket_removed(tmp_path: Path) -> None:
    import socket

    p = tmp_path / "stale.sock"
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(p))
    s.close()  # file stays, nobody listens
    daemon.claim_socket(p)
    assert not p.exists()


def test_client_without_daemon(tmp_path: Path) -> None:
    with pytest.raises(DaemonNotRunningError, match="iphonectl daemon"):
        Client(tmp_path / "none.sock").ping()


def test_socket_is_private(rig: Rig) -> None:
    assert rig.sock.stat().st_mode & 0o077 == 0
