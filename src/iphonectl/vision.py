"""Finding the iOS pointer (red ring, about 60 pt) in mirrored frames.

All images here are numpy arrays at point resolution: shape (H, W, 3), int16,
so differences do not overflow. Pointer colour setting on the iPhone: Red.

Two ways to measure:
- Pair detection (needs two frames with the pointer at two known-different
  spots, e.g. a wiggle): keep pixels that changed AND are red; static red UI
  drops out because it does not change.
- Single-frame ring detection: red clusters of pointer size near the expected
  position whose pixels changed against the frame before the move.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from scipy import ndimage

Image = npt.NDArray[np.int16]
Mask = npt.NDArray[np.bool_]
Point = tuple[float, float]

CHANGE_THR = 30  # per-channel difference that counts as "changed"


@dataclass(frozen=True)
class Blob:
    x: float  # centroid
    y: float
    area: int
    x0: int  # bounding box, inclusive start / exclusive end
    y0: int
    x1: int
    y1: int

    @property
    def w(self) -> int:
        return self.x1 - self.x0

    @property
    def h(self) -> int:
        return self.y1 - self.y0


def red_mask(img: Image) -> Mask:
    """Red pixels (pointer colour 'Red' in iOS Pointer Control)."""
    r, g, b = img[..., 0], img[..., 1], img[..., 2]
    return (r > 120) & (r - g > 60) & (r - b > 60)


def changed_mask(a: Image, b: Image, thr: int = CHANGE_THR) -> Mask:
    return np.abs(a - b).max(axis=2) > thr


def blobs(mask: Mask, min_area: int = 3) -> list[Blob]:
    """Connected regions (4-neighbourhood)."""
    labels, n = ndimage.label(mask)
    if n == 0:
        return []
    idx = np.arange(1, n + 1)
    areas = ndimage.sum_labels(mask, labels, idx)
    centres = ndimage.center_of_mass(mask, labels, idx)
    boxes = ndimage.find_objects(labels)
    out = []
    for area, (cy, cx), box in zip(areas, centres, boxes, strict=True):
        if area >= min_area and box is not None:
            ys, xs = box
            out.append(Blob(float(cx), float(cy), int(area), xs.start, ys.start, xs.stop, ys.stop))
    return out


def merge(bl: list[Blob]) -> Blob:
    """One blob from several pieces (area-weighted centroid, union bbox)."""
    area = sum(b.area for b in bl)
    return Blob(
        sum(b.x * b.area for b in bl) / area,
        sum(b.y * b.area for b in bl) / area,
        area,
        min(b.x0 for b in bl),
        min(b.y0 for b in bl),
        max(b.x1 for b in bl),
        max(b.y1 for b in bl),
    )


def merge_near_largest(bl: list[Blob], radius: float) -> Blob:
    """The largest blob plus every blob whose centroid is within radius of it.

    The ring often breaks into arcs; this joins them (and the centre dot).
    """
    big = max(bl, key=lambda b: b.area)
    near = [b for b in bl if abs(b.x - big.x) < radius and abs(b.y - big.y) < radius]
    return merge(near)


def pointer_pair_red(
    a: Image, b: Image, direction: int, pointer_d: float = 60.0, min_area: int = 40
) -> tuple[Blob, Blob] | None:
    """Old and new pointer in frames a and b after a horizontal move.

    direction=+1: the pointer moved right from a to b. Only pixels that changed
    AND are red count, so static red UI (badges) is ignored.
    """
    changed = changed_mask(a, b)
    old = blobs(changed & red_mask(a))
    new = blobs(changed & red_mask(b))
    if not old or not new:
        return None
    radius = 0.75 * pointer_d
    o, n = merge_near_largest(old, radius), merge_near_largest(new, radius)
    if o.area < min_area or n.area < min_area:
        return None
    if (n.x - o.x) * direction < 5 or abs(n.y - o.y) > 12:
        return None
    return o, n


def pointer_pair(a: Image, b: Image, direction: int, thr: int = 16) -> tuple[Point, Point] | None:
    """Colour-agnostic fallback: two similar blobs side by side in the difference."""
    mask = np.abs(a - b).max(axis=2) > thr
    if mask.sum() > mask.size * 0.25:  # the whole screen changed
        return None
    bl = blobs(mask, 12)
    if len(bl) > 200:  # noise; pairwise search would be slow and meaningless
        return None
    best: tuple[Point, Point] | None = None
    best_score = 1e9
    for i, p in enumerate(bl):
        for j, q in enumerate(bl):
            if i == j:
                continue
            dx = (q.x - p.x) * direction
            if not (5 <= dx <= 330) or abs(q.y - p.y) > 10:
                continue
            ratio = max(p.area, q.area) / min(p.area, q.area)
            if ratio > 3:
                continue
            score = abs(q.y - p.y) + 5 * (ratio - 1)
            if score < best_score:
                best, best_score = ((p.x, p.y), (q.x, q.y)), score
    return best


def pointer_moved(
    a: Image,
    b: Image,
    expect: Point,
    pointer_d: float = 60.0,
    max_err: float = 90,
    min_area: int = 40,
) -> Point | None:
    """New position after a long move from frame a to frame b, or None if unsure.

    The rings must not overlap (distance >= 0.85 * pointer size), and the
    result must be within max_err of the expected position.
    """
    changed = changed_mask(a, b)
    old = blobs(changed & red_mask(a))
    new = blobs(changed & red_mask(b))
    if not old or not new:
        return None
    radius = 0.75 * pointer_d
    o, n = merge_near_largest(old, radius), merge_near_largest(new, radius)
    if o.area < min_area or n.area < min_area:
        return None
    if math.hypot(n.x - o.x, n.y - o.y) < 0.85 * pointer_d:
        return None
    (x, y), _dot = ring_centre(b, a, n, pointer_d)
    if math.hypot(x - expect[0], y - expect[1]) > max_err:
        return None
    return x, y


def _cluster(bl: list[Blob], gap: float) -> list[list[Blob]]:
    """Group blobs whose bounding boxes are closer than gap (union-find)."""
    parent = list(range(len(bl)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, p in enumerate(bl):
        for j in range(i + 1, len(bl)):
            q = bl[j]
            dx = max(q.x0 - p.x1, p.x0 - q.x1, 0)
            dy = max(q.y0 - p.y1, p.y0 - q.y1, 0)
            if dx <= gap and dy <= gap:
                parent[find(i)] = find(j)
    groups: dict[int, list[Blob]] = {}
    for i, b in enumerate(bl):
        groups.setdefault(find(i), []).append(b)
    return list(groups.values())


@dataclass(frozen=True)
class Dot:
    """The pointer's centre dot and the ring measured around it."""

    x: float
    y: float
    ring_d: float  # outer diameter of the ring around the dot


