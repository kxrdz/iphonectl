from __future__ import annotations

import numpy as np

from iphonectl import vision
from iphonectl.geometry import phone_rect
from sim import RED, draw_ring, ui_background


def frame_with_ring(x: float, y: float, bg: np.ndarray | None = None) -> np.ndarray:
    img = (ui_background() if bg is None else bg).copy()
    draw_ring(img, x, y)
    return img


def test_phone_rect_landscape_video() -> None:
    assert phone_rect(1920, 1080, 393, 852) == (711, 0, 1209, 1080)


def test_phone_rect_portrait_video_with_bars_top_bottom() -> None:
    x0, y0, x1, y1 = phone_rect(400, 1000, 393, 852)
    assert (x0, x1) == (0, 400)
    assert y1 - y0 == round(400 / (393 / 852))


def test_red_mask() -> None:
    img = np.zeros((2, 2, 3), dtype=np.int16)
    img[0, 0] = RED
    img[1, 1] = (200, 180, 180)  # pinkish grey, not pointer red
    assert vision.red_mask(img).tolist() == [[True, False], [False, False]]


def test_blobs_find_two_regions() -> None:
    m = np.zeros((20, 20), dtype=bool)
    m[2:5, 2:5] = True
    m[10:16, 10:12] = True
    bl = sorted(vision.blobs(m), key=lambda b: b.area)
    assert [b.area for b in bl] == [9, 12]
    assert (bl[0].x, bl[0].y) == (3.0, 3.0)
    assert (bl[1].w, bl[1].h) == (2, 6)


def test_find_ring_single_frame() -> None:
    before = frame_with_ring(100, 300)
    after = frame_with_ring(220, 500)
    r = vision.find_ring(after, before, expect=(210, 490))
    assert r is not None
    assert abs(r.x - 220) < 2
    assert abs(r.y - 500) < 2
    assert 50 < r.diameter < 70


def test_find_ring_ignores_static_red_badge_ring() -> None:
    """A ring-shaped red thing that did not change is not the pointer."""
    bg = ui_background(badge=None)
    draw_ring(bg, 250, 400)  # static decoy (e.g. red app icon)
    before = frame_with_ring(60, 700, bg)
    after = frame_with_ring(60, 760, bg)
    assert vision.find_ring(after, before, expect=(250, 400), search=60) is None


def test_find_ring_two_candidates_is_ambiguous() -> None:
    bg = ui_background(badge=None)
    before = bg.copy()
    after = bg.copy()
    draw_ring(after, 150, 400)
    draw_ring(after, 250, 400)
    assert vision.find_ring(after, before, expect=(200, 400), search=100) is None


def test_find_ring_ignores_small_badge() -> None:
    before = frame_with_ring(100, 120)
    after = frame_with_ring(240, 125)  # badge at (300, 120) is inside the window
    r = vision.find_ring(after, before, expect=(250, 120))
    assert r is not None
    assert abs(r.x - 240) < 2


def test_find_ring_at_screen_edge() -> None:
    before = frame_with_ring(200, 400)
    after = frame_with_ring(5, 400)  # half the ring is off screen
    r = vision.find_ring(after, before, expect=(10, 400))
    assert r is not None
    assert abs(r.y - 400) < 2


def test_pointer_pair_red_wiggle() -> None:
    b = frame_with_ring(200, 400)  # moved away (right)
    c = frame_with_ring(110, 400)  # and back (left)
    pair = vision.pointer_pair_red(b, c, direction=-1)
    assert pair is not None
    old, new = pair
    assert abs(old.x - 200) < 2
    assert abs(new.x - 110) < 2


def test_pointer_moved_long_move() -> None:
    a = frame_with_ring(100, 300)
    b = frame_with_ring(300, 600)
    q = vision.pointer_moved(a, b, expect=(290, 590))
    assert q is not None
    assert abs(q[0] - 300) < 2
    assert abs(q[1] - 600) < 2


def test_pointer_moved_rejects_overlap() -> None:
    a = frame_with_ring(100, 300)
    b = frame_with_ring(120, 300)
    assert vision.pointer_moved(a, b, expect=(120, 300)) is None


def test_find_ring_next_to_red_icon() -> None:
    """Static red content touching the ring must not merge with it."""
    bg = ui_background(badge=None)
    bg[370:430, 230:290] = RED  # red app icon right next to the target
    before = frame_with_ring(100, 700, bg)
    after = frame_with_ring(200, 400, bg)
    r = vision.find_ring(after, before, expect=(205, 405))
    assert r is not None
    assert abs(r.x - 200) < 3
    assert abs(r.y - 400) < 3


