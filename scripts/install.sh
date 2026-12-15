#!/usr/bin/env bash
# Installs iphonectl for the current user. Safe to run again.
#  - creates the virtual environment (uv sync)
#  - ~/.local/bin/iphonectl wrapper (an existing one is kept as iphonectl.old)
#  - systemd user units (installed, NOT enabled)
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN="$HOME/.local/bin"
UNITS="$HOME/.config/systemd/user"

command -v uv >/dev/null || { echo "uv is missing (Arch: pacman -S uv)" >&2; exit 1; }

echo "==> Python environment"
(cd "$REPO" && uv sync --quiet)

echo "==> $BIN/iphonectl"
mkdir -p "$BIN"
WRAPPER="#!/usr/bin/env bash
exec \"$REPO/.venv/bin/iphonectl\" \"\$@\""
if [[ -f "$BIN/iphonectl" ]] && ! grep -qF "$REPO/.venv/bin/iphonectl" "$BIN/iphonectl"; then
    mv "$BIN/iphonectl" "$BIN/iphonectl.old"
    echo "    previous iphonectl kept as $BIN/iphonectl.old"
fi
printf '%s\n' "$WRAPPER" > "$BIN/iphonectl"
chmod +x "$BIN/iphonectl"

echo "==> systemd user units in $UNITS"
mkdir -p "$UNITS"
cp "$REPO/system/iphone-hid.service" "$REPO/system/iphone-mirror.service" "$UNITS/"
sed -i "s|%h/repos/iphonectl|$REPO|g" "$UNITS/iphone-mirror.service"
systemctl --user daemon-reload 2>/dev/null || true

if [[ -e /dev/ttyUSB0 ]]; then
    grp="$(stat -c %G /dev/ttyUSB0)"
    if ! id -nG | grep -qw "$grp"; then
        echo "note: your session is not in group '$grp' (needed for /dev/ttyUSB0)."
        echo "      If you were added already, log out and in again; otherwise:"
        echo "      sudo usermod -aG $grp \$USER"
    fi
fi

cat <<MSG

Done. Next:
  iphonectl doctor                          check the setup
  systemctl --user enable --now iphone-hid  (optional) start the daemon at login
  claude mcp add iphone -- iphonectl mcp    (optional) let Claude Code use the phone
MSG
