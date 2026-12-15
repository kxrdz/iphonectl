"""Pure geometry helpers without third-party imports (used by thin clients too)."""

from __future__ import annotations

from typing import Any

Rect = tuple[int, int, int, int]  # x0, y0, x1, y1 (x1/y1 exclusive)


def phone_rect(img_w: int, img_h: int, screen_w: int, screen_h: int) -> Rect:
    """Area of the portrait iPhone screen inside a video frame, centred.

    Uses only the aspect ratio, so dark app content does not matter.
    """
    aspect = screen_w / screen_h
    if img_w / img_h > aspect:  # bars left and right
        w = round(img_h * aspect)
        x0 = (img_w - w) // 2
        return x0, 0, x0 + w, img_h
    h = round(img_w / aspect)  # bars top and bottom
    y0 = (img_h - h) // 2
    return 0, y0, img_w, y0 + h


def content_box(img: Any, threshold: int = 8) -> Rect | None:
    """Box of the non-black content of a PIL image (the phone without black bars;
    the bars are pure black, so even dark content counts as content)."""
    return img.convert("L").point(lambda v: 255 if v > threshold else 0).getbbox()  # type: ignore[no-any-return]


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v
