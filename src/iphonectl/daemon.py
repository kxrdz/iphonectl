"""The daemon: owns the serial port, the frame watcher and the pointer tracker.

Protocol on the unix socket: one JSON object per line each way.
    request:  {"op": "tap", "x": 196, "y": 426}
    answer:   {"ok": true, "result": {...}}  or  {"ok": false, "error": "...", "kind": "..."}
Whole actions run one at a time (one lock), so taps from two clients never mix.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import signal
import socket
import socketserver
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import config as config_mod
from . import paths
from .config import Config, ConfigError
from .device import Device
from .frames import FrameSource, FrameWatcher, VisionError
from .serial_link import HIDError, NotConnectedError, Port, SerialLink
from .tracker import PointerTracker

log = logging.getLogger("iphonectl.daemon")


class DaemonRunningError(Exception):
    pass


class ConfigFollower:
    """Reloads the config when the file changes; saves learned values."""

    def __init__(self, cfg: Config, path: Path) -> None:
        self.cfg, self.path = cfg, path
        self._mtime = self._stat()

    def _stat(self) -> float:
        try:
            return self.path.stat().st_mtime
        except FileNotFoundError:
            return 0.0

    def refresh(self) -> bool:
        """Reload if the file changed on disk. True if something changed."""
        m = self._stat()
        if m == self._mtime:
            return False
        self._mtime = m
        try:
            new = config_mod.load(self.path)
        except ConfigError as e:
            log.warning("config not reloaded: %s", e)
            return False
        for k, v in new.to_dict().items():
            setattr(self.cfg, k, v)
        log.info("config reloaded from %s", self.path)
        return True

    def save(self, cfg: Config) -> None:
        config_mod.save(cfg, self.path)
        self._mtime = self._stat()


def _f(req: dict[str, Any], key: str) -> float:
    try:
        return float(req[key])
    except KeyError:
        raise ValueError(f"missing argument {key!r}") from None
    except (TypeError, ValueError):
        raise ValueError(f"argument {key!r} must be a number") from None


class Service:
    """Dispatches requests to the device under one lock."""

    def __init__(self, dev: Device, follower: ConfigFollower | None = None) -> None:
        self.dev = dev
        self.follower = follower
        self.lock = threading.Lock()
        d = dev
        self.ops: dict[str, Callable[[dict[str, Any]], Any]] = {
            "ping": lambda r: d.ping(),
            "status": lambda r: d.status(),
            "tap": lambda r: d.tap(_f(r, "x"), _f(r, "y")),
            "double_tap": lambda r: d.double_tap(_f(r, "x"), _f(r, "y")),
            "long_press": lambda r: d.long_press(_f(r, "x"), _f(r, "y"), r.get("ms")),
            "secondary": lambda r: d.secondary(r.get("x"), r.get("y")),
            "point": lambda r: d.point(_f(r, "x"), _f(r, "y")),
            "where": lambda r: d.where(),
            "swipe": lambda r: d.swipe(_f(r, "x"), _f(r, "y"), _f(r, "dx"), _f(r, "dy")),
            "scroll": lambda r: d.scroll(int(_f(r, "n"))),
            "type": lambda r: d.type_text(str(r.get("text", ""))),
            "key": lambda r: d.key(str(r.get("name", ""))),
            "click": lambda r: d.click(),
            "release": lambda r: d.release(),
            "move": lambda r: d.move(int(_f(r, "dx")), int(_f(r, "dy"))),
            "home_corner": lambda r: d.home_corner(),
            "raw": lambda r: d.raw(str(r.get("line", ""))),
            "forget": lambda r: d.tracker.forget(),
            "bench": lambda r: d.bench(int(r.get("n", 10)), r.get("seed")),
            "reload": lambda r: self._reload(),
        }

    def _reload(self) -> dict[str, bool]:
        changed = self.follower.refresh() if self.follower else False
        if changed:
            self.dev.link.apply_settings()
        return {"reloaded": changed}

    def handle(self, req: dict[str, Any]) -> dict[str, Any]:
        op = req.get("op")
        fn = self.ops.get(op) if isinstance(op, str) else None
        if fn is None:
            return {"ok": False, "kind": "usage", "error": f"unknown op {op!r}"}
        t0 = time.time()
        with self.lock:
            try:
                if self.follower and op != "reload" and self.follower.refresh():
                    with contextlib.suppress(HIDError):
                        self.dev.link.apply_settings()
                result = fn(req)
                answer: dict[str, Any] = {"ok": True, "result": result}
            except NotConnectedError as e:
                answer = {"ok": False, "kind": "not_connected", "error": str(e)}
            except HIDError as e:
                answer = {"ok": False, "kind": "hid", "error": str(e)}
            except VisionError as e:
                answer = {"ok": False, "kind": "vision", "error": str(e)}
            except (ValueError, TypeError) as e:
                answer = {"ok": False, "kind": "usage", "error": str(e)}
            except Exception as e:
                log.exception("op %s failed", op)
                answer = {"ok": False, "kind": "internal", "error": f"{type(e).__name__}: {e}"}
        status = "ok" if answer["ok"] else f"{answer['kind']}: {answer['error']}"
        log.info("%-12s %6.0f ms  %s", op, (time.time() - t0) * 1000, status[:120])
        return answer


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    service: Service


class _Handler(socketserver.StreamRequestHandler):
    server: _Server

    def handle(self) -> None:
        for raw in self.rfile:
            line = raw.decode(errors="replace").strip()
            if not line:
                continue
            try:
                req = json.loads(line)
                if not isinstance(req, dict):
                    raise TypeError("request must be a JSON object")  # noqa: TRY301
            except (json.JSONDecodeError, TypeError) as e:
                answer: dict[str, Any] = {"ok": False, "kind": "usage", "error": str(e)}
            else:
                answer = self.server.service.handle(req)
            try:
                self.wfile.write((json.dumps(answer) + "\n").encode())
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return


def claim_socket(path: Path) -> None:
    """Remove a stale socket file; raise if a daemon is listening."""
    if not path.exists():
        return
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(str(path))
    except OSError:
        path.unlink(missing_ok=True)
        return
    finally:
        s.close()
    raise DaemonRunningError(f"a daemon is already running on {path}")


def build(
    cfg: Config,
    frames: FrameSource,
    opener: Callable[[Config], Port] | None = None,
    follower: ConfigFollower | None = None,
) -> Service:
    link = SerialLink(cfg, opener) if opener else SerialLink(cfg)
    tracker = PointerTracker(cfg, link, frames, on_learn=follower.save if follower else None)
    return Service(Device(cfg, link, frames, tracker), follower)


def serve(service: Service, sock: Path, ready: threading.Event | None = None) -> None:
    claim_socket(sock)
    sock.parent.mkdir(parents=True, exist_ok=True)
    old_umask = os.umask(0o177)  # socket only for this user
    try:
        srv = _Server(str(sock), _Handler)
    finally:
        os.umask(old_umask)
    srv.service = service
    stop = threading.Event()

    def _shutdown(*_: object) -> None:
        if not stop.is_set():
            stop.set()
            threading.Thread(target=srv.shutdown, daemon=True).start()

    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, _shutdown)
        signal.signal(signal.SIGINT, _shutdown)
    log.info("listening on %s", sock)
    if ready:
        ready.set()
    try:
        srv.serve_forever(poll_interval=0.2)
    finally:
        srv.server_close()
        sock.unlink(missing_ok=True)
        log.info("stopped")


def run(cfg: Config | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
    cfg_path = paths.config_path()
    cfg = cfg or config_mod.load(cfg_path)
    follower = ConfigFollower(cfg, cfg_path)
    frames = FrameWatcher(paths.frame_path()).start()
    service = build(cfg, frames, follower=follower)
    sock = paths.socket_path()
    try:
        claim_socket(sock)
    except DaemonRunningError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    # Open the port right away, so the ESP32 reset happens now, not on the first tap.
    answer = service.dev.link.request("PING")
    if answer != "PONG":
        log.warning("ESP32 not ready yet: %s", answer)
    else:
        log.info("ESP32 ok, firmware %s", service.dev.link.firmware or "unknown (< 2.0)")
    try:
        serve(service, sock)
    finally:
        frames.stop()
        service.dev.link.close()
    return 0