@dataclass(frozen=True)
class RingResult:
    x: float
    y: float
    diameter: float  # bbox size, for learning the pointer size


def centre(b: Blob, pointer_d: float, img_w: int, img_h: int) -> Point:
    """Ring centre from its bounding box, also when the screen edge cuts the ring.

    The bbox centre is robust against missing arcs; at an edge, the far side of
    the bbox is still exact, so the centre is half a pointer from there.
    """
    half = pointer_d / 2
    if b.x0 <= 0 < b.x1 < img_w and b.w < 0.9 * pointer_d:
        x = b.x1 - 1 - half
    elif b.x1 >= img_w > b.x0 > 0 and b.w < 0.9 * pointer_d:
        x = b.x0 + half
    else:
        x = (b.x0 + b.x1 - 1) / 2
    if b.y0 <= 0 < b.y1 < img_h and b.h < 0.9 * pointer_d:
        y = b.y1 - 1 - half
    elif b.y1 >= img_h > b.y0 > 0 and b.h < 0.9 * pointer_d:
        y = b.y0 + half
    else:
        y = (b.y0 + b.y1 - 1) / 2
    return x, y


def find_dot(mask: Mask, ox: int = 0, oy: int = 0) -> Dot | None:
    """The pointer's red centre dot in `mask` (top-left corner at ox, oy), or None.

    The dot is small, filled and round, and the ring lies around it at one fixed
    radius. That gives the position even when other changed red pixels (e.g. a red
    app icon in a folder that dims under the pointer) merged into the ring's box,
    and it measures the ring's diameter from the ring alone.
    """
    ys, xs = np.nonzero(mask)
    best: Dot | None = None
    best_score = 0
    for b in blobs(mask, 2):
        if not (6 <= b.w <= 16 and 6 <= b.h <= 16 and abs(b.w - b.h) <= 3):
            continue
        if b.area < 0.6 * b.w * b.h:
            continue
        d = np.hypot(xs - b.x, ys - b.y)
        d = d[d > max(b.w, b.h)]  # pixels outside the dot
        if d.size == 0:
            continue
        hist = np.bincount((d / 3).astype(int))  # 3 pt rings
        band = hist[:-1] + hist[1:] if hist.size > 1 else hist  # 6 pt wide
        i = int(band.argmax())
        radius, score = (i + 1) * 3, int(band[i])
        # a ring: at least a 2 px thick half circle at one radius around the dot
        if radius >= 15 and score >= 2 * math.pi * radius and score > best_score:
            on_ring = d[(d >= 3 * i - 3) & (d < 3 * i + 9)]  # the band, 3 pt margin
            outer = float(np.percentile(on_ring, 97)) + 0.5  # pixel centre -> edge
            best, best_score = Dot(b.x + ox, b.y + oy, 2 * outer), score
    return best


