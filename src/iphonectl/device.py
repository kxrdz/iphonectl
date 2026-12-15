"""Actions on the phone. Runs inside the daemon (owns link, frames, tracker)."""

from __future__ import annotations

import re
import statistics
import time
from typing import Any

from .config import Config
from .frames import FrameSource
from .serial_link import HIDError, SerialLink
from .tracker import LONG_MOVE, PointerTracker

MAX_LONGPRESS_MS = 10_000
TYPE_CHUNK = 200
_SKIPPED = re.compile(r"(\d+) chars? skipped")
_MOVING_RAW = ("MOVE", "HOME", "PUSH", "DRAG")


class Device:
    def __init__(
        self, cfg: Config, link: SerialLink, frames: FrameSource, tracker: PointerTracker
    ) -> None:
        self.cfg, self.link, self.frames, self.tracker = cfg, link, frames, tracker

    # ------------------------------------------------------------ info
    def status(self) -> dict[str, Any]:
        out: dict[str, Any] = {"esp32": False, "connected": False, "firmware": None}
        answer = self.link.request("PING")
        out["esp32"] = answer == "PONG"
        if not out["esp32"]:
            out["esp32_error"] = answer
        else:
            out["connected"] = self.link.request("STATUS") == "OK CONNECTED"
            out["firmware"] = self.link.firmware
        f = self.frames.latest()
        out["frame_age"] = round(time.time() - f.t, 1) if f else None
        p = self.tracker.pos
        out["pointer"] = [round(p[0], 1), round(p[1], 1)] if p else None
        out["gain"] = [self.cfg.gain_x, self.cfg.gain_y]
        out["pointer_d"] = self.cfg.pointer_d
        return out

    def ping(self) -> str:
        return self.link.cmd("PING")

    # ------------------------------------------------------------ pointing
    def point(self, x: float, y: float) -> dict[str, Any]:
        return self.tracker.go_to(x, y).as_dict()

    def where(self) -> dict[str, Any]:
        x, y = self.tracker.locate()
        return {"x": round(x, 1), "y": round(y, 1)}

    def tap(self, x: float, y: float) -> dict[str, Any]:
        t0 = time.time()
        r = self.tracker.go_to(x, y).as_dict()
        self.link.cmd("CLICK")
        r["seconds"] = round(time.time() - t0, 3)
        return r

    def double_tap(self, x: float, y: float) -> dict[str, Any]:
        t0 = time.time()
        r = self.tracker.go_to(x, y).as_dict()
        self.link.cmd("CLICK")
        time.sleep(self.cfg.doubletap_ms / 1000)
        self.link.cmd("CLICK")
        r["seconds"] = round(time.time() - t0, 3)
        return r

    def long_press(self, x: float, y: float, ms: int | None = None) -> dict[str, Any]:
        ms = self.cfg.longpress_ms if ms is None else int(ms)
        if not 50 <= ms <= MAX_LONGPRESS_MS:
            raise HIDError(f"long press must be 50..{MAX_LONGPRESS_MS} ms, got {ms}")
        t0 = time.time()
        r = self.tracker.go_to(x, y).as_dict()
        self.link.cmd("DOWN")
        try:
            time.sleep(ms / 1000)
        finally:
            try:
                self.link.cmd("UP")
            except HIDError:
                self.link.request("RELEASE")
                raise
        r["seconds"] = round(time.time() - t0, 3)
        return r

    def secondary(self, x: float | None = None, y: float | None = None) -> dict[str, Any]:
        """Right click (opens the AssistiveTouch menu), optionally at (x, y)."""
        r: dict[str, Any] = {}
        if x is not None and y is not None:
            r = self.tracker.go_to(x, y).as_dict()
        self.link.cmd("RCLICK")
        return r

    def _counts(self, dx: float, dy: float) -> tuple[int, int]:
        c = self.cfg
        gx = c.gain_x if abs(dx) >= LONG_MOVE else 1.0
        gy = c.gain_y if abs(dy) >= LONG_MOVE else 1.0
        return round(dx * c.scale_x / gx), round(dy * c.scale_y / gy)

    def swipe(self, x: float, y: float, dx: float, dy: float) -> dict[str, Any]:
        t0 = time.time()
        r = self.tracker.go_to(x, y).as_dict()
        cx, cy = self._counts(dx, dy)
        try:
            self.link.cmd(f"DRAG {cx} {cy}")
        finally:
            self.tracker.forget()
        r["seconds"] = round(time.time() - t0, 3)
        return r

    # ------------------------------------------------------------ plain HID
    def click(self) -> None:
        self.link.cmd("CLICK")

    def scroll(self, n: int) -> None:
        self.link.cmd(f"SCROLL {int(n)}")

    def key(self, name: str) -> None:
        name = name.strip()
        if not name or any(ch in name for ch in "\r\n"):
            raise HIDError("key name must be one line, e.g. ENTER or GUI+H")
        self.link.cmd(f"KEY {name}")

    def type_text(self, text: str) -> dict[str, Any]:
        skipped = sum(1 for ch in text if ch != "\n" and not (32 <= ord(ch) < 127 or ch == "\t"))
        sent = 0
        for i, line in enumerate(text.split("\n")):
            if i:
                self.link.cmd("KEY ENTER")
            clean = "".join(ch for ch in line if 32 <= ord(ch) < 127 or ch == "\t")
            for j in range(0, len(clean), TYPE_CHUNK):
                answer = self.link.cmd("TYPE " + clean[j : j + TYPE_CHUNK])
                m = _SKIPPED.search(answer)
                if m:  # firmware skipped characters we thought were fine
                    skipped += int(m.group(1))
            sent += len(clean)
        return {"typed": sent, "skipped": skipped}

    def release(self) -> None:
        self.link.cmd("RELEASE")

    def move(self, dx: int, dy: int) -> None:
        try:
            self.link.cmd(f"MOVE {int(dx)} {int(dy)}")
        finally:
            self.tracker.forget()

    def home_corner(self) -> None:
        try:
            self.link.cmd("HOME")
        finally:
            self.tracker.forget()

    def raw(self, line: str) -> str:
        try:
            return self.link.request(line)
        finally:
            if line.strip().upper().startswith(_MOVING_RAW):
                self.tracker.forget()

    # ------------------------------------------------------------ bench
    def bench(self, n: int, seed: int | None = None) -> dict[str, Any]:
        if not 1 <= n <= 200:
            raise HIDError("bench: n must be 1..200")
        runs = self.tracker.bench(n, seed)
        secs = [float(r["seconds"]) for r in runs]
        errs = [float(r["error"]) for r in runs]
        wig = [int(r["wiggles"]) for r in runs]
        return {
            "runs": runs,
            "summary": {
                "n": n,
                "seconds_median": round(statistics.median(secs), 3),
                "seconds_max": round(max(secs), 3),
                "error_median": round(statistics.median(errs), 1),
                "error_max": round(max(errs), 1),
                "wiggles_total": sum(wig),
            },
        }
