from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from iphonectl import cli
from test_daemon import Rig


def run_cli(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "iphonectl.cli", *args],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
        timeout=30,
        check=False,
    )


def test_no_daemon_message(tmp_path: Path) -> None:
    p = run_cli(["tap", "10", "10"], {"IPHONECTL_SOCKET": str(tmp_path / "x.sock")})
    assert p.returncode == 1
    assert p.stderr.startswith("Error: the daemon is not running")


def test_ping_does_not_import_numpy(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    code = (
        "import sys, runpy; sys.argv=['iphonectl','ping'];\n"
        "try: runpy.run_module('iphonectl.cli', run_name='__main__')\n"
        "except SystemExit as e: print('exit', e.code)\n"
        "print('numpy' in sys.modules, 'PIL' in sys.modules)"
    )
    p = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={**os.environ, "IPHONECTL_SOCKET": str(rig.sock)},
        timeout=30,
        check=False,
    )
    assert "PONG" in p.stdout
    assert p.stdout.strip().endswith("False False")


def test_tap_and_json_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = Rig(tmp_path)
    monkeypatch.setenv("IPHONECTL_SOCKET", str(rig.sock))
    assert cli.run(["tap", "196", "426"]) == 0
    assert capsys.readouterr().out.startswith("OK at (")
    assert cli.run(["--json", "type", "hi"]) == 0
    assert json.loads(capsys.readouterr().out) == {"typed": 2, "skipped": 0}


def test_config_set_and_reject(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "c.json"
    monkeypatch.setenv("IPHONECTL_CONFIG", str(cfg))
    monkeypatch.setenv("IPHONECTL_SOCKET", str(tmp_path / "none.sock"))
    assert cli.run(["config", "quiet", "0.08"]) == 0
    assert json.loads(cfg.read_text())["quiet"] == 0.08
    before = cfg.read_text()
    with pytest.raises(SystemExit) as e:
        cli.main(["config", "tol", "abc"])
    assert e.value.code == 1
    assert cfg.read_text() == before


def test_help_lists_all_commands() -> None:
    p = run_cli(["--help"], {})
    for cmd in (
        "daemon",
        "status",
        "doctor",
        "tap",
        "doubletap",
        "longpress",
        "swipe",
        "scroll",
        "type",
        "key",
        "screenshot",
        "bench",
        "config",
        "view",
        "mcp",
        "raw",
        "setup",
        "device",
    ):
        assert cmd in p.stdout


def test_help_names_no_model_or_size() -> None:
    texts = [run_cli(["--help"], {}).stdout]
    texts += [run_cli([cmd, "--help"], {}).stdout for cmd in ("screenshot", "setup", "device")]
    for text in texts:
        for fixed in ("15 Pro", "393", "852"):
            assert fixed not in text
    assert "active phone" in texts[0]


def test_doctor_permission_fix_mentions_relogin(monkeypatch: pytest.MonkeyPatch) -> None:
    import grp as grp_mod

    from iphonectl import doctor

    class G:
        gr_mem = ("me",)

    monkeypatch.setattr(doctor.getpass, "getuser", lambda: "me")
    monkeypatch.setattr(grp_mod, "getgrnam", lambda name: G())
    fix = doctor._serial_fix("could not open port: [Errno 13] Permission denied", "/nonexistent")
    assert "log out and in again" in fix
    assert "newgrp uucp" in fix


def test_readme_commands_exist() -> None:
    """Every `iphonectl <command>` in the README is a real command (and its options)."""
    import re

    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text()
    parser = cli._parser()
    sub = next(a for a in parser._actions if a.dest == "cmd")
    commands = sub.choices  # type: ignore[attr-defined]
    used = set(re.findall(r"iphonectl ([a-z]+)", readme))
    assert used
    assert used <= set(commands), used - set(commands)
    for opt in re.findall(r"iphonectl setup (--[a-z]+)", readme):
        assert opt in commands["setup"].format_help()
    for action in re.findall(r"iphonectl device ([a-z]+)", readme):
        assert action in commands["device"].format_help()
