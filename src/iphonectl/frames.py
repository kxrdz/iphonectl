"""Newest mirrored frame, kept in memory by a watcher thread.

UxPlay (scripts/uxplay-start.sh) overwrites one JPEG file with every frame the
iPhone sends. The iPhone only sends frames when the screen changes, so "no new
frame" means "nothing changed"; but small animations (the Clock icon's second
hand) stream frames constantly, so the frame wait can count only frames that
changed significantly. The watcher polls the file's mtime, stores the raw bytes
with their arrival time and decodes lazily (only a running wait decodes).
"""

from __future__ import annotations

import io
import threading
import time
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING

from .geometry import phone_rect

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage

    from .vision import Image

JPEG_SOI = b"\xff\xd8"
JPEG_EOI = b"\xff\xd9"
# A pixel counts as changed if a channel differs by more than this (ignores
# re-encoding noise on static content).
PIXEL_DELTA = 32
# Recent frames kept, so a wait can find the frame from before its action.
HISTORY = 8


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


def changed_pixels(a: Image, b: Image) -> int:
    """Pixels whose largest per-channel absolute difference exceeds PIXEL_DELTA."""
    import numpy as np

    diff = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
    return int(np.count_nonzero(diff > PIXEL_DELTA))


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
        self._source = points  # already at point resolution (simulator)
        self._points: dict[tuple[int, int], Image] = {}
        if points is not None:
            self._points[(points.shape[1], points.shape[0])] = points
        self._lock = threading.Lock()

    def image(self) -> PILImage:
        if self._data is None:
            from PIL import Image

            assert self._source is not None
            return Image.fromarray(self._source.astype("uint8"), "RGB")
        return decode(self._data)

    def points(self, screen_w: int, screen_h: int) -> Image:
        """Phone area at point resolution (H, W, 3) int16. Cached per size (the
        size changes when the daemon switches to another phone)."""
        with self._lock:
            pts = self._points.get((screen_w, screen_h))
            if pts is None:
                import numpy as np
                from PIL import Image

                img = crop_phone(self.image(), screen_w, screen_h)
                img = img.resize((screen_w, screen_h), Image.Resampling.BILINEAR)
                pts = self._points[(screen_w, screen_h)] = np.asarray(img, dtype=np.int16)
            return pts


class FrameSource:
    """Holds the newest frame; `wait_settled` waits for the screen to settle."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._latest: Frame | None = None
        self._recent: deque[Frame] = deque(maxlen=HISTORY)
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
            self._recent.append(f)
            self._cond.notify_all()
            return f

    def wait_settled(
        self,
        t_action: float,
        latency_floor: float,
        quiet: float,
        max_wait: float,
        expect_change: bool = False,
        change_px: int | None = None,
        size: tuple[int, int] | None = None,
    ) -> Frame | None:
        """Newest frame once the screen has settled after an action at t_action.

        Returns when now >= t_action + latency_floor, no significant frame arrived
        for `quiet` seconds and (if expect_change) at least one significant frame
        arrived after t_action. Always returns by t_action + max_wait (with the
        newest frame, significant or not).

        change_px=None: every new frame is significant (arrival only, no decoding).
        Otherwise a frame is significant if at least `change_px` pixels changed
        against the frame examined before it, compared at point resolution `size`
        (the phone's screen in points; required with change_px).
        """
        if change_px is not None and size is None:
            raise ValueError("wait_settled: change_px needs the screen size")
        deadline = t_action + max_wait
        # Baseline: the newest frame from before the action (frames that arrived
        # between the action and this call are then compared like later ones).
        with self._cond:
            recent = list(self._recent)
        before = [f for f in recent if f.t <= t_action]
        prev = before[-1] if before else (recent[0] if recent else None)
        # The baseline's time keeps "quiet after the last frame" on a static screen.
        # A baseline written after the action (history too short) cannot be
        # compared with the frame before it, so it counts as a change.
        t_change = prev.t if prev is not None else None
        changed = prev is not None and prev.t > t_action
        while True:
            with self._cond:
                f = self._latest
            now = time.time()
            if now >= deadline:
                return f
            if f is not None and f is not prev:
                # New frame(s): decode and compare outside the lock. Frames that
                # arrived meanwhile are skipped; their changes are in this diff.
                significant = (
                    change_px is None
                    or prev is None
                    or size is None
                    or changed_pixels(prev.points(*size), f.points(*size)) >= change_px
                )
                if significant:
                    t_change = f.t
                    changed = changed or f.t > t_action
                prev = f
                continue
            if (
                f is not None
                and t_change is not None
                and now >= t_action + latency_floor
                and now - t_change >= quiet
                and (changed or not expect_change)
            ):
                return f
            # Sleep until the next moment the result could change; a new frame
            # wakes us earlier.
            wake = t_action + latency_floor
            if t_change is not None:
                wake = max(wake, t_change + quiet)
            if wake <= now:
                wake = now + quiet
            with self._cond:
                if self._latest is f:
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
