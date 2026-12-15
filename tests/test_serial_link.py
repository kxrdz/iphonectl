from __future__ import annotations

import pytest

from iphonectl.config import Config
from iphonectl.serial_link import HIDError, NotConnectedError, SerialLink
from sim import FakeFirmware


def link_with(fw_list: list[FakeFirmware]) -> SerialLink:
    it = iter(fw_list)
    return SerialLink(Config(), opener=lambda cfg: next(it), boot_timeout=0.5)


def test_open_applies_settings_and_reads_version() -> None:
    fw = FakeFirmware()
    link = link_with([fw])
    assert link.request("PING") == "PONG"
    assert fw.log[:4] == ["SET STEP 10", "SET DELAY 15", "SET CLICKMS 60", "VERSION"]
    assert link.firmware == "2.0.0"


def test_old_firmware_without_version() -> None:
    link = link_with([FakeFirmware(version=None)])
    assert link.request("PING") == "PONG"
    assert link.firmware is None


def test_ready_mid_session_reapplies_settings() -> None:
    fw = FakeFirmware()
    link = link_with([fw])
    link.request("PING")
    fw.out.put(b"READY\r\n")  # ESP32 reset
    link.request("PING")
    assert fw.log[-4:] == ["SET STEP 10", "SET DELAY 15", "SET CLICKMS 60", "VERSION"]


def test_error_closes_and_next_request_reopens_without_retry() -> None:
    fw1, fw2 = FakeFirmware(), FakeFirmware()
    link = link_with([fw1, fw2])
    link.request("PING")
    fw1.fail_next_write = True
    assert link.request("CLICK").startswith("ERR serial")
    assert fw1.closed
    assert "CLICK" not in fw2.log  # not repeated
    assert link.request("PING") == "PONG"
    assert fw2.log[-1] == "PING"


def test_open_failure_is_reported() -> None:
    def boom(cfg: Config) -> FakeFirmware:
        raise OSError("no such device")

    link = SerialLink(Config(), opener=boom)
    assert "not usable" in link.request("PING")


def test_cmd_raises_typed_errors() -> None:
    link = link_with([FakeFirmware(connected=False)])
    with pytest.raises(NotConnectedError, match="not connected"):
        link.cmd("CLICK")
    with pytest.raises(HIDError):
        link.cmd("BOGUS")
    with pytest.raises(HIDError, match="one command"):
        link.request("PING\nCLICK")