def test_find_ring_tiny_shift() -> None:
    before = frame_with_ring(200, 400)
    after = frame_with_ring(204, 400)
    r = vision.find_ring(after, before, expect=(204, 400))
    if r is not None:  # may be ambiguous (-> wiggle), but must not be wrong
        assert abs(r.x - 204) < 3
        assert abs(r.y - 400) < 3


def test_centre_at_left_edge() -> None:
    b = vision.Blob(10, 400, 500, 0, 370, 36, 431)  # ring centre at x=5, cut at x=0
    x, y = vision.centre(b, 60, 393, 852)
    assert abs(x - 5) <= 1
    assert abs(y - 400) <= 1


def icon(img: np.ndarray, x: int, y: int, color: tuple[int, int, int]) -> None:
    img[y - 6 : y + 6, x - 6 : x + 6] = color


def test_changed_red_icon_next_to_ring_does_not_shift_the_centre() -> None:
    """A red app icon that changes under the pointer (folder dims) merges into the box."""
    bg = ui_background(badge=None)
    a = bg.copy()
    icon(a, 200, 434, (190, 40, 40))
    draw_ring(a, 100, 400)
    b = bg.copy()
    icon(b, 200, 434, (255, 110, 100))  # touches the ring's bottom edge
    draw_ring(b, 200, 400)
    pair = vision.pointer_pair_red(a, b, +1)
    assert pair is not None
    new = pair[1]
    assert new.h > 65  # the box is contaminated
    (x, y), dot = vision.ring_centre(b, a, new, 60.0)
    assert abs(x - 200) < 1.5
    assert abs(y - 400) < 1.5
    assert not vision.clean_ring(new, dot, 393, 852)  # must not teach the size


def test_clean_ring_teaches_size() -> None:
    a, b = frame_with_ring(100, 400), frame_with_ring(200, 400)
    pair = vision.pointer_pair_red(a, b, +1)
    assert pair is not None
    _, dot = vision.ring_centre(b, a, pair[1], 60.0)
    assert vision.clean_ring(pair[1], dot, 393, 852)


def test_fit_ring_when_dot_is_merged_with_red_icon() -> None:
    bg = ui_background(badge=None)
    a, b = bg.copy(), bg.copy()
    icon(b, 200, 390, (255, 110, 100))  # touches the centre dot
    draw_ring(a, 100, 400)
    draw_ring(b, 200, 400)
    mask = vision.red_mask(b) & vision.changed_mask(a, b)
    assert vision.find_dot(mask) is None
    pair = vision.pointer_pair_red(a, b, +1)
    assert pair is not None
    (x, y), dot = vision.ring_centre(b, a, pair[1], 60.0)
    assert dot is None
    assert abs(x - 200) < 1.5
    assert abs(y - 400) < 1.5


def test_find_ring_uses_the_dot_despite_changed_icon() -> None:
    bg = ui_background(badge=None)
    before = bg.copy()
    icon(before, 254, 500, (190, 40, 40))
    draw_ring(before, 100, 300)
    after = bg.copy()
    icon(after, 254, 500, (255, 110, 100))  # touches the ring's right edge
    draw_ring(after, 220, 500)
    r = vision.find_ring(after, before, expect=(215, 495))
    assert r is not None
    assert abs(r.x - 220) < 1.5
    assert abs(r.y - 500) < 1.5


def test_square_but_too_large_box_does_not_teach_size() -> None:
    """Changed red content on both sides keeps the box square and centred on the
    dot, but larger than the ring: it must not teach the pointer size."""
    bg = ui_background(badge=None)
    a, b = bg.copy(), bg.copy()
    draw_ring(a, 100, 400)
    for x, y in ((200, 356), (200, 444), (156, 400), (244, 400)):
        icon(a, x, y, (190, 40, 40))
        icon(b, x, y, (255, 110, 100))  # all four change under the pointer
    draw_ring(b, 200, 400)
    pair = vision.pointer_pair_red(a, b, +1)
    assert pair is not None
    new = pair[1]
    assert new.w > 80  # too large
    assert abs(new.w - new.h) <= 2  # but square
    (x, y), dot = vision.ring_centre(b, a, new, 60.0)
    assert dot is not None
    assert abs(x - 200) < 1.5
    assert abs(y - 400) < 1.5
    assert abs(dot.ring_d - 60) <= 3  # measured from the ring alone
    assert not vision.clean_ring(new, dot, 393, 852)


def test_dot_measures_ring_diameter() -> None:
    a, b = frame_with_ring(100, 400), frame_with_ring(200, 400)
    pair = vision.pointer_pair_red(a, b, +1)
    assert pair is not None
    _, dot = vision.ring_centre(b, a, pair[1], 60.0)
    assert dot is not None
    assert abs(dot.ring_d - max(pair[1].w, pair[1].h)) <= 2
