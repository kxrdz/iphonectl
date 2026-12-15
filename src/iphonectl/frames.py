"""Newest mirrored frame, kept in memory by a watcher thread.

UxPlay (scripts/uxplay-start.sh) overwrites one JPEG file with every frame the
iPhone sends. The iPhone only sends frames when the screen changes, so "no new
frame" means "nothing changed". The watcher polls the file's mtime, stores the
raw bytes with their arrival time and decodes lazily.
"""

from __future__ import annotations

import io
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from .geometry import phone_rect

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage

    from .vision import Image

JPEG_SOI = b"\xff\xd8"
JPEG_EOI = b"\xff\xd9"


class VisionError(Exception):
    """No usable frame, or the pointer could not be found."""


def missing_frame_message(path: Path) -> str:
    return (
        f"no mirrored frame at {path}. Start the mirror (scripts/uxplay-start.sh or "
        "`systemctl --user start iphone-mirror`) and on the iPhone open Control Centre "
        "-> Screen Mirroring -> iPhone-Spiegel"
    )


def read_jpeg(path: Path, attempts: int = 20) -> bytes:
    """Bytes of a completely written JPEG; retries while UxPlay is writing."""
    for _ in range(attempts):
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise VisionError(missing_frame_message(path)) from None
        if data.startswith(JPEG_SOI) and data.endswith(JPEG_EOI):
            return data
        time.sleep(0.005)
    raise VisionError(f"{path} stays incomplete; is the mirror pipeline broken?")


def decode(data: bytes) -> PILImage:
    from PIL import Image

    img = Image.open(io.BytesIO(data))
    img.load()
    return img.convert("RGB")


def crop_phone(img: PILImage, screen_w: int, screen_h: int) -> PILImage:
    return img.crop(phone_rect(img.width, img.height, screen_w, screen_h))


class Frame:
    """One mirrored frame. `t` = when it was written (wall clock, like time.time())."""

    def __init__(
        self,
        seq: int,
        t: float,
        data: bytes | None = None,
        points: Image | None = None,
    ) -> None:
        self.seq, self.t, self._data = seq, t, data
        self._points = points
        self._lock = threading.Lock()

    def image(self) -> PILImage:
        if self._data is None:
            from PIL import Image

            assert self._points is not None
            return Image.fromarray(self._points.astype("uint8"), "RGB")
        return decode(self._data)

    def points(self, screen_w: int, screen_h: int) -> Image:
        """Phone area at point resolution (H, W, 3) int16. Cached."""
        with self._lock:
            if self._points is None:
                import numpy as np
                from PIL import Image

                img = crop_phone(self.image(), screen_w, screen_h)
                img = img.resize((screen_w, screen_h), Image.Resampling.BILINEAR)
                self._points = np.asarray(img, dtype=np.int16)
            return self._points


class FrameSource:
    """Holds the newest frame; `wait_settled` waits for the screen to settle."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._latest: Frame | None = None
        self._seq = 0

    def latest(self) -> Frame | None:
        with self._cond:
            return self._latest

    def publish(
        self, data: bytes | None = None, points: Image | None = None, t: float | None = None
    ) -> Frame:
        """Store a new frame. t = when it was written (default: now)."""
        with self._cond:
            self._seq += 1
            f = Frame(self._seq, time.time() if t is None else t, data, points)
            self._latest = f
            self._cond.notify_all()
            return f

    def wait_settled(
        self,
        t_action: float,
        latency_floor: float,
        quiet: float,
        max_wait: float,
        expect_change: bool = False,
    ) -> Frame | None:
        """Newest frame once the screen has settled after an action at t_action.

        Returns when now >= t_action + latency_floor and no frame arrived for
        `quiet` seconds, and (if expect_change) at least one frame arrived after
        t_action. Always returns by t_action + max_wait (with the newest frame).
        """
        deadline = t_action + max_wait
        with self._cond:
            while True:
                now = time.time()
                f = self._latest
                if now >= deadline:
                    return f
                fresh = f is not None and f.t > t_action
                if (
                    f is not None
                    and now >= t_action + latency_floor
                    and now - f.t >= quiet
                    and (fresh or not expect_change)
                ):
                    return f
                # Sleep until the next moment the condition could become true;
                # a new frame wakes us earlier.
                wake = t_action + latency_floor
                if f is not None:
                    wake = max(wake, f.t + quiet)
                if wake <= now:
                    wake = now + quiet
                self._cond.wait(min(wake, deadline) - now)


class FrameWatcher(FrameSource):
    """FrameSource fed by polling the UxPlay frame file in a daemon thread."""

    def __init__(self, path: Path, poll: float = 0.005) -> None:
        super().__init__()
        self.path = path
        self.poll = poll
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="frames", daemon=True)

    def start(self) -> FrameWatcher:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        last: tuple[int, int] | None = None
        while not self._stop.is_set():
            try:
                st = self.path.stat()
                key = (st.st_mtime_ns, st.st_size)
                if key != last:
                    data = self.path.read_bytes()
                    if data.startswith(JPEG_SOI) and data.endswith(JPEG_EOI):
                        last = key
                        # mtime = when UxPlay wrote it: precise, and right for old files
                        self.publish(data, t=min(st.st_mtime, time.time()))
                    # incomplete: try again on the next poll
            except OSError:
                pass
            self._stop.wait(self.poll)
