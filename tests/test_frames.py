from __future__ import annotations

import io
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from iphonectl.frames import (
    FrameSource,
    FrameWatcher,
    VisionError,
    changed_pixels,
    read_jpeg,
)
from iphonectl.screen import screenshot


def jpeg(w: int = 1920, h: int = 1080, color: tuple[int, int, int] = (0, 0, 0)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "JPEG")
    return buf.getvalue()


def test_wait_settled_returns_after_quiet() -> None:
    fs = FrameSource()
    t0 = time.time()
    threading.Timer(0.02, fs.publish, kwargs={"points": np.zeros((1, 1, 3), np.int16)}).start()
    threading.Timer(0.05, fs.publish, kwargs={"points": np.ones((1, 1, 3), np.int16)}).start()
    f = fs.wait_settled(t0, latency_floor=0.0, quiet=0.05, max_wait=1.0, expect_change=True)
    assert f is not None
    assert f.seq == 2  # the last frame, not the first one
    assert 0.09 <= time.time() - t0 < 0.3


def test_wait_settled_caps_at_max_wait_while_frames_keep_coming() -> None:
    fs = FrameSource()
    stop = threading.Event()

    def spam() -> None:
        while not stop.is_set():
            fs.publish(points=np.zeros((1, 1, 3), np.int16))
            time.sleep(0.01)

    threading.Thread(target=spam, daemon=True).start()
    t0 = time.time()
    f = fs.wait_settled(t0, 0.0, quiet=0.05, max_wait=0.25)
    stop.set()
    assert f is not None
    assert 0.24 <= time.time() - t0 < 0.4


def test_wait_settled_without_change_ends_after_floor_plus_quiet() -> None:
    fs = FrameSource()
    fs.publish(points=np.zeros((1, 1, 3), np.int16))
    time.sleep(0.06)
    t0 = time.time()
    f = fs.wait_settled(t0, latency_floor=0.1, quiet=0.05, max_wait=1.0)
    assert f is not None
    assert 0.1 <= time.time() - t0 < 0.2


def test_wait_settled_expect_change_waits_for_a_fresh_frame() -> None:
    fs = FrameSource()
    fs.publish(points=np.zeros((1, 1, 3), np.int16))
    t0 = time.time()
    threading.Timer(0.1, fs.publish, kwargs={"points": np.ones((1, 1, 3), np.int16)}).start()
    f = fs.wait_settled(t0, latency_floor=0.0, quiet=0.03, max_wait=1.0, expect_change=True)
    assert f is not None
    assert f.seq == 2


