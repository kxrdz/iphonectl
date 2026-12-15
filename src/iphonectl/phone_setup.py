"""`iphonectl setup`: set up the phone that is mirroring, then calibrate it (moves only).

identify -> profile -> checks (frames, aspect, ESP32) -> settings checklist -> calibrate -> bench
Each failed check stops with a fix. Runs against the daemon; the profile files
are written here, the calibration result by the daemon.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable

from . import devices, models
from .client import Client, DaemonError
from .config import ConfigError

MIRROR_FIX = (
    "start the mirror (scripts/uxplay-start.sh or `systemctl --user start iphone-mirror`) "
    "and on the iPhone open Control Centre -> Screen Mirroring -> iPhone-Spiegel"
)
ASPECT_TOL = 0.02

CHECKLIST = """\
On the iPhone, check these settings (setup cannot see them):
  - Accessibility -> Touch -> AssistiveTouch: on
  - Accessibility -> Pointer Control: Colour Red, Increase Contrast on,
    Automatically Hide Pointer off, Pointer Animations off
  - Accessibility -> Touch -> AssistiveTouch -> Dwell Control: off
  - Display & Brightness -> Display Zoom: Standard (not Larger Text)
  - General -> Keyboard -> Keyboards: English (US) as the keyboard layout
Show the home screen and leave the phone alone while it calibrates (about a minute;
the pointer only moves, nothing is tapped)."""


class SetupError(Exception):
    """A setup step failed; the message says how to fix it."""


def parse_screen(text: str) -> tuple[int, int]:
    try:
        w, h = (int(v) for v in text.lower().replace(" ", "").split("x"))
    except ValueError:
        raise SetupError(f"--screen expects WxH in points, e.g. 402x874, got {text!r}") from None
    if w > h:
        w, h = h, w  # portrait
    if not (200 <= w <= 2000 and 300 <= h <= 3000):
        raise SetupError(f"screen {w}x{h} points is not plausible for an iPhone")
    return w, h


def _screen_for(
    model: str,
    existing: devices.Profile | None,
    given: str | None,
    ask: Callable[[str], str] | None,
) -> tuple[int, int]:
    if given:
        return parse_screen(given)
    if existing is not None:
        return existing.screen_w, existing.screen_h  # kept unless changed
    m = models.lookup(model)
    if m is not None:
        return m.screen_w, m.screen_h
    hint = (
        f"the model {model!r} is not in the model table. Look up its screen size in points "
        "(portrait, e.g. 402x874) and run `iphonectl setup --screen WxH`"
    )
    if ask is None:
        raise SetupError(hint)
    return parse_screen(ask(f"Unknown model {model}. Screen size in points (WxH): "))


def identify(
    store: devices.Store,
    device: str | None,
    screen: str | None,
    ask: Callable[[str], str] | None,
) -> devices.Profile:
    """Create or update the profile of the mirroring phone (or of --device)."""
    # Switch to the mirroring phone like the daemon does; for its first profile this
    # also moves per-phone values left in config.json into it.
    devices.resolve(store, apply=True, warn=False)
    client = store.client()
    if device:
        p = store.find(device)
        if screen:
            p.screen_w, p.screen_h = parse_screen(screen)
        store.save(p)
        store.set_active(p.device_id)
        return p
    if client is None:
        raise SetupError(f"no phone is mirroring: {MIRROR_FIX}. Then run setup again")
    existing = store.load(client.device_id)
    w, h = _screen_for(client.model, existing, screen, ask)
    p = existing or devices.Profile(client.device_id)
    p.name, p.model = client.name, client.model
    p.screen_w, p.screen_h = w, h
    store.save(p)
    store.set_active(p.device_id)
    return p


def check_frames(c: Client, p: devices.Profile, out: Callable[[str], None]) -> None:
    st = c.status()
    if st.get("frame_age") is None:
        raise SetupError(f"no mirrored frames arrive: {MIRROR_FIX}")
    try:
        fc = c.call("frame_check")
    except DaemonError as e:
        if e.kind != "vision":
            raise
        raise SetupError(f"no mirrored frames arrive ({e}): {MIRROR_FIX}") from None
    box = fc.get("content")
    if not box:
        raise SetupError("the mirrored screen is black: unlock the iPhone and show the home screen")
    x0, y0, x1, y1 = box
    frame_aspect = (x1 - x0) / (y1 - y0)
    want = p.screen_w / p.screen_h
    if abs(frame_aspect / want - 1) > ASPECT_TOL:
        raise SetupError(
            f"the mirrored screen ({x1 - x0}x{y1 - y0} px, aspect {frame_aspect:.3f}) does not "
            f"match the profile's {p.screen_w}x{p.screen_h} points (aspect {want:.3f}). "
            "Set Display Zoom to Standard and show the home screen (a dark screen edge looks "
            "like a black bar); if the size is wrong, run `iphonectl setup --screen WxH` with "
            "the phone's size in points"
        )
    out(f"[ok  ] mirror      frames arrive, aspect {frame_aspect:.3f} matches {want:.3f}")


def check_esp32(c: Client, out: Callable[[str], None]) -> None:
    st = c.status()
    if not st.get("esp32"):
        raise SetupError(
            f"the ESP32 does not answer ({st.get('esp32_error')}): plug it in and run "
            "`iphonectl doctor`"
        )
    if not st.get("connected"):
        raise SetupError(
            "the ESP32 is not connected over Bluetooth: on this iPhone open Settings -> "
            "Bluetooth and connect 'ESP32-Maus' (blue LED = connected)"
        )
    out(f"[ok  ] ESP32       firmware {st.get('firmware') or 'unknown (< 2.0)'}, connected")


def run(args: argparse.Namespace, out: Callable[[str], None] = print) -> int:
    interactive = sys.stdin.isatty() and not args.yes
    ask = input if interactive else None
    store = devices.Store()
    with Client() as c:
        try:
            c.ping()
        except DaemonError as e:
            raise SetupError(str(e)) from None
        try:
            p = identify(store, args.device, args.screen, ask)
        except ConfigError as e:
            raise SetupError(str(e)) from None
        c.reload()
        out(f"[ok  ] phone       {p.label}")
        check_frames(c, p, out)
        check_esp32(c, out)
        out("")
        out(CHECKLIST)
        if interactive:
            input("\nPress Enter to calibrate (Ctrl+C to stop) ")
        out("")
        r = c.calibrate(force=args.force, progress=lambda m: out(f"  {m}"))
    v, b = r["values"], r["bench"]
    out("")
    out(
        f"scale {v['scale_x']:.3f} / {v['scale_y']:.3f} counts per point, "
        f"gain {v['gain_x']:.3f} / {v['gain_y']:.3f}, pointer {v['pointer_d']:.1f} pt"
    )
    verdict = "passed" if b["passed"] else "FAILED"
    out(
        f"benchmark {verdict}: median error {b['error_median']} pt (tolerance {b['tol']}), "
        f"{b['failed']} of {b['n']} failed"
    )
    if r["saved"]:
        out(f"saved to {store.profile_path(p.device_id)}")
        return 0
    out(
        "not saved: the old values stay. Run setup again on a calm home screen, "
        "or keep the new values anyway with `iphonectl setup --force`"
    )
    return 1
