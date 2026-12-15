from __future__ import annotations

import io
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from iphonectl.frames import FrameSource, FrameWatcher, VisionError, read_jpeg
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
    full = screenshot(frame=p)
    assert full.size == (498, 1080)
    pts = screenshot(points=True, grid=50, frame=p)
    assert pts.size == (393, 852)
    r, g, b = pts.getpixel((210, 430))  # type: ignore[misc]
    assert min(r, g, b) > 200  # inside the phone: white, no black bars
