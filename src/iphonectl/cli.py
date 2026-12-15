"""`iphonectl` command line. Heavy imports happen only in the commands that need them."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from typing import Any

from . import __version__
from .client import Client, DaemonError

EPILOG = """\
coordinates are points of the active phone's screen, portrait, origin top left
(`iphonectl status` shows the size). `iphonectl screenshot shot.png --points --grid 50`
gives an image whose pixels are tap coordinates.

first steps:
  iphonectl doctor                     check the whole setup
  iphonectl setup                      set up the phone that is mirroring (moves only)

examples:
  iphonectl tap 196 426                tap at x=196, y=426
  iphonectl longpress 60 120           open an icon's context menu
  iphonectl swipe 196 600 0 -300       scroll content up
  iphonectl type "hello" && iphonectl key ENTER
  iphonectl key GUI+H                  go to the home screen
  iphonectl bench 10                   measure pointing speed (no clicks)
"""


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="iphonectl",
        description="Control a real iPhone: AirPlay mirror in, ESP32 Bluetooth HID out.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"iphonectl {__version__}")
    p.add_argument("--json", action="store_true", help="print results as JSON")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    def add(name: str, help_: str, *args: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help_)
        for a in args:
            sp.add_argument(a, type=float)
        return sp

    add("daemon", "run the daemon (owns the serial port, frames and pointer tracker)")
    add("status", "daemon, ESP32, Bluetooth, firmware and frame status")
    add("doctor", "check the whole setup and print fixes")
    sp = sub.add_parser(
        "setup", help="set up and calibrate the phone that is mirroring (moves only, no taps)"
    )
    sp.add_argument("--screen", metavar="WxH", help="screen size in points (unknown models)")
    sp.add_argument(
        "--device", metavar="ID|NAME", help="a known profile instead of the mirroring phone"
    )
    sp.add_argument(
        "--force", action="store_true", help="keep the new values even if the bench fails"
    )
    sp.add_argument("--yes", action="store_true", help="do not wait for Enter before calibrating")
    sp = sub.add_parser("device", help="phone profiles: list, show, use, forget")
    dsub = sp.add_subparsers(dest="action", required=True, metavar="action")
    dsub.add_parser("list", help="all profiles (* = active, M = mirroring)")
    for name, help_ in (
        ("show", "one profile (default: the active one)"),
        ("use", "make a profile active (by name or deviceID)"),
        ("forget", "delete a profile"),
    ):
        dp = dsub.add_parser(name, help=help_)
        dp.add_argument("which", nargs="?" if name == "show" else None, metavar="ID|NAME")
    add("ping", "ping the ESP32 through the daemon")
    add("tap", "tap at X Y", "x", "y")
    add("doubletap", "double tap at X Y", "x", "y")
    sp = add("longpress", "long press at X Y", "x", "y")
    sp.add_argument("ms", type=int, nargs="?", help="hold time in ms (default from config)")
    add("rclick", "secondary click (AssistiveTouch menu) at X Y", "x", "y")
    add("point", "move the pointer to X Y without clicking", "x", "y")
    add("where", "measure the pointer position (wiggles the pointer)")
    add("swipe", "press at X Y, move by DX DY, release", "x", "y", "dx", "dy")
    sp = sub.add_parser("scroll", help="mouse wheel: N > 0 up, N < 0 down")
    sp.add_argument("n", type=int)
    sp = sub.add_parser("type", help="type text (US layout, ASCII only)")
    sp.add_argument("text", nargs="+")
    sp = sub.add_parser("key", help="key or combination, e.g. ENTER, ESC, GUI+H, GUI+SPACE")
    sp.add_argument("name")
    add("click", "click where the pointer is")
    add("release", "emergency: release all buttons and keys")
    sp = sub.add_parser("move", help="raw relative move in mouse counts")
    sp.add_argument("dx", type=int)
    sp.add_argument("dy", type=int)
    sp = sub.add_parser("raw", help="send a raw firmware command, e.g. GET")
    sp.add_argument("line", nargs="+")
    sp = sub.add_parser("screenshot", help="save the iPhone screen as PNG")
    sp.add_argument("file", nargs="?", default="iphone.png")
    sp.add_argument(
        "--points", action="store_true", help="scale to the phone's size in points (pixel = point)"
    )
    sp.add_argument("--grid", type=int, default=0, metavar="N", help="grid every N points")
    sp = sub.add_parser("bench", help="point at N random targets, report speed and error")
    sp.add_argument("n", type=int, nargs="?", default=10)
    sp.add_argument("--seed", type=int)
    sp = sub.add_parser("config", help="show or change settings")
    sp.add_argument("key", nargs="?")
    sp.add_argument("value", nargs="?")
    sp = sub.add_parser("view", help="viewer window: click = tap, drag = swipe, …")
    sp.add_argument("--height", type=int, default=900)
    add("mcp", "run the MCP server on stdio (for Claude and other agents)")
    return p


def _print(args: argparse.Namespace, result: Any, text: str | None = None) -> None:
    if args.json:
        print(json.dumps(result))
    elif text is not None:
        print(text)


def _fmt_go(r: dict[str, Any]) -> str:
    return (
        f"OK at ({r['x']:.0f}, {r['y']:.0f}), error {r['error']:.0f} pt, "
        f"{r['seconds']:.2f} s, {r['wiggles']} wiggle(s)"
    )


def _cmd_config(args: argparse.Namespace) -> int:
    from . import config as config_mod
    from . import devices

    store = devices.Store()
    res = devices.resolve(store)
    cfg = res.cfg
    if args.key is None:
        print(json.dumps(cfg.to_dict(), indent=2))
        print(f"# machine: {store.config_path}", file=sys.stderr)
        if res.profile is not None:
            print(f"# per phone: {store.profile_path(res.profile.device_id)}", file=sys.stderr)
        elif res.problem:
            print(f"# per phone: {res.problem}", file=sys.stderr)
        return 0
    if args.value is None:
        if args.key not in config_mod.Config.field_names():
            raise config_mod.ConfigError(f"unknown key {args.key!r}")
        print(getattr(cfg, args.key))
        return 0
    value, path = devices.set_value(store, args.key, args.value)
    print(f"{args.key} = {value}  ({path})")
    try:
        with Client(timeout=10) as c:
            c.reload()
    except DaemonError:
        pass  # not running: it reads the file when it starts
    if args.key in ("step", "delay"):
        print("note: step/delay change the pointer speed; re-check scale_x/scale_y with bench")
    return 0


def _reload_daemon() -> None:
    try:
        with Client(timeout=10) as c:
            c.reload()
    except DaemonError:
        pass  # not running: it reads the files when it starts


def _cmd_device(args: argparse.Namespace) -> int:
    from . import devices
    from .config import ConfigError

    store = devices.Store()
    res = devices.resolve(store, warn=False)
    active = res.profile.device_id if res.profile else None
    mirroring = res.client.device_id if res.client else None
    if args.action == "list":
        profiles = store.profiles()
        if args.json:
            print(json.dumps([p.to_dict() for p in profiles]))
            return 0
        if not profiles:
            print(f"no profiles yet. {devices.NO_PROFILE}")
            return 0
        for p in profiles:
            mark = ("*" if p.device_id == active else " ") + (
                "M" if p.device_id == mirroring else " "
            )
            cal = f"calibrated {p.calibrated}" if p.calibrated else "not calibrated"
            print(f"{mark} {p.device_id}  {p.label}  {cal}")
        print("(* = active, M = mirroring)")
        if res.mirroring_other:
            print(f"warning: {_other_warning(res)}")
        return 0
    if args.action == "show":
        shown = store.find(args.which) if args.which else res.profile
        if shown is None:
            raise ConfigError(res.problem or devices.NO_PROFILE)
        print(json.dumps(shown.to_dict(), indent=2))
        print(f"# {store.profile_path(shown.device_id)}", file=sys.stderr)
        return 0
    p = store.find(args.which)
    if args.action == "use":
        store.set_active(p.device_id)
        _reload_daemon()
        print(f"active: {p.label}")
        if mirroring and mirroring != p.device_id:
            print(f"warning: {_other_warning(devices.resolve(store, warn=False))}")
        return 0
    store.forget(p.device_id)
    _reload_daemon()
    print(f"forgot {p.label}")
    return 0


def _other_warning(res: Any) -> str:
    return (
        f"the active profile ({res.profile.label}) is not the phone that is mirroring "
        f"({res.client.name}): pointing uses the wrong screen. Mirror from the active phone, "
        "or run `iphonectl device use` with the mirroring one"
    )


def _cmd_screenshot(args: argparse.Namespace) -> int:
    from . import devices
    from .config import ConfigError
    from .screen import screenshot

    res = devices.resolve(devices.Store(), warn=False)
    if res.problem:
        raise ConfigError(res.problem)
    cfg = res.cfg
    img = screenshot(cfg.screen_w, cfg.screen_h, points=args.points, grid=args.grid)
    img.save(args.file)
    _print(
        args,
        {"file": args.file, "width": img.width, "height": img.height},
        f"{args.file} saved ({img.width}x{img.height}, "
        f"{img.width / cfg.screen_w:.2f} px per point)",
    )
    return 0


def _cmd_bench(args: argparse.Namespace, c: Client) -> int:
    print(f"pointing at {args.n} random targets (no clicks) …", file=sys.stderr)
    r = c.bench(args.n, args.seed)
    if args.json:
        print(json.dumps(r))
        return 0
    print(" #  target       reached      err   time  wiggles  single-frame")
    for i, x in enumerate(r["runs"], 1):
        print(
            f"{i:2}  ({x['tx']:3.0f},{x['ty']:3.0f})  ({x['x']:3.0f},{x['y']:3.0f})  "
            f"{x['error']:4.1f}  {x['seconds']:5.2f}  {x['wiggles']:7}  {x['single_frame']:12}"
        )
    s = r["summary"]
    print(
        f"median {s['seconds_median']:.2f} s (max {s['seconds_max']:.2f}), "
        f"error median {s['error_median']:.1f} pt (max {s['error_max']:.1f}), "
        f"{s['wiggles_total']} wiggles in total"
    )
    return 0


def _cmd_status(args: argparse.Namespace, c: Client) -> int:
    st = c.status()
    if args.json:
        print(json.dumps(st))
        return 0 if st.get("connected") else 1
    yes = {True: "yes", False: "NO"}
    print("daemon      running")
    print(f"ESP32       {yes[bool(st.get('esp32'))]}  {st.get('esp32_error') or ''}".rstrip())
    print(f"firmware    {st.get('firmware') or 'unknown (< 2.0)'}")
    print(f"connected   {yes[bool(st.get('connected'))]}")
    age = st.get("frame_age")
    print(f"frame age   {'no frames' if age is None else f'{age} s'}")
    print(f"pointer     {st.get('pointer') or 'unknown'}")
    dev = st.get("device")
    if dev:
        w, h = dev["screen"]
        kind = dev.get("model_name") or dev.get("model") or "unknown model"
        cal = f"calibrated {dev['calibrated']}" if dev.get("calibrated") else "NOT calibrated"
        print(f"phone       {dev['name']} ({kind}, {w}x{h} points), {cal}")
    else:
        print(f"phone       none: {st.get('device_problem') or 'unknown'}")
    mir = st.get("mirroring")
    print(f"mirroring   {f'{mir["name"]} ({mir["model"]})' if mir else 'no phone recorded'}")
    if st.get("mirroring_other"):
        print("warning     the active phone is not the one mirroring (see `iphonectl device list`)")
    elif dev and not dev.get("calibrated"):
        print("hint        run `iphonectl setup` to calibrate this phone (moves only)")
    return 0 if st.get("connected") else 1


def run(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    cmd = args.cmd
    if cmd == "daemon":
        from .daemon import run as run_daemon

        return run_daemon()
    if cmd == "doctor":
        from .doctor import main as doctor_main

        return doctor_main()
    if cmd == "config":
        return _cmd_config(args)
    if cmd == "setup":
        from .phone_setup import run as run_setup

        return run_setup(args)
    if cmd == "device":
        return _cmd_device(args)
    if cmd == "screenshot":
        return _cmd_screenshot(args)
    if cmd == "view":
        from .view import Viewer

        Viewer(args.height).run()
        return 0
    if cmd == "mcp":
        from .mcp import serve_stdio

        return serve_stdio()

    with Client() as c:
        if cmd == "status":
            return _cmd_status(args, c)
        if cmd == "bench":
            return _cmd_bench(args, c)
        if cmd == "ping":
            ok = c.ping()
            print("PONG" if ok else "no answer")
            return 0 if ok else 1
        if cmd in ("tap", "doubletap", "point"):
            op = {"tap": "tap", "doubletap": "double_tap", "point": "point"}[cmd]
            r = c.call(op, x=args.x, y=args.y)
            _print(args, r, _fmt_go(r))
        elif cmd == "longpress":
            r = c.long_press(args.x, args.y, args.ms)
            _print(args, r, _fmt_go(r))
        elif cmd == "rclick":
            r = c.secondary(args.x, args.y)
            _print(args, r, _fmt_go(r))
        elif cmd == "swipe":
            r = c.swipe(args.x, args.y, args.dx, args.dy)
            _print(args, r, _fmt_go(r))
        elif cmd == "where":
            r = c.where()
            _print(args, r, f"x={r['x']:.0f} y={r['y']:.0f}")
        elif cmd == "type":
            r = c.type_text(" ".join(args.text))
            note = f", {r['skipped']} non-ASCII character(s) skipped" if r["skipped"] else ""
            _print(args, r, f"OK typed {r['typed']} character(s){note}")
        elif cmd == "raw":
            r = c.raw(" ".join(args.line))
            _print(args, r, r)
            return 1 if r.startswith("ERR") else 0
        else:
            simple: dict[str, Callable[[], None]] = {
                "scroll": lambda: c.scroll(args.n),
                "key": lambda: c.key(args.name),
                "click": c.click,
                "release": c.release,
                "move": lambda: c.move(args.dx, args.dy),
            }
            simple[cmd]()
            _print(args, None, "OK")
    return 0


def main(argv: Sequence[str] | None = None) -> None:
    from .config import ConfigError
    from .frames import VisionError
    from .phone_setup import SetupError

    try:
        code = run(argv)
    except (DaemonError, ConfigError, VisionError, SetupError) as e:
        print(f"Error: {e}", file=sys.stderr)
        code = 1
    except KeyboardInterrupt:
        print(file=sys.stderr)
        code = 130
    sys.exit(code)


if __name__ == "__main__":
    main()
