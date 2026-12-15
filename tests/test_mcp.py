from __future__ import annotations

import io
import json
from typing import Any

from iphonectl.client import DaemonError
from iphonectl.mcp import TOOLS, McpServer


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    def tap(self, x: float, y: float) -> dict[str, Any]:
        self.calls.append(("tap", (x, y)))
        return {"x": x, "y": y, "error": 1.0}

    def key(self, name: str) -> None:
        raise DaemonError("iPhone not connected over Bluetooth", "not_connected")

    def status(self) -> dict[str, Any]:
        return {"connected": True}


def rpc(server: McpServer, *msgs: dict[str, Any]) -> list[dict[str, Any]]:
    inp = io.StringIO("".join(json.dumps(m) + "\n" for m in msgs))
    out = io.StringIO()
    server.serve(inp, out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


PRO_15 = {"name": "A", "model": "iPhone16,1", "model_name": "iPhone 15 Pro", "screen": [393, 852]}
PRO_16 = {"name": "B", "model": "iPhone17,1", "model_name": "iPhone 16 Pro", "screen": [402, 874]}


def make(device: dict[str, Any] | None = PRO_15) -> tuple[McpServer, FakeClient]:
    fc = FakeClient()
    shots: list[tuple[int, int, int]] = []

    def shot(w: int, h: int, grid: int) -> bytes:
        shots.append((w, h, grid))
        return b"PNGDATA"

    s = McpServer(client_factory=lambda: fc, screenshot=shot, device=lambda: device)  # type: ignore[arg-type,return-value]
    s.shots = shots  # type: ignore[attr-defined]
    return s, fc


def init_and_shot(s: McpServer) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    init, lst, shot = rpc(
        s,
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "screenshot", "arguments": {"grid": 50}},
        },
    )
    return init["result"], lst["result"], shot["result"]


def test_instructions_and_screenshot_follow_the_active_phone() -> None:
    s, _ = make(PRO_15)
    init, _lst, shot = init_and_shot(s)
    assert "393 x 852" in init["instructions"]
    assert s.shots == [(393, 852, 50)]  # type: ignore[attr-defined]
    assert shot["content"][1] == {
        "type": "text",
        "text": "393x852 points (image pixel = tap coordinate, origin top left)",
    }
    s, _ = make(PRO_16)
    init, lst, shot = init_and_shot(s)
    assert "iPhone 16 Pro" in init["instructions"]
    assert "402 x 874" in init["instructions"]
    assert s.shots == [(402, 874, 50)]  # type: ignore[attr-defined]
    assert shot["content"][1]["text"].startswith("402x874 points")
    # Nothing names a fixed model or size (tool lists are cached by clients).
    text = json.dumps([init, lst, shot])
    for fixed in ("iPhone 15 Pro", "393", "852"):
        assert fixed not in text


def test_screenshot_without_a_phone_is_a_tool_error() -> None:
    s, _ = make(None)
    init, _lst, shot = init_and_shot(s)
    assert "screen size" in init["instructions"]
    assert shot["isError"] is True
    assert "iphonectl setup" in shot["content"][0]["text"]


def test_initialize_and_list() -> None:
    s, _ = make()
    init, lst = rpc(
        s,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}},
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["capabilities"] == {"tools": {}}
    names = {t["name"] for t in lst["result"]["tools"]}
    assert {"screenshot", "tap", "long_press", "swipe", "type_text", "press_key"} <= names
    assert len(names) == len(TOOLS)


def test_tap_and_screenshot() -> None:
    s, fc = make()
    tap, shot = rpc(
        s,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "tap", "arguments": {"x": 10, "y": 20}},
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "screenshot", "arguments": {}},
        },
    )
    assert fc.calls == [("tap", (10, 20))]
    assert tap["result"]["isError"] is False
    img = shot["result"]["content"][0]
    assert img["type"] == "image"
    assert img["mimeType"] == "image/png"


def test_tool_error_keeps_running() -> None:
    s, _ = make()
    err, missing, st = rpc(
        s,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "press_key", "arguments": {"key": "ENTER"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "tap", "arguments": {"x": 1}},
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "status", "arguments": {}},
        },
    )
    assert err["result"]["isError"] is True
    assert "not connected" in err["result"]["content"][0]["text"]
    assert missing["result"]["isError"] is True
    assert st["result"]["isError"] is False


def test_unknown_method_and_bad_json() -> None:
    s, _ = make()
    inp = io.StringIO('{"jsonrpc":"2.0","id":5,"method":"nope"}\nnot json\n')
    out = io.StringIO()
    s.serve(inp, out)
    a, b = (json.loads(x) for x in out.getvalue().splitlines())
    assert a["error"]["code"] == -32601
    assert b["error"]["code"] == -32700
