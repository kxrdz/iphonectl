"""scripts/uxplay-start.sh with a fake `uxplay` on PATH."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

from iphonectl import devices

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "uxplay-start.sh"
LINE = "connection request from My iPhone (iPhone16,1) with deviceID = 02:00:00:AA:BB:CC"


def fake_uxplay(tmp: Path, body: str) -> dict[str, str]:
    bindir = tmp / "bin"
    bindir.mkdir()
    exe = bindir / "uxplay"
    exe.write_text("#!/usr/bin/env bash\n" + body)
    exe.chmod(0o755)
    return {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "XDG_RUNTIME_DIR": str(tmp),
        "IPHONECTL_CLIENT": str(tmp / "client.txt"),
        "IPHONECTL_FRAME": str(tmp / "frame.jpg"),
        "NO_WINDOW": "1",
    }


def test_output_passes_through_and_client_is_recorded(tmp_path: Path) -> None:
    env = fake_uxplay(
        tmp_path,
        f'echo "UxPlay 1.73.7: starting"\necho "{LINE}"\necho "warning: x" >&2\n'
        'echo "last line without newline"; printf "tail"\nexit 3\n',
    )
    t0 = time.time()
    p = subprocess.run(
        [str(SCRIPT)], env=env, capture_output=True, text=True, timeout=20, check=False
    )
    assert p.returncode == 3  # UxPlay's exit status
    assert p.stdout == f"UxPlay 1.73.7: starting\n{LINE}\nlast line without newline\ntail\n"
    assert p.stderr == "warning: x\n"
    client = devices.parse_client_file((tmp_path / "client.txt").read_text())
    assert client is not None
    assert (client.name, client.model, client.device_id) == (
        "My iPhone",
        "iPhone16,1",
        "02:00:00:AA:BB:CC",
    )
    assert t0 - 1 <= client.t <= time.time() + 1
    assert sorted(f.name for f in tmp_path.iterdir()) == ["bin", "client.txt"]  # no temp left


def test_unrecognised_output_leaves_client_file(tmp_path: Path) -> None:
    env = fake_uxplay(tmp_path, 'echo "connection request from ???"\nexit 0\n')
    (tmp_path / "client.txt").write_text("1.0\nold\n")
    p = subprocess.run(
        [str(SCRIPT)], env=env, capture_output=True, text=True, timeout=20, check=False
    )
    assert p.returncode == 0
    assert p.stdout == "connection request from ???\n"
    # the line is recorded, but it does not parse: the daemon ignores it
    assert devices.parse_client_file((tmp_path / "client.txt").read_text()) is None


def test_term_is_forwarded_and_status_returned(tmp_path: Path) -> None:
    env = fake_uxplay(
        tmp_path,
        "trap 'echo got TERM; exit 7' TERM\necho ready\nwhile :; do sleep 0.05; done\n",
    )
    p = subprocess.Popen(
        [str(SCRIPT)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    assert p.stdout is not None
    assert p.stdout.readline() == "ready\n"
    p.send_signal(signal.SIGTERM)
    out, _ = p.communicate(timeout=10)
    assert p.returncode == 7
    assert out == "got TERM\n"


def test_missing_uxplay(tmp_path: Path) -> None:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "bash").symlink_to(shutil.which("bash") or "/bin/bash")
    env = {**os.environ, "PATH": str(bindir)}  # bash only, no uxplay
    p = subprocess.run(
        [str(SCRIPT)], env=env, capture_output=True, text=True, timeout=20, check=False
    )
    assert p.returncode == 1
    assert "not installed" in p.stderr
