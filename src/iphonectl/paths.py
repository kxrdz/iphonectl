"""File locations. Every path can be overridden with an environment variable."""

from __future__ import annotations

import os
from pathlib import Path


def runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp")  # noqa: S108 - fallback only


def socket_path() -> Path:
    return Path(os.environ.get("IPHONECTL_SOCKET") or runtime_dir() / "iphonectl.sock")


def frame_path() -> Path:
    return Path(os.environ.get("IPHONECTL_FRAME") or runtime_dir() / "iphone-frame.jpg")


def config_path() -> Path:
    env = os.environ.get("IPHONECTL_CONFIG") or os.environ.get("IPHONE_HID_CONFIG")
    if env:
        return Path(env)
    # Same file as the prototype, so learned values carry over.
    return Path.home() / ".config" / "iphone-control" / "config.json"
