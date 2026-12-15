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
from . import devices, paths
from .config import Config, ConfigError
from .device import Device
from .frames import FrameSource, FrameWatcher, VisionError
from .serial_link import HIDError, NotConnectedError, Port, SerialLink
from .tracker import PointerTracker

log = logging.getLogger("iphonectl.daemon")


class DaemonRunningError(Exception):
    pass


class PhoneUnknownError(Exception):
    """No phone profile: the screen size and calibration are unknown."""


class ConfigFollower:
    """Keeps the effective config (machine config + active phone's profile) current.

    Before each request it checks the config file, the active marker, the active
    profile and the mirror's client file; when one changed it resolves again,
    which switches to a newly mirroring phone (and migrates old per-phone values
    from config.json). Learned values are written to the active profile only.
    """

    def __init__(self, cfg: Config, store: devices.Store | None = None) -> None:
        self.cfg = cfg
        self.store = store or devices.Store()
        self.res: devices.Resolved | None = None
        self.on_switch: Callable[[], None] | None = None  # e.g. forget the pointer
        self._sig: tuple[float, ...] | None = None

    @property
    def problem(self) -> str | None:
        """Why pointer and screen requests cannot run now (None = they can)."""
        return self.res.problem if self.res is not None else devices.NO_PROFILE

    @property
    def device_id(self) -> str | None:
        p = self.res.profile if self.res is not None else None
        return p.device_id if p is not None else None

    def refresh(self) -> bool:
        """Resolve again if a watched file changed. True if something changed."""
        sig = self.store.mtimes()
        if sig == self._sig:
            return False
        before = self.device_id
        try:
            res = devices.resolve(self.store, apply=True)
        except (ConfigError, OSError) as e:
            log.warning("config not reloaded: %s", e)
            self._sig = sig
            return False
        self._sig = self.store.mtimes()  # resolve may have written files
        self.res = res
        for k, v in res.cfg.to_dict().items():
            setattr(self.cfg, k, v)
        if res.migrated:
            log.info("per-phone values from %s moved into the profile", self.store.config_path)
        if res.profile is not None:
            log.info("active phone: %s", res.profile.label)
        elif res.problem:
            log.warning("%s", res.problem)
        if self.device_id != before and before is not None:
            log.info("switched phone: forgetting the pointer position")
            if self.on_switch:
                self.on_switch()
        return True

    def learned(self, cfg: Config) -> None:
        """Store values the tracker learned (gain, pointer size) for the active phone."""
        keys = ("gain_x", "gain_y", "pointer_d")
        res = self.res
        try:
            if res is not None and res.profile is not None:
                for k in keys:
                    setattr(res.profile, k, getattr(cfg, k))
                self.store.save(res.profile)
            elif res is not None and res.source == "legacy":  # not migrated yet
                machine, legacy = config_mod.read(self.store.config_path, warn=False)
                for k in keys:
                    setattr(machine, k, getattr(cfg, k))
                config_mod.save(machine, self.store.config_path, keep=(*legacy, *keys))
            else:
                return
        except (ConfigError, OSError) as e:
            log.warning("learned values not saved: %s", e)
            return
        self._sig = self.store.mtimes()

    def save_calibration(self, values: dict[str, float]) -> devices.Profile:
        """Write calibrated values into the active profile (with a timestamp)."""
        res = self.res
        if res is None or res.profile is None:
            raise ValueError(self.problem or devices.NO_PROFILE)
        p = res.profile
        for k, v in values.items():
            setattr(p, k, v)
        p.calibrated = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        self.store.save(p)
        self._sig = self.store.mtimes()
        for k, v in values.items():
            setattr(self.cfg, k, v)
        return p

    def status(self) -> dict[str, Any]:
        res = self.res
        if res is None:
            return {"device": None, "mirroring": None, "device_problem": self.problem}
        return {
            "device": res.device_info(),
            "mirroring": res.mirroring_info(),
            "device_problem": res.problem,
            "mirroring_other": res.mirroring_other,
        }


def _f(req: dict[str, Any], key: str) -> float:
    try:
        return float(req[key])
    except KeyError:
        raise ValueError(f"missing argument {key!r}") from None
    except (TypeError, ValueError):
        raise ValueError(f"argument {key!r} must be a number") from None


