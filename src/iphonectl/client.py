"""Thin client for the daemon. Standard library only, so CLI calls start fast.

from iphonectl.client import Client
phone = Client()
phone.tap(196, 426)
phone.type_text("hello")
phone.key("ENTER")
"""

from __future__ import annotations

import contextlib
import json
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import paths


class DaemonError(Exception):
    """The daemon answered with an error. `kind` says which part failed."""

    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


class DaemonNotRunningError(DaemonError):
    def __init__(self, sock: Path) -> None:
        super().__init__(
            f"the daemon is not running ({sock}). Start it with `iphonectl daemon` "
            "or `systemctl --user start iphone-hid`",
            "not_running",
        )


class Client:
    def __init__(self, sock: Path | None = None, timeout: float = 120.0) -> None:
        self.sock_path = sock or paths.socket_path()
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._file: Any = None

    def _connect(self) -> None:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        try:
            s.connect(str(self.sock_path))
        except (FileNotFoundError, ConnectionRefusedError):
            s.close()
            raise DaemonNotRunningError(self.sock_path) from None
        self._sock, self._file = s, s.makefile("rwb")

    def close(self) -> None:
        for o in (self._file, self._sock):
            if o is not None:
                with contextlib.suppress(OSError):
                    o.close()
        self._sock = self._file = None

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def call(self, op: str, *, progress: Callable[[str], None] | None = None, **args: Any) -> Any:
        """Send one request; return its result or raise DaemonError.

        Long requests (calibrate) send progress lines first; they go to `progress`.
        """
        if self._file is None:
            self._connect()
        payload = json.dumps({"op": op, **args}) + "\n"
        try:
            self._file.write(payload.encode())
            self._file.flush()
            while True:
                line = self._file.readline()
                if not line:
                    break
                answer = json.loads(line)
                if "progress" not in answer:
                    break
                if progress is not None:
                    progress(str(answer["progress"]))
        except OSError as e:
            self.close()
            raise DaemonError(f"lost the connection to the daemon: {e}", "connection") from e
        if not line:
            self.close()
            raise DaemonError("the daemon closed the connection", "connection")
        if not answer.get("ok"):
            error, kind = str(answer.get("error", "unknown error")), answer.get("kind", "error")
            if kind == "usage" and error.startswith("unknown op"):
                error = (
                    f"the daemon does not know {op!r}: it runs an older version. Restart it "
                    "(`systemctl --user restart iphone-hid`, or stop `iphonectl daemon` and "
                    "start it again)"
                )
            raise DaemonError(error, kind)
        return answer.get("result")

    # ---- convenience -------------------------------------------------------
    def ping(self) -> bool:
        return bool(self.call("ping") == "PONG")

    def status(self) -> dict[str, Any]:
        return dict(self.call("status"))

    def tap(self, x: float, y: float) -> dict[str, Any]:
        return dict(self.call("tap", x=x, y=y))

    def double_tap(self, x: float, y: float) -> dict[str, Any]:
        return dict(self.call("double_tap", x=x, y=y))

    def long_press(self, x: float, y: float, ms: int | None = None) -> dict[str, Any]:
        return dict(self.call("long_press", x=x, y=y, ms=ms))

    def secondary(self, x: float | None = None, y: float | None = None) -> Any:
        return self.call("secondary", x=x, y=y)

    def point(self, x: float, y: float) -> dict[str, Any]:
        return dict(self.call("point", x=x, y=y))

    def where(self) -> dict[str, Any]:
        return dict(self.call("where"))

    def swipe(self, x: float, y: float, dx: float, dy: float) -> dict[str, Any]:
        return dict(self.call("swipe", x=x, y=y, dx=dx, dy=dy))

    def scroll(self, n: int) -> None:
        self.call("scroll", n=n)

    def type_text(self, text: str) -> dict[str, Any]:
        return dict(self.call("type", text=text))

    def key(self, name: str) -> None:
        self.call("key", name=name)

    def click(self) -> None:
        self.call("click")

    def release(self) -> None:
        self.call("release")

    def move(self, dx: int, dy: int) -> None:
        self.call("move", dx=dx, dy=dy)

    def raw(self, line: str) -> str:
        return str(self.call("raw", line=line))

    def bench(self, n: int = 10, seed: int | None = None) -> dict[str, Any]:
        return dict(self.call("bench", n=n, seed=seed))

    def reload(self) -> dict[str, Any]:
        return dict(self.call("reload"))

    def calibrate(
        self,
        force: bool = False,
        progress: Callable[[str], None] | None = None,
        seed: int | None = None,
    ) -> dict[str, Any]:
        return dict(self.call("calibrate", progress=progress, force=force, seed=seed))