def test_watcher_picks_up_frames(tmp_path: Path) -> None:
    p = tmp_path / "frame.jpg"
    w = FrameWatcher(p, poll=0.002).start()
    try:
        data = jpeg()
        p.write_bytes(data[: len(data) // 2])  # partly written: ignored
        time.sleep(0.03)
        assert w.latest() is None
        p.write_bytes(data)
        deadline = time.time() + 1
        while w.latest() is None and time.time() < deadline:
            time.sleep(0.005)
        f = w.latest()
        assert f is not None
        assert f.points(393, 852).shape == (852, 393, 3)
        assert f.points(440, 956).shape == (956, 440, 3)
    finally:
        w.stop()


def test_read_jpeg_missing_file(tmp_path: Path) -> None:
    with pytest.raises(VisionError, match="Screen Mirroring"):
        read_jpeg(tmp_path / "nope.jpg")


def test_screenshot_points_and_crop(tmp_path: Path) -> None:
    img = Image.new("RGB", (1920, 1080), (0, 0, 0))
    img.paste((255, 255, 255), (711, 0, 1209, 1080))  # the phone area
    p = tmp_path / "f.jpg"
    img.save(p, "JPEG", quality=95)
    full = screenshot(393, 852, frame=p)
    assert full.size == (498, 1080)
    pts = screenshot(393, 852, points=True, grid=50, frame=p)
    assert pts.size == (393, 852)
    r, g, b = pts.getpixel((210, 430))  # type: ignore[misc]
    assert min(r, g, b) > 200  # inside the phone: white, no black bars


# ------------------------------------------------------------ content-based settling


def test_changed_pixels() -> None:
    rnd = np.random.default_rng(3)
    a = rnd.integers(40, 200, (100, 100, 3)).astype(np.int16)
    assert changed_pixels(a, a.copy()) == 0
    noisy = a + rnd.integers(-20, 21, a.shape).astype(np.int16)
    assert changed_pixels(a, noisy) == 0  # compression noise is ignored
    patch = a.copy()
    patch[10:20, 30:40] += 50
    assert changed_pixels(a, patch) == 100


def scene(small: int = 0, big: int = 0) -> np.ndarray:
    """60x60 grey; a 3x3 patch at `small` (an animation), a 20x20 block at `big`."""
    img = np.full((60, 60, 3), 80, np.int16)
    sx = small % 50
    img[0:3, sx : sx + 3] = 250
    img[30:50, big % 40 : big % 40 + 20] = (255, 0, 0)
    return img


class Streamer:
    """Publishes frames every `period` seconds from a thread; `frame(i)` makes them."""

    def __init__(self, fs: FrameSource, frame: object, period: float = 0.05) -> None:
        self.fs, self.frame, self.period = fs, frame, period
        self.stop_ev = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        i = 0
        while not self.stop_ev.is_set():
            i += 1
            self.fs.publish(points=self.frame(i))  # type: ignore[operator]
            self.stop_ev.wait(self.period)

    def __enter__(self) -> Streamer:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop_ev.set()
        self.thread.join()


WAIT = {"latency_floor": 0.0, "quiet": 0.1, "max_wait": 0.8, "change_px": 50, "size": (60, 60)}


def test_small_animation_does_not_hold_the_wait() -> None:
    fs = FrameSource()
    moved = threading.Event()
    fs.publish(points=scene())

    def frame(i: int) -> np.ndarray:  # animation always; the "pointer" moves once
        return scene(small=i, big=10 if moved.is_set() else 0)

    with Streamer(fs, frame):
        t0 = time.time()
        threading.Timer(0.1, moved.set).start()
        f = fs.wait_settled(t0, expect_change=True, **WAIT)  # type: ignore[arg-type]
        took = time.time() - t0
    assert f is not None
    assert 0.2 <= took < 0.45  # ~quiet after the big change, well before max_wait


def test_big_changes_stream_until_max_wait() -> None:
    fs = FrameSource()
    fs.publish(points=scene())
    with Streamer(fs, lambda i: scene(big=i * 7), period=0.03):
        t0 = time.time()
        f = fs.wait_settled(t0, **WAIT)  # type: ignore[arg-type]
        took = time.time() - t0
    assert f is not None
    assert 0.79 <= took < 0.95


def test_expect_change_ignores_small_changes() -> None:
    fs = FrameSource()
    fs.publish(points=scene())
    with Streamer(fs, lambda i: scene(small=i)):
        t0 = time.time()
        f = fs.wait_settled(t0, expect_change=True, **WAIT)  # type: ignore[arg-type]
        took = time.time() - t0
    assert f is not None
    assert f.seq > 1  # the newest frame, although none was significant
    assert 0.79 <= took < 0.95


def test_static_screen_times_like_arrival_only() -> None:
    def run(change_px: int | None) -> float:
        fs = FrameSource()
        fs.publish(points=scene())
        time.sleep(0.05)
        t0 = time.time()
        threading.Timer(0.08, fs.publish, kwargs={"points": scene(big=15)}).start()
        kw = {**WAIT, "change_px": change_px}
        f = fs.wait_settled(t0, expect_change=True, **kw)  # type: ignore[arg-type]
        assert f is not None
        assert f.seq == 2
        return time.time() - t0

    arrival, content = run(None), run(50)
    assert 0.17 <= content < 0.3
    assert abs(content - arrival) < 0.03


def test_decode_and_diff_cost_of_one_frame() -> None:
    from iphonectl.frames import Frame

    rnd = np.random.default_rng(5)
    noise = rnd.integers(0, 255, (1080, 1920, 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(noise).save(buf, "JPEG", quality=85)  # worst case: busy content
    data = buf.getvalue()
    prev = Frame(1, 0.0, data).points(393, 852)
    best = 1.0
    for i in range(5):
        t = time.perf_counter()
        changed_pixels(prev, Frame(i + 2, 0.0, data).points(393, 852))
        best = min(best, time.perf_counter() - t)
    print(f"\ndecode + diff of one 1920x1080 frame: {best * 1000:.1f} ms")
    assert best < 0.06


def test_screenshot_of_another_phone(tmp_path: Path) -> None:
    """A 440x956 phone (16 Pro Max): the crop and the points image follow its size."""
    img = Image.new("RGB", (1920, 1080), (0, 0, 0))
    w = round(1080 * 440 / 956)  # 497
    x0 = (1920 - w) // 2
    img.paste((255, 255, 255), (x0, 0, x0 + w, 1080))
    p = tmp_path / "f.jpg"
    img.save(p, "JPEG", quality=95)
    assert screenshot(440, 956, frame=p).size == (w, 1080)
    pts = screenshot(440, 956, points=True, frame=p)
    assert pts.size == (440, 956)
    for xy in ((2, 478), (437, 478), (220, 2), (220, 953)):
        assert min(pts.getpixel(xy)) > 200  # type: ignore[arg-type]


def test_change_px_needs_a_size() -> None:
    with pytest.raises(ValueError, match="screen size"):
        FrameSource().wait_settled(0.0, 0.0, 0.05, 0.1, change_px=10)
