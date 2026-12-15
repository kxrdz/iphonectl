#!/usr/bin/env bash
# Starts the AirPlay receiver for the iPhone.
#  -n iPhone-Spiegel : name in the iPhone's Screen Mirroring list
#  -nh               : do not append the host name
#  -p                : fixed ports (TCP 7000,7001,7100 / UDP 6000,6001,7011) for the firewall
#  -fps 30           : the iPhone sends at most 30 frames per second
#  -vs ...           : show the video AND write every frame as a JPEG to
#                      $XDG_RUNTIME_DIR/iphone-frame.jpg for iphonectl.
#     The string starts with "queue": UxPlay names its first element.
#     No videorate: it held the newest frame back until the next one arrived.
#     The iPhone sends frames only when the screen changes, so this costs
#     nothing while the screen is still.
#
#  NO_WINDOW=1 scripts/uxplay-start.sh   -> no UxPlay window, frame file only
#                                          (e.g. when you use `iphonectl view`)
#
# UxPlay's output is passed through unchanged. When a phone connects, its line
# ("connection request from <name> (<model>) with deviceID = <id>") is written
# with the time to $XDG_RUNTIME_DIR/iphone-client.txt, so the daemon can use
# that phone's profile. The script stays UxPlay's parent: it forwards TERM/INT
# and exits with UxPlay's status.
set -euo pipefail

FRAME="${IPHONECTL_FRAME:-${XDG_RUNTIME_DIR:-/tmp}/iphone-frame.jpg}"
CLIENT="${IPHONECTL_CLIENT:-${XDG_RUNTIME_DIR:-/tmp}/iphone-client.txt}"
QUALITY="${JPEG_QUALITY:-85}"
DISPLAY_SINK=waylandsink
if [[ -n "${NO_WINDOW:-}" ]]; then
    DISPLAY_SINK=fakesink
fi

if ! command -v uxplay >/dev/null; then
    echo "uxplay is not installed (Arch: yay -S uxplay)" >&2
    exit 1
fi

# Print every line unchanged; record the connection line atomically (temp + mv).
# Signals are ignored here: the filter ends when UxPlay closes its output.
record() {
    trap '' INT TERM
    local line tmp
    while IFS= read -r line || [[ -n $line ]]; do
        printf '%s\n' "$line"
        if [[ $line == *"connection request from"* ]]; then
            tmp=$(mktemp "$CLIENT.XXXXXX") || continue
            if printf '%s\n%s\n' "$(date +%s.%N)" "$line" >"$tmp"; then
                mv -f "$tmp" "$CLIENT"
            else
                rm -f "$tmp"
            fi
        fi
    done
}

# Line-buffered, so the connection line arrives at once.
LINEBUF=()
if command -v stdbuf >/dev/null; then
    LINEBUF=(stdbuf -oL -eL)
fi

SINK="queue ! tee name=t ! queue leaky=downstream max-size-buffers=2 ! jpegenc quality=$QUALITY ! multifilesink location=$FRAME t. ! queue ! $DISPLAY_SINK"
"${LINEBUF[@]}" uxplay -n iPhone-Spiegel -nh -p -fps 30 -vs "$SINK" "$@" \
    > >(record) 2> >(record >&2) &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null || true' TERM INT
status=0
wait "$pid" || status=$?
# A trapped signal interrupts `wait`: keep waiting for UxPlay's own status.
while kill -0 "$pid" 2>/dev/null; do
    status=0
    wait "$pid" || status=$?
done
wait || true # let the filters print UxPlay's last lines
exit "$status"