def _ring_score(xs: np.ndarray, ys: np.ndarray, cx: np.ndarray, cy: np.ndarray) -> np.ndarray:
    """For each candidate centre: (pixels in the best 6 pt wide ring, its radius)."""
    d = np.hypot(xs[None, :] - cx[:, None], ys[None, :] - cy[:, None])
    bins = np.clip((d / 2).astype(int), 0, 33)  # 2 pt rings up to 66 pt
    rows = np.repeat(np.arange(len(cx)), len(xs))
    hist = np.bincount(rows * 34 + bins.ravel(), minlength=len(cx) * 34).reshape(-1, 34)
    hist[:, :7] = 0  # radius < 14 pt: the dot, not the ring
    hist[:, 33] = 0  # beyond the largest ring
    band = hist[:, :-2] + hist[:, 1:-1] + hist[:, 2:]
    best = band.argmax(axis=1)
    return np.stack([band[np.arange(len(cx)), best], (best + 1.5) * 2], axis=1)


def fit_ring(mask: Mask, ox: int = 0, oy: int = 0) -> Point | None:
    """Centre of the circle that most red pixels in `mask` lie on, or None.

    Fallback when the centre dot is not usable (merged with other red pixels);
    a few foreign pixels do not move the circle, unlike the bounding box.
    """
    ys, xs = np.nonzero(mask)
    if xs.size < 50:
        return None
    xs, ys = xs.astype(float), ys.astype(float)
    h, w = mask.shape

    def best_of(cx: np.ndarray, cy: np.ndarray) -> tuple[float, float, float, float]:
        sc = _ring_score(xs, ys, cx, cy)
        i = int(sc[:, 0].argmax())
        return float(sc[i, 0]), float(sc[i, 1]), float(cx[i]), float(cy[i])

    gx, gy = np.meshgrid(np.arange(0, w, 2.0), np.arange(0, h, 2.0))
    _, _, x, y = best_of(gx.ravel(), gy.ravel())  # coarse: 2 pt grid
    off = np.arange(-2, 2.5, 0.5)
    fx, fy = np.meshgrid(x + off, y + off)
    score, radius, x, y = best_of(fx.ravel(), fy.ravel())  # fine: 0.5 pt
    if score < 2 * math.pi * radius:  # not even a 2 px thick half circle
        return None
    return x + ox, y + oy


