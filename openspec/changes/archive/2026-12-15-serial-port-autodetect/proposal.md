# Proposal

## Why

The ESP32 came back as `/dev/ttyUSB1` after a USB reconnect, so the daemon and
`make firmware-upload` (both fixed on `/dev/ttyUSB0`) stopped working.

## What Changes

- New default port `auto`: the stable `/dev/serial/by-id/` link of the USB-serial chip.
- A configured port that does not exist falls back to auto-detection; the daemon
  re-detects on every reconnect.
- `make firmware-upload` detects the port, checks write access and stops the systemd daemon.

## Capabilities

### New Capabilities

### Modified Capabilities
- `hid-bridge`: finding the serial port.

## Impact

`paths.py`, `serial_link.py`, `doctor.py`, `config.py`, `Makefile`.
