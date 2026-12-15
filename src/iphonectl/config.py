"""Settings, typed and validated.

Machine settings live in one JSON file (`config.json`); per-phone settings
(`PHONE_KEYS`) live in one device profile per phone (see `devices.py`). The
daemon and the actions read one merged `Config`: machine values with the active
phone's profile on top.
"""

from __future__ import annotations

import dataclasses
import json
import math
import os
import sys
import tempfile
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from . import paths

# Keys the prototype wrote that this version no longer uses. Ignored silently.
LEGACY_KEYS = {"offset_x", "offset_y", "anchor_x", "anchor_y", "push_n", "vision", "settle"}

# Keys that belong to one phone: stored in its device profile, not in config.json.
# An old config.json that still holds them is migrated into the first profile.
PHONE_KEYS = ("screen_w", "screen_h", "scale_x", "scale_y", "gain_x", "gain_y", "pointer_d")


class ConfigError(ValueError):
    """A setting has an invalid value."""


@dataclass
class Config:
    # Hardware
    port: str = "auto"  # or a path; a missing path falls back to auto-detection
    baud: int = 115200
    # --- per phone (PHONE_KEYS), from the active device profile
    # Screen in points, portrait; 0 = no phone known yet
    screen_w: int = 0
    screen_h: int = 0
    # Mouse counts per point for short, paced moves (measured by `iphonectl setup`)
    scale_x: float = 1.4
    scale_y: float = 1.34
    # Overshoot of long moves (>= 60 pt), learned automatically
    gain_x: float = 1.0
    gain_y: float = 1.0
    # Pointer diameter in points, learned from clean rings
    pointer_d: float = 60.0
    # --- machine
    # Firmware pacing: counts per report, ms between reports, click length.
    # Changing step/delay changes iOS acceleration -> scale and gain change too.
    step: int = 10
    delay: int = 15
    clickms: int = 60
    # Closed loop
    tol: float = 8.0  # accepted final error in points
    max_iter: int = 6  # corrections before giving up
    wiggle: int = 120  # counts for the fallback wiggle (at least; grows with the pointer)
    single_frame: bool = True  # try the single-frame measurement before wiggling
    # Frame wait (seconds): latency floor, quiet time without new frames, cap
    latency_floor: float = 0.15
    quiet: float = 0.10
    max_wait: float = 1.2
    # Changed pixels (at point resolution) that make a frame count as a change
    # in the frame wait; 0 = auto from pointer_d, 1 = every differing frame
    settle_pixels: int = 0
    # Actions
    longpress_ms: int = 800
    doubletap_ms: int = 120

    # ------------------------------------------------------------ validation
    def validate(self) -> None:
        checks: list[tuple[bool, str]] = [
            (self.baud > 0, "baud must be > 0"),
            (self.screen_w == 0 or 100 <= self.screen_w <= 2000, "screen_w must be 100..2000"),
            (self.screen_h == 0 or 100 <= self.screen_h <= 3000, "screen_h must be 100..3000"),
            (0.1 <= self.scale_x <= 10, "scale_x must be 0.1..10"),
            (0.1 <= self.scale_y <= 10, "scale_y must be 0.1..10"),
            (0.5 <= self.gain_x <= 2, "gain_x must be 0.5..2"),
            (0.5 <= self.gain_y <= 2, "gain_y must be 0.5..2"),
            (1 <= self.step <= 127, "step must be 1..127"),
            (0 <= self.delay <= 200, "delay must be 0..200"),
            (10 <= self.clickms <= 1000, "clickms must be 10..1000"),
            (1 <= self.tol <= 50, "tol must be 1..50"),
            (1 <= self.max_iter <= 20, "max_iter must be 1..20"),
            (20 <= self.wiggle <= 400, "wiggle must be 20..400"),
            (10 <= self.pointer_d <= 200, "pointer_d must be 10..200"),
            (0 <= self.latency_floor <= 2, "latency_floor must be 0..2"),
            (0.02 <= self.quiet <= 1, "quiet must be 0.02..1"),
            (0.2 <= self.max_wait <= 5, "max_wait must be 0.2..5"),
            (self.max_wait > self.latency_floor, "max_wait must be > latency_floor"),
            (0 <= self.settle_pixels <= 50000, "settle_pixels must be 0..50000"),
            (100 <= self.longpress_ms <= 10000, "longpress_ms must be 100..10000"),
            (30 <= self.doubletap_ms <= 500, "doubletap_ms must be 30..500"),
        ]
        for ok, msg in checks:
            if not ok:
                raise ConfigError(msg)

    def settle_threshold(self) -> int:
        """Changed pixels that make a frame significant (auto: about half a pointer ring)."""
        return self.settle_pixels or round(2 * math.pi * self.pointer_d)

    # ------------------------------------------------------------ access
    @classmethod
    def field_names(cls) -> list[str]:
        return [f.name for f in fields(cls)]

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    def set(self, key: str, raw: str | int | float | bool) -> None:
        """Set one key from a string (CLI) or a typed value; validates."""
        if key not in self.field_names():
            raise ConfigError(f"unknown key {key!r}. Valid: {', '.join(self.field_names())}")
        current = getattr(self, key)
        value = coerce(raw, type(current), key)
        old = current
        setattr(self, key, value)
        try:
            self.validate()
        except ConfigError:
            setattr(self, key, old)
            raise


def coerce(raw: str | int | float | bool, typ: type, key: str) -> Any:
    if typ is bool:
        if isinstance(raw, bool):
            return raw
        text = str(raw).strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off"):
            return False
        raise ConfigError(f"{key}: expected true/false, got {raw!r}")
    try:
        if typ is int:
            if isinstance(raw, float) and not raw.is_integer():
                raise ConfigError(f"{key}: expected a whole number, got {raw!r}")
            return int(raw)
        if typ is float:
            return float(raw)
    except (TypeError, ValueError):
        raise ConfigError(f"{key}: expected {typ.__name__}, got {raw!r}") from None
    return str(raw)


def read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise ConfigError(f"{path} is not valid JSON: {e}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a JSON object")
    return data


def read(path: Path | None = None, *, warn: bool = True) -> tuple[Config, dict[str, Any]]:
    """The config file's values, and the per-phone keys it still holds (legacy).

    Missing file or keys -> defaults; bad values -> ConfigError.
    """
    path = path or paths.config_path()
    cfg = Config()
    if not path.exists():
        return cfg, {}
    data = read_json(path)
    valid = set(Config.field_names())
    legacy: dict[str, Any] = {}
    for key, value in data.items():
        if key in valid:
            setattr(cfg, key, coerce(value, type(getattr(cfg, key)), key))
            if key in PHONE_KEYS:
                legacy[key] = getattr(cfg, key)
        elif key not in LEGACY_KEYS and warn:
            print(f"warning: {path}: unknown key {key!r} ignored", file=sys.stderr)
    cfg.validate()
    return cfg, legacy


def load(path: Path | None = None, *, warn: bool = True) -> Config:
    """The config file's values (machine keys, plus per-phone keys it still holds)."""
    return read(path, warn=warn)[0]


def write_json(path: Path, data: dict[str, Any]) -> None:
    """Write atomically (temp file + rename), so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def save(cfg: Config, path: Path | None = None, keep: tuple[str, ...] = ()) -> None:
    """Write the machine keys (and the per-phone keys in `keep`, for a config that
    has not been migrated yet) atomically."""
    data = {k: v for k, v in cfg.to_dict().items() if k not in PHONE_KEYS or k in keep}
    write_json(path or paths.config_path(), data)
