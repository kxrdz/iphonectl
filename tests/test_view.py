from __future__ import annotations

import pytest

pytest.importorskip("tkinter")

from iphonectl.view import ViewLayout


def test_layout_follows_the_active_phone_size() -> None:
    lay = ViewLayout(900)
    assert lay.W == 0  # unknown until the daemon or a profile says
    assert lay.update(393, 852)
    assert (lay.cw, lay.ch) == (415, 900)
    assert lay.to_points(207.5, 450) == (196.4, 426.0)
    assert not lay.update(393, 852)  # same phone: nothing to do
    assert lay.update(440, 956)  # another phone became active
    assert (lay.cw, lay.ch) == (414, 900)
    assert lay.to_points(0, 900) == (0.0, 956.0)
    assert not lay.update(0, 0)  # unknown size keeps the last layout
    assert lay.W == 440
