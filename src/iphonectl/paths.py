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


# USB-serial chips found on ESP32 boards (CP210x, CH340/CH9102, FTDI)
SERIAL_HINTS = ("CP210", "CP2102", "CH340", "CH9102", "1a86", "FTDI", "Silicon_Labs")


def find_serial_port(configured: str = "auto") -> str:
    """The ESP32's serial device.

    "auto" or a configured path that does not exist (ttyUSB0 can become ttyUSB1
    after a USB reconnect) -> the stable /dev/serial/by-id/ link of a known
    USB-serial chip, else the first /dev/ttyUSB*, else the configured value.
    """
    if configured != "auto" and Path(configured).exists():
        return configured
    by_id = sorted(Path("/dev/serial/by-id").glob("*"))
    for link in by_id:
        if any(h.lower() in link.name.lower() for h in SERIAL_HINTS):
            return str(link)
    if by_id:
        return str(by_id[0])
    usb = sorted(Path("/dev").glob("ttyUSB*"))
    if usb:
        return str(usb[0])
    return "/dev/ttyUSB0" if configured == "auto" else configured


def config_path() -> Path:
    env = os.environ.get("IPHONECTL_CONFIG") or os.environ.get("IPHONE_HID_CONFIG")
    if env:
        return Path(env)
    # Same file as the prototype, so learned values carry over.
    return Path.home() / ".config" / "iphone-control" / "config.json"


def devices_dir() -> Path:
    """One profile per phone; next to the config file unless overridden."""
    env = os.environ.get("IPHONECTL_DEVICES")
    return Path(env) if env else config_path().parent / "devices"


def client_path() -> Path:
    """Written by scripts/uxplay-start.sh when a phone starts mirroring."""
    return Path(os.environ.get("IPHONECTL_CLIENT") or runtime_dir() / "iphone-client.txt")
