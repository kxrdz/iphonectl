"""Hardware simulation for tests: a fake iPhone screen and a fake ESP32 firmware."""

from __future__ import annotations

import queue
import random
import threading
from typing import Any

import numpy as np

from iphonectl.config import Config
from iphonectl.frames import FrameSource

W, H = 393, 852  # default simulated phone (iPhone 15 Pro)
RED = (255, 59, 48)


def ui_background(
    seed: int = 1,
    badge: tuple[int, int] | None = (300, 120),
    size: tuple[int, int] = (W, H),
) -> np.ndarray:
    """Something like a home screen: coloured icon squares on a gradient."""
    w, h = size
    rnd = np.random.default_rng(seed)
    img = np.zeros((h, w, 3), dtype=np.int16)
    img[..., 2] = np.linspace(40, 120, h, dtype=np.int16)[:, None]
    img[..., 1] = 30
    for row in range(6):
        for col in range(4):
            x, y = 27 + col * 90, 70 + row * 110
            img[y : y + 60, x : x + 60] = rnd.integers(30, 200, 3)
    if badge:  # static red notification badge (filled circle, r=11)
        yy, xx = np.ogrid[:h, :w]
        img[(xx - badge[0]) ** 2 + (yy - badge[1]) ** 2 <= 11**2] = RED
    return img


def draw_ring(img: np.ndarray, x: float, y: float, d: float = 60.0) -> None:
    """The iOS pointer: a ring and a centre dot that scale with the pointer size."""
    yy, xx = np.ogrid[: img.shape[0], : img.shape[1]]
    dist = np.sqrt((xx - x) ** 2 + (yy - y) ** 2)
    r = d / 2
    stroke = d / 15  # 4 pt at 60
    img[(dist <= r) & (dist >= r - stroke)] = RED
    img[dist <= d / 12] = RED  # centre dot, 5 pt radius at 60


class SimPhone:
    """Pointer physics: counts / scale, long moves overshoot by `gain`, noise."""

    def __init__(
        self,
        frames: FrameSource,
        start: tuple[float, float] = (100.0, 300.0),
        size: tuple[int, int] = (W, H),
        pointer_d: float = 60.0,
        scale: tuple[float, float] = (1.4, 1.34),
        gain: tuple[float, float] = (1.2, 1.1),
        noise: float = 2.0,
        latency: float = 0.01,
        seed: int = 7,
        background: np.ndarray | None = None,
        visible: bool = True,
        animation: bool = False,
        hover_icon: tuple[int, int] | None = None,
    ) -> None:
        self.frames = frames
        self.x, self.y = start
        self.w, self.h = size
        self.pointer_d = pointer_d
        self.scale, self.gain, self.noise, self.latency = scale, gain, noise, latency
        self.rnd = random.Random(seed)
        self.bg = ui_background(size=size) if background is None else background
        self.visible = visible
        self.moves: list[tuple[int, int]] = []
        self._render_lock = threading.Lock()
        self.animation = animation
        # A small red app icon that changes colour while the pointer hovers near
        # it (like a folder that dims under the pointer on the home screen).
        self.hover_icon = hover_icon
        self._anim_step = 0
        self._stop = threading.Event()
        self._anim: threading.Thread | None = None
        self.publish()
        if animation:
            self._anim = threading.Thread(target=self._animate, name="sim-anim", daemon=True)
            self._anim.start()

    def _animate(self) -> None:
        """A small grey patch moving back and forth (like the Clock icon), 20 fps."""
        while not self._stop.wait(0.05):
            self._anim_step += 1
            self.publish()

    def stop(self) -> None:
        self._stop.set()
        if self._anim is not None:
            self._anim.join()

    def render(self) -> np.ndarray:
        img = self.bg.copy()
        if self.animation:
            ax = 155 + abs(self._anim_step % 20 - 10)  # 10x10 patch around (160, 520)
            img[515:525, ax : ax + 10] = (200, 200, 200)
        if self.hover_icon is not None:
            hx, hy = self.hover_icon
            near = abs(self.x - hx) < 45 and abs(self.y - hy) < 45
            img[hy - 6 : hy + 6, hx - 6 : hx + 6] = (255, 110, 100) if near else (190, 40, 40)
        if self.visible:
            draw_ring(img, self.x, self.y, self.pointer_d)
        return img

    def publish(self) -> None:
        with self._render_lock:  # pointer moves and animation frames do not interleave
            self.frames.publish(points=self.render())

    def move(self, dx: int, dy: int) -> None:
        self.moves.append((dx, dy))
        px, py = dx / self.scale[0], dy / self.scale[1]
        if abs(px) >= 60:
            px *= self.gain[0]
        if abs(py) >= 60:
            py *= self.gain[1]
        self.x = min(max(self.x + px + self.rnd.uniform(-1, 1) * self.noise, 0), self.w - 1)
        self.y = min(max(self.y + py + self.rnd.uniform(-1, 1) * self.noise, 0), self.h - 1)
        # the frame shows up a little later, like over AirPlay
        threading.Timer(self.latency, self.publish).start()


