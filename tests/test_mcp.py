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


def make() -> tuple[McpServer, FakeClient]:
    fc = FakeClient()
    return McpServer(client_factory=lambda: fc, screenshot=lambda grid: b"PNGDATA"), fc  # type: ignore[arg-type,return-value]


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
