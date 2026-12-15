"""iphonectl: control a real iPhone from Linux.

Screen in: AirPlay mirroring (UxPlay) writes the newest frame to a JPEG file.
Input out: an ESP32 acts as a Bluetooth LE mouse and keyboard for the iPhone.
The daemon (`iphonectl daemon`) owns the serial port, the frames and the pointer
tracker; everything else talks to it through a unix socket (see `client`).
"""

__version__ = "2.0.0"
