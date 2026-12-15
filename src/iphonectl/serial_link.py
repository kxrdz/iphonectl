"""The daemon's connection to the ESP32 firmware (text protocol, one line each way).

Opening the port resets the ESP32 (the CP210x driver toggles DTR/RTS), so only
the daemon opens it, once, and keeps it open.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable
from typing import Protocol

from .config import Config
from .paths import find_serial_port

log = logging.getLogger("iphonectl.serial")


class HIDError(Exception):
    """The ESP32 answered ERR, or the port is not usable."""


class NotConnectedError(HIDError):
    """The iPhone is not connected to the ESP32 over Bluetooth."""


class Port(Protocol):
    def write(self, data: bytes, /) -> int | None: ...
    def readline(self) -> bytes: ...
    def reset_input_buffer(self) -> None: ...
    def close(self) -> None: ...


def open_serial(cfg: Config) -> Port:
    import serial  # pyserial

    s = serial.Serial()
    s.port = find_serial_port(cfg.port)
    s.baudrate = cfg.baud
    s.timeout = 0.2
    s.dtr = False
    s.rts = False
    s.open()
    return s


class SerialLink:
    def __init__(
        self,
        cfg: Config,
        opener: Callable[[Config], Port] = open_serial,
        boot_timeout: float = 5.0,
    ) -> None:
        self.cfg = cfg
        self._opener = opener
        self._boot_timeout = boot_timeout
        self._port: Port | None = None
        self._lock = threading.Lock()
        self._need_setup = False
        self.firmware: str | None = None

    # ------------------------------------------------------------ port handling
    def _open(self) -> None:
        port = self._opener(self.cfg)
        deadline = time.time() + self._boot_timeout
        while time.time() < deadline:  # the ESP32 resets on open -> wait for READY
            if b"READY" in port.readline():
                break
        port.reset_input_buffer()
        self._port = port
        log.info("port %s open", find_serial_port(self.cfg.port))
        self._setup()

    def _setup(self) -> None:
        self._need_setup = False
        for line in self.settings_commands():
            self._xfer(line)
        answer = self._xfer("VERSION")
        self.firmware = answer[len("OK VERSION ") :] if answer.startswith("OK VERSION") else None

    def settings_commands(self) -> list[str]:
        c = self.cfg
        return [f"SET STEP {c.step}", f"SET DELAY {c.delay}", f"SET CLICKMS {c.clickms}"]

    def close(self) -> None:
        if self._port is not None:
            with contextlib.suppress(OSError):
                self._port.close()
        self._port = None

    def _xfer(self, line: str, timeout: float = 60.0) -> str:
        assert self._port is not None
        self._port.write((line + "\n").encode())
        deadline = time.time() + timeout
        while time.time() < deadline:
            raw = self._port.readline()
            if not raw:
                continue
            text = raw.decode(errors="replace").strip()
            if text.startswith(("OK", "ERR", "PONG")):
                return text
            if text == "READY":  # the ESP32 reset unexpectedly
                log.warning("ESP32 reset detected; settings will be re-applied")
                self._need_setup = True
        raise TimeoutError(f"no answer from the ESP32 to {line.split(maxsplit=1)[0]}")

    # ------------------------------------------------------------ public
    def request(self, line: str) -> str:
        """Send one command; return the raw answer (OK…/ERR…/PONG).

        Never retries: after an error the command may already have run (e.g. a
        click). The port is reopened on the next request instead.
        """
        if "\n" in line or "\r" in line:
            raise HIDError("one command per line")
        with self._lock:
            if self._port is None:
                try:
                    self._open()
                except Exception as e:  # noqa: BLE001 - report any open failure
                    self.close()
                    return f"ERR port {find_serial_port(self.cfg.port)} not usable: {e}"
            try:
                answer = self._xfer(line)
                if self._need_setup:
                    self._setup()
            except Exception as e:  # noqa: BLE001 - serial errors of any kind
                self.close()
                return f"ERR serial: {e}"
            return answer

    def cmd(self, line: str) -> str:
        """Like request, but raises HIDError / NotConnectedError on ERR."""
        answer = self.request(line)
        if answer.startswith("ERR"):
            msg = answer[4:].strip()
            if "not connected" in msg:
                raise NotConnectedError(
                    "iPhone not connected over Bluetooth (is 'ESP32-Maus' connected "
                    "in the iPhone's Bluetooth settings?)"
                )
            raise HIDError(msg)
        return answer

    def apply_settings(self) -> None:
        for line in self.settings_commands():
            self.cmd(line)

    def move(self, dx: int, dy: int) -> None:
        self.cmd(f"MOVE {int(dx)} {int(dy)}")
