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
set -euo pipefail

FRAME="${IPHONECTL_FRAME:-${XDG_RUNTIME_DIR:-/tmp}/iphone-frame.jpg}"
QUALITY="${JPEG_QUALITY:-85}"
DISPLAY_SINK=waylandsink
if [[ -n "${NO_WINDOW:-}" ]]; then
    DISPLAY_SINK=fakesink
fi

if ! command -v uxplay >/dev/null; then
    echo "uxplay is not installed (Arch: yay -S uxplay)" >&2
    exit 1
fi

SINK="queue ! tee name=t ! queue leaky=downstream max-size-buffers=2 ! jpegenc quality=$QUALITY ! multifilesink location=$FRAME t. ! queue ! $DISPLAY_SINK"
exec uxplay -n iPhone-Spiegel -nh -p -fps 30 -vs "$SINK" "$@"
