"""Screenshots from the mirrored frame (client side, Pillow only)."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from . import paths
from .frames import crop_phone, decode, read_jpeg

if TYPE_CHECKING:
    from PIL.Image import Image


def screenshot(
    screen_w: int,
    screen_h: int,
    points: bool = False,
    grid: int = 0,
    frame: Path | None = None,
) -> Image:
    """The iPhone screen without black bars, for a phone of screen_w x screen_h points.

    points=True: scaled to screen_w x screen_h, so an image pixel is a tap coordinate.
    grid=N: a labelled coordinate grid every N points.
    """
    from PIL import Image as PILImage
    from PIL import ImageDraw

    img = crop_phone(decode(read_jpeg(frame or paths.frame_path())), screen_w, screen_h)
    if points:
        img = img.resize((screen_w, screen_h), PILImage.Resampling.LANCZOS)
    if grid > 0:
        draw = ImageDraw.Draw(img, "RGBA")
        f = img.width / screen_w
        for v in range(0, max(screen_w, screen_h) + 1, grid):
            if v <= screen_w:
                draw.line([(v * f, 0), (v * f, img.height)], fill=(0, 255, 255, 110))
                draw.text((v * f + 2, 2), str(v), fill=(0, 255, 255, 255))
            if v <= screen_h:
                draw.line([(0, v * f), (img.width, v * f)], fill=(0, 255, 255, 110))
                draw.text((2, v * f + 2), str(v), fill=(0, 255, 255, 255))
    return img