def ring_centre(
    after: Image, before: Image | None, ring: Blob, pointer_d: float
) -> tuple[Point, Dot | None]:
    """Pointer position for a ring found in `after`: its centre dot if visible,
    otherwise the (edge-aware) bounding-box centre. Also returns the dot."""
    h, w = after.shape[:2]
    win = after[ring.y0 : ring.y1, ring.x0 : ring.x1]
    mask = red_mask(win)
    if before is not None:
        mask &= changed_mask(win, before[ring.y0 : ring.y1, ring.x0 : ring.x1])
    dot = find_dot(mask, ring.x0, ring.y0)
    if dot is not None:
        return (dot.x, dot.y), dot
    fit = fit_ring(mask, ring.x0, ring.y0)
    if fit is not None:
        return fit, None
    return centre(ring, pointer_d, w, h), None


def clean_ring(ring: Blob, dot: Dot | None, img_w: int, img_h: int) -> bool:
    """True if the ring's box is only the pointer: inside the screen, square,
    centred on the dot and as large as the ring measured around the dot. Only
    such rings may teach the pointer size (red content that changed next to the
    ring can make a box larger, even a square one)."""
    if dot is None:
        return False
    if ring.x0 <= 0 or ring.y0 <= 0 or ring.x1 >= img_w or ring.y1 >= img_h:
        return False
    side = max(ring.w, ring.h)
    bx, by = (ring.x0 + ring.x1 - 1) / 2, (ring.y0 + ring.y1 - 1) / 2
    return (
        abs(ring.w - ring.h) <= 0.1 * side
        and math.hypot(dot.x - bx, dot.y - by) <= 3
        and abs(side - dot.ring_d) <= 4
    )


def find_ring(
    frame: Image,
    before: Image | None,
    expect: Point,
    pointer_d: float = 60.0,
    search: float = 120.0,
) -> RingResult | None:
    """Pointer position from a single frame, or None if not exactly one candidate.

    Uses red pixels near `expect` that changed since `before` (so static red UI
    is ignored and cannot merge with the ring), groups them, and accepts exactly
    one group whose bounding box is pointer-sized and roughly square.
    """
    h, w = frame.shape[:2]
    ex, ey = expect
    r = search + pointer_d
    x0, x1 = max(0, int(ex - r)), min(w, int(ex + r) + 1)
    y0, y1 = max(0, int(ey - r)), min(h, int(ey + r) + 1)
    if x0 >= x1 or y0 >= y1:
        return None
    win = frame[y0:y1, x0:x1]
    mask = red_mask(win)
    if before is not None:
        mask &= changed_mask(win, before[y0:y1, x0:x1])
    if not mask.any():
        return None
    lo, hi = 0.6 * pointer_d, 1.4 * pointer_d
    min_area = max(10, int(0.5 * pointer_d))
    candidates: list[RingResult] = []
    for group in _cluster(blobs(mask, 2), gap=0.2 * pointer_d):
        c = merge(group)
        if c.area < min_area:
            continue
        # bbox in screen coordinates
        g = Blob(c.x + x0, c.y + y0, c.area, c.x0 + x0, c.y0 + y0, c.x1 + x0, c.y1 + y0)
        at_edge = g.x0 <= 0 or g.y0 <= 0 or g.x1 >= w or g.y1 >= h
        min_side = 0.4 * pointer_d if at_edge else lo  # ring cut by the screen edge
        if not (min_side <= g.w <= hi and min_side <= g.h <= hi):
            continue
        if not at_edge and abs(g.w - g.h) > 0.35 * pointer_d:
            continue
        cx, cy = centre(g, pointer_d, w, h)
        dot = find_dot(mask[c.y0 : c.y1, c.x0 : c.x1], g.x0, g.y0)
        if dot is not None:
            cx, cy = dot.x, dot.y
        if math.hypot(cx - ex, cy - ey) > search:
            continue
        candidates.append(RingResult(cx, cy, max(g.w, g.h)))
    if len(candidates) != 1:
        return None
    return candidates[0]
