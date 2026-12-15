"""`iphonectl doctor`: check every part of the setup and say how to fix it."""

from __future__ import annotations

import getpass
import grp
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from . import config as config_mod
from . import devices, paths
from .client import Client, DaemonError


@dataclass
class Check:
    name: str
    ok: bool | None  # None = warning
    detail: str
    fix: str = ""


def _group_fix(group: str) -> str:
    """Fix for a missing group: re-login if /etc/group already lists the user."""
    user = getpass.getuser()
    try:
        members = grp.getgrnam(group).gr_mem
    except KeyError:
        members = []
    if user in members:
        return (
            f"you are in group {group}, but this login session started before that: "
            "log out and in again (or reboot). Right now: stop the daemon and run "
            f"`newgrp {group}`, then `iphonectl daemon` in that shell"
        )
    return f"sudo usermod -aG {group} $USER, then log out and in again"


def _serial_fix(error: str, port: str) -> str:
    if "Permission denied" in error:
        try:
            group = grp.getgrgid(Path(port).stat().st_gid).gr_name
        except (OSError, KeyError):
            group = "uucp"
        port = paths.find_serial_port(port)
        return "the daemon has no access to the port: " + _group_fix(group)
    if "No such file" in error:
        return "plug in the ESP32 (USB data cable); check `ls /dev/ttyUSB*`"
    return "check the USB cable; stop other programs using the port (e.g. a serial monitor)"


def _proc_cmdlines(name: str) -> list[str]:
    out = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            if (d / "comm").read_text().strip() == name:
                out.append((d / "cmdline").read_bytes().replace(b"\0", b" ").decode())
        except OSError:
            continue
    return out


def phone_checks(res: devices.Resolved) -> list[Check]:
    """The active phone's profile: known, calibrated, the one that mirrors."""
    p = res.profile
    if p is None:
        if res.source == "legacy":
            return [
                Check(
                    "phone",
                    None,
                    "no profile yet; using the per-phone values in config.json",
                    "start mirroring: the daemon moves them into the phone's profile",
                )
            ]
        return [Check("phone", False, "no phone profile", res.problem or devices.NO_PROFILE)]
    checks = []
    if p.calibrated:
        checks.append(Check("phone", True, f"{p.label}, calibrated {p.calibrated}"))
    else:
        checks.append(
            Check(
                "phone",
                None,
                f"{p.label} has never been calibrated",
                "run `iphonectl setup` while the phone mirrors (moves only, no taps)",
            )
        )
    if res.mirroring_other and res.client is not None:
        checks.append(
            Check(
                "mirroring",
                None,
                f"{res.client.name} is mirroring, but the active profile is {p.name}",
                "mirror from the active phone, or `iphonectl device use` the mirroring one",
            )
        )
    return checks


def run_checks() -> list[Check]:
    checks: list[Check] = []

    # Config and the active phone
    try:
        cfg = config_mod.load(warn=False)
        checks.append(Check("config", True, str(paths.config_path())))
        checks.extend(phone_checks(devices.resolve(devices.Store(), warn=False)))
    except config_mod.ConfigError as e:
        checks.append(Check("config", False, str(e), "fix or delete the file"))
        cfg = config_mod.Config()

    # Daemon
    daemon_ok = esp32_ok = False
    try:
        with Client(timeout=10) as c:
            st = c.status()
        daemon_ok = True
        checks.append(Check("daemon", True, str(paths.socket_path())))
        esp32_ok = bool(st.get("esp32"))
        if esp32_ok:
            checks.append(
                Check("ESP32", True, f"firmware {st.get('firmware') or 'unknown (< 2.0)'}")
            )
            if not st.get("firmware"):
                checks.append(
                    Check("firmware", None, "old firmware", "flash 2.0: make firmware-upload")
                )
        else:
            checks.append(
                Check(
                    "ESP32",
                    False,
                    str(st.get("esp32_error")),
                    _serial_fix(str(st.get("esp32_error")), cfg.port),
                )
            )
        if st.get("connected"):
            checks.append(Check("Bluetooth", True, "iPhone connected"))
        elif st.get("esp32"):
            checks.append(
                Check(
                    "Bluetooth",
                    False,
                    "iPhone not connected",
                    "iPhone Settings -> Bluetooth -> connect 'ESP32-Maus' (blue LED = connected)",
                )
            )
    except DaemonError as e:
        checks.append(Check("daemon", False, str(e), "iphonectl daemon"))

    # Serial device and permissions
    port = Path(paths.find_serial_port(cfg.port))
    if not port.exists():
        checks.append(
            Check(
                "serial device",
                False,
                f"{port} missing",
                "plug in the ESP32 (USB data cable); check `ls /dev/ttyUSB*`",
            )
        )
    else:
        group = grp.getgrgid(port.stat().st_gid).gr_name
        if os.access(port, os.R_OK | os.W_OK):
            checks.append(Check("serial device", True, f"{port} (group {group})"))
        elif esp32_ok:
            checks.append(
                Check(
                    "serial device",
                    None,
                    f"the daemon can use {port}, but this shell is not in group {group}",
                    "log out and in again (only matters for flashing and for starting the daemon)",
                )
            )
        else:
            checks.append(
                Check(
                    "serial device",
                    False,
                    f"no read/write access to {port} (group {group})",
                    _group_fix(group),
                )
            )

    # Mirror
    procs = _proc_cmdlines("uxplay")
    if not procs:
        checks.append(
            Check(
                "mirror",
                False,
                "uxplay is not running",
                "scripts/uxplay-start.sh  or  systemctl --user start iphone-mirror",
            )
        )
    elif any("videorate" in p for p in procs):
        checks.append(
            Check(
                "mirror",
                None,
                "uxplay runs with the old pipeline (videorate holds frames back)",
                "restart it with this repo's scripts/uxplay-start.sh",
            )
        )
    else:
        checks.append(Check("mirror", True, "uxplay running"))

    frame = paths.frame_path()
    if not frame.exists():
        checks.append(
            Check(
                "frames",
                False,
                f"{frame} missing",
                "iPhone: Control Centre -> Screen Mirroring -> iPhone-Spiegel",
            )
        )
    else:
        age = time.time() - frame.stat().st_mtime
        if age > 120:
            checks.append(
                Check(
                    "frames",
                    None,
                    f"last frame {age:.0f} s old (fine if the screen is static)",
                    "if the screen changed meanwhile: is Screen Mirroring still on?",
                )
            )
        else:
            checks.append(Check("frames", True, f"last frame {age:.1f} s old"))

    # Viewer
    try:
        import tkinter

        checks.append(Check("viewer (Tk)", True, f"Tk {tkinter.TkVersion}"))
    except ImportError:
        checks.append(Check("viewer (Tk)", None, "Tk missing", "use the uv-managed Python"))

    unit = Path.home() / ".config/systemd/user/iphone-hid.service"
    if not daemon_ok and unit.exists() and shutil.which("systemctl"):
        checks.append(
            Check("systemd unit", None, f"{unit} installed", "systemctl --user start iphone-hid")
        )
    return checks


def main() -> int:
    marks = {True: "ok  ", False: "FAIL", None: "warn"}
    worst = 0
    for c in run_checks():
        print(f"[{marks[c.ok]}] {c.name:14} {c.detail}")
        if c.fix and c.ok is not True:
            print(f"       fix: {c.fix}")
        if c.ok is False:
            worst = 1
    return worst
