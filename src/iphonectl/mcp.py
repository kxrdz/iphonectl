"""MCP server on stdio: lets Claude (or any MCP client) see and control the iPhone.

Register in Claude Code:
    claude mcp add iphone -- iphonectl mcp

JSON-RPC 2.0, one message per line. Implements initialize, ping, tools/list and
tools/call. Every tool talks to the running daemon.
"""

from __future__ import annotations

import base64
import io
import json
import sys
from collections.abc import Callable
from typing import IO, Any

from . import __version__
from .client import Client, DaemonError

SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")

INSTRUCTIONS = """\
Controls a real iPhone 15 Pro (portrait). Coordinates are iPhone points: origin top
left, 393 x 852. Loop: call `screenshot` (its pixels are tap coordinates), find the
target, act with one tool, wait for animations, then take a screenshot again to
check. Typing is US layout, ASCII only. Never buy, send, delete or confirm anything
the user did not ask for. Stop and ask at passcode or password prompts."""

_XY = {
    "x": {"type": "number", "description": "x in points (0..392)"},
    "y": {"type": "number", "description": "y in points (0..851)"},
}


def _tool(name: str, desc: str, props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "name": name,
        "description": desc,
        "inputSchema": {"type": "object", "properties": props, "required": required},
    }


TOOLS = [
    _tool(
        "screenshot",
        "Current iPhone screen as a 393x852 PNG; pixel coordinates are tap coordinates.",
        {"grid": {"type": "integer", "description": "draw a labelled grid every N points (0=off)"}},
        [],
    ),
    _tool("tap", "Tap at (x, y).", _XY, ["x", "y"]),
    _tool("double_tap", "Double tap at (x, y).", _XY, ["x", "y"]),
    _tool(
        "long_press",
        "Press and hold at (x, y), e.g. to open a context menu or move icons.",
        {**_XY, "ms": {"type": "integer", "description": "hold time in ms (default 800)"}},
        ["x", "y"],
    ),
    _tool(
        "swipe",
        "Press at (x, y), move by (dx, dy) points, release. Scroll content up: dy < 0.",
        {**_XY, "dx": {"type": "number"}, "dy": {"type": "number"}},
        ["x", "y", "dx", "dy"],
    ),
    _tool(
        "scroll",
        "Mouse wheel at the pointer position. n > 0 scrolls up, n < 0 down.",
        {"n": {"type": "integer"}},
        ["n"],
    ),
    _tool(
        "type_text",
        "Type text into the focused field (US layout, ASCII only; newline = Enter).",
        {"text": {"type": "string"}},
        ["text"],
    ),
    _tool(
        "press_key",
        "Press a key or combination: ENTER, ESC, TAB, BACKSPACE, UP/DOWN/LEFT/RIGHT, "
        "GUI+H (home), GUI+SPACE (search).",
        {"key": {"type": "string"}},
        ["key"],
    ),
    _tool("status", "Daemon, ESP32, Bluetooth and mirror status.", {}, []),
]


class McpServer:
    def __init__(
        self,
        client_factory: Callable[[], Client] = Client,
        screenshot: Callable[[int], bytes] | None = None,
    ) -> None:
        self._client_factory = client_factory
        self._client: Client | None = None
        self._screenshot = screenshot or _png_screenshot

    @property
    def client(self) -> Client:
        if self._client is None:
            self._client = self._client_factory()
        return self._client

    # ------------------------------------------------------------ tools
    def call_tool(self, name: str, a: dict[str, Any]) -> list[dict[str, Any]]:
        c = self.client
        if name == "screenshot":
            png = self._screenshot(int(a.get("grid") or 0))
            return [
                {"type": "image", "data": base64.b64encode(png).decode(), "mimeType": "image/png"}
            ]
        if name == "tap":
            r: Any = c.tap(a["x"], a["y"])
        elif name == "double_tap":
            r = c.double_tap(a["x"], a["y"])
        elif name == "long_press":
            r = c.long_press(a["x"], a["y"], a.get("ms"))
        elif name == "swipe":
            r = c.swipe(a["x"], a["y"], a["dx"], a["dy"])
        elif name == "scroll":
            c.scroll(int(a["n"]))
            r = "OK"
        elif name == "type_text":
            r = c.type_text(str(a["text"]))
        elif name == "press_key":
            c.key(str(a["key"]))
            r = "OK"
        elif name == "status":
            r = c.status()
        else:
            raise KeyError(name)
        return [{"type": "text", "text": r if isinstance(r, str) else json.dumps(r)}]

    # ------------------------------------------------------------ JSON-RPC
    def handle(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        mid = msg.get("id")
        if mid is None:  # notification (e.g. notifications/initialized)
            return None
        params = msg.get("params") or {}
        if method == "initialize":
            asked = params.get("protocolVersion")
            version = asked if asked in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
            result: dict[str, Any] = {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "iphonectl", "version": __version__},
                "instructions": INSTRUCTIONS,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name = params.get("name", "")
            if name not in {t["name"] for t in TOOLS}:
                return _error(mid, -32602, f"unknown tool {name!r}")
            try:
                content = self.call_tool(name, params.get("arguments") or {})
                result = {"content": content, "isError": False}
            except (DaemonError, KeyError, ValueError, TypeError, OSError) as e:
                if isinstance(e, DaemonError) and e.kind == "connection":
                    self._client = None
                text = f"missing argument {e}" if isinstance(e, KeyError) else str(e)
                result = {"content": [{"type": "text", "text": f"Error: {text}"}], "isError": True}
            except Exception as e:  # noqa: BLE001 - e.g. VisionError; keep serving
                result = {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True}
        else:
            return _error(mid, -32601, f"method not found: {method}")
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def serve(self, inp: IO[str], out: IO[str]) -> None:
        for raw in inp:
            text = raw.strip()
            if not text:
                continue
            try:
                msg = json.loads(text)
            except json.JSONDecodeError:
                answer: dict[str, Any] | None = _error(None, -32700, "parse error")
            else:
                answer = self.handle(msg) if isinstance(msg, dict) else None
            if answer is not None:
                out.write(json.dumps(answer) + "\n")
                out.flush()


def _error(mid: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _png_screenshot(grid: int) -> bytes:
    from . import config as config_mod
    from .screen import screenshot

    cfg = config_mod.load(warn=False)
    img = screenshot(cfg.screen_w, cfg.screen_h, points=True, grid=grid)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False)
    return buf.getvalue()


def serve_stdio() -> int:
    McpServer().serve(sys.stdin, sys.stdout)
    return 0
