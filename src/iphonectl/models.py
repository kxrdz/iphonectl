"""iPhone models: identifier (as UxPlay reports it) -> name and portrait size in points.

The only place that knows screen sizes. A model missing here is asked for once
by `iphonectl setup --screen WxH`; `setup` also checks every entry against the
aspect of the mirrored frames, so a wrong entry is caught on first use.
Sizes are the standard (not zoomed) Display Zoom setting.
"""

from __future__ import annotations

from typing import NamedTuple


class Model(NamedTuple):
    name: str
    screen_w: int
    screen_h: int


MODELS: dict[str, Model] = {
    # 2017
    "iPhone10,3": Model("iPhone X", 375, 812),
    "iPhone10,6": Model("iPhone X", 375, 812),
    # 2018
    "iPhone11,2": Model("iPhone XS", 375, 812),
    "iPhone11,4": Model("iPhone XS Max", 414, 896),
    "iPhone11,6": Model("iPhone XS Max", 414, 896),
    "iPhone11,8": Model("iPhone XR", 414, 896),
    # 2019 / 2020
    "iPhone12,1": Model("iPhone 11", 414, 896),
    "iPhone12,3": Model("iPhone 11 Pro", 375, 812),
    "iPhone12,5": Model("iPhone 11 Pro Max", 414, 896),
    "iPhone12,8": Model("iPhone SE (2nd generation)", 375, 667),
    "iPhone13,1": Model("iPhone 12 mini", 375, 812),
    "iPhone13,2": Model("iPhone 12", 390, 844),
    "iPhone13,3": Model("iPhone 12 Pro", 390, 844),
    "iPhone13,4": Model("iPhone 12 Pro Max", 428, 926),
    # 2021 / 2022
    "iPhone14,4": Model("iPhone 13 mini", 375, 812),
    "iPhone14,5": Model("iPhone 13", 390, 844),
    "iPhone14,2": Model("iPhone 13 Pro", 390, 844),
    "iPhone14,3": Model("iPhone 13 Pro Max", 428, 926),
    "iPhone14,6": Model("iPhone SE (3rd generation)", 375, 667),
    "iPhone14,7": Model("iPhone 14", 390, 844),
    "iPhone14,8": Model("iPhone 14 Plus", 428, 926),
    "iPhone15,2": Model("iPhone 14 Pro", 393, 852),
    "iPhone15,3": Model("iPhone 14 Pro Max", 430, 932),
    # 2023
    "iPhone15,4": Model("iPhone 15", 393, 852),
    "iPhone15,5": Model("iPhone 15 Plus", 430, 932),
    "iPhone16,1": Model("iPhone 15 Pro", 393, 852),
    "iPhone16,2": Model("iPhone 15 Pro Max", 430, 932),
    # 2024 / 2025
    "iPhone17,1": Model("iPhone 16 Pro", 402, 874),
    "iPhone17,2": Model("iPhone 16 Pro Max", 440, 956),
    "iPhone17,3": Model("iPhone 16", 393, 852),
    "iPhone17,4": Model("iPhone 16 Plus", 430, 932),
    "iPhone17,5": Model("iPhone 16e", 390, 844),
    "iPhone18,1": Model("iPhone 17 Pro", 402, 874),
    "iPhone18,2": Model("iPhone 17 Pro Max", 440, 956),
    "iPhone18,3": Model("iPhone 17", 402, 874),
    "iPhone18,4": Model("iPhone Air", 420, 912),
}


def lookup(model_id: str) -> Model | None:
    return MODELS.get(model_id)