class FakeFirmware:
    """Speaks the ESP32 text protocol; implements the serial Port protocol."""

    def __init__(
        self,
        phone: SimPhone | None = None,
        connected: bool = True,
        version: str | None = "2.0.0",
    ) -> None:
        self.phone = phone
        self.connected = connected
        self.version = version
        self.log: list[str] = []
        self.out: queue.Queue[bytes] = queue.Queue()
        self.out.put(b"READY\r\n")
        self.closed = False
        self.fail_next_write = False

    # Port protocol
    def write(self, data: bytes, /) -> int:
        if self.fail_next_write:
            self.fail_next_write = False
            raise OSError("device disconnected")
        for line in data.decode().splitlines():
            self.log.append(line)
            self.out.put((self._answer(line) + "\r\n").encode())
        return len(data)

    def readline(self) -> bytes:
        try:
            return self.out.get(timeout=0.05)
        except queue.Empty:
            return b""

    def reset_input_buffer(self) -> None:
        while not self.out.empty():
            self.out.get_nowait()

    def close(self) -> None:
        self.closed = True

    def _answer(self, line: str) -> str:
        cmd, _, rest = line.partition(" ")
        cmd = cmd.upper()
        if cmd == "PING":
            return "PONG"
        if cmd == "STATUS":
            return "OK CONNECTED" if self.connected else "OK DISCONNECTED"
        if cmd == "VERSION":
            return f"OK VERSION {self.version}" if self.version else "ERR unknown command: VERSION"
        if cmd in ("SET", "GET", "WAIT"):
            return "OK"
        hid = ("MOVE", "CLICK", "RCLICK", "DOWN", "UP", "DRAG", "SCROLL", "TYPE", "KEY")
        if cmd not in (*hid, "RELEASE", "HOME", "PUSH"):
            return f"ERR unknown command: {cmd}"
        if not self.connected:
            return "ERR iPhone not connected"
        if cmd == "MOVE" and self.phone is not None:
            dx, dy = (int(v) for v in rest.split())
            self.phone.move(dx, dy)
        if cmd == "KEY" and "FOO" in rest.upper():
            return "ERR unknown key: FOO"
        return "OK"


def phone_config(size: tuple[int, int] = (W, H), fast: bool = True, **values: Any) -> Config:
    """Config for a simulated phone of `size` points (what its profile would hold)."""
    cfg = Config(screen_w=size[0], screen_h=size[1], **values)
    if fast:
        fast_timing(cfg)
    return cfg


def fast_timing(cfg: Any) -> None:
    """Short frame waits for tests (the sim has 10 ms latency)."""
    cfg.latency_floor = 0.0
    cfg.quiet = 0.03
    cfg.max_wait = 0.4