# Requests that need a known phone (screen size and calibration).
NEEDS_PHONE = {
    "tap",
    "double_tap",
    "long_press",
    "point",
    "where",
    "swipe",
    "bench",
    "calibrate",
}


class Service:
    """Dispatches requests to the device under one lock."""

    def __init__(self, dev: Device, follower: ConfigFollower | None = None) -> None:
        self.dev = dev
        self.follower = follower
        self.lock = threading.Lock()
        d = dev
        self.ops: dict[str, Callable[[dict[str, Any]], Any]] = {
            "ping": lambda r: d.ping(),
            "status": lambda r: self._status(),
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
            "calibrate": self._calibrate,
            "frame_check": lambda r: self._frame_check(),
        }
        self._progress: Callable[[str], None] = lambda msg: None

    def _status(self) -> dict[str, Any]:
        st = self.dev.status()
        if self.follower is not None:
            st.update(self.follower.status())
        return st

    def problem(self, op: str, req: dict[str, Any]) -> str | None:
        """Why `op` cannot run without a known phone, or None."""
        needs = op in NEEDS_PHONE or (op == "secondary" and req.get("x") is not None)
        if not needs:
            return None
        if self.follower is not None:
            return self.follower.problem
        return None if self.dev.cfg.screen_w else devices.NO_PROFILE

    def _calibrate(self, req: dict[str, Any]) -> dict[str, Any]:
        from .calibrate import calibrate

        if self.follower is None or self.follower.device_id is None:
            raise PhoneUnknownError(
                "calibration needs a phone profile: run `iphonectl setup` while the phone mirrors"
            )
        seed = req.get("seed")
        result = calibrate(
            self.dev.tracker,
            self.follower.save_calibration,
            self._progress,
            force=bool(req.get("force")),
            bench_n=int(req.get("bench", 5)),
            seed=int(seed) if seed is not None else None,
        )
        result["device_id"] = self.follower.device_id
        return result

    def _frame_check(self) -> dict[str, Any]:
        """Size of the newest frame and of its content (without black bars)."""
        from .geometry import content_box

        f = self.dev.frames.latest()
        if f is None:
            raise VisionError("no mirrored frames are arriving")
        img = f.image()
        box = content_box(img)
        return {
            "width": img.width,
            "height": img.height,
            "content": list(box) if box else None,
            "age": round(time.time() - f.t, 1),
        }

    def _check_phone(self, op: str, req: dict[str, Any]) -> None:
        problem = self.problem(op, req)
        if problem:
            raise PhoneUnknownError(problem)

    def _reload(self) -> dict[str, bool]:
        changed = self.follower.refresh() if self.follower else False
        if changed:
            self.dev.link.apply_settings()
        return {"reloaded": changed}

    def handle(
        self, req: dict[str, Any], progress: Callable[[str], None] | None = None
    ) -> dict[str, Any]:
        """Run one request. `progress` receives lines of long requests (calibrate)."""
        op = req.get("op")
        fn = self.ops.get(op) if isinstance(op, str) else None
        if fn is None:
            return {"ok": False, "kind": "usage", "error": f"unknown op {op!r}"}
        t0 = time.time()
        with self.lock:
            self._progress = progress or (lambda msg: None)
            try:
                if self.follower and op != "reload" and self.follower.refresh():
                    with contextlib.suppress(HIDError):
                        self.dev.link.apply_settings()
                self._check_phone(str(op), req)
                result = fn(req)
                answer: dict[str, Any] = {"ok": True, "result": result}
            except PhoneUnknownError as e:
                answer = {"ok": False, "kind": "setup", "error": str(e)}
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

    def _progress(self, msg: str) -> None:
        """An intermediate line before the answer: {"progress": "..."}."""
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            self.wfile.write((json.dumps({"progress": msg}) + "\n").encode())
            self.wfile.flush()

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
                answer = self.server.service.handle(req, self._progress)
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
    tracker = PointerTracker(cfg, link, frames, on_learn=follower.learned if follower else None)
    if follower is not None:
        follower.on_switch = tracker.forget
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
    cfg = cfg or Config()
    follower = ConfigFollower(cfg)
    follower.refresh()
    if follower.res is None:  # broken config: stop like before profiles existed
        config_mod.load(follower.store.config_path)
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
