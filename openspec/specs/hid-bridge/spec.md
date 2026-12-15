# hid-bridge Specification

## Purpose

Connects the PC to the ESP32 that acts as the iPhone's Bluetooth mouse and
keyboard. One daemon owns the serial port, because opening the port resets the
ESP32, and every other program talks to that daemon.

## Requirements

### Requirement: Single owner of the serial port
The system SHALL open the ESP32 serial port only in the daemon and keep it open
for the daemon's lifetime. Clients SHALL reach the ESP32 only through the
daemon's unix socket, which only the current user can access.

#### Scenario: Client sends a command
- **WHEN** a client asks the running daemon to send `PING`
- **THEN** the daemon writes it to the already open port and returns `PONG`
- **AND** the ESP32 is not reset by that request

#### Scenario: Second daemon
- **WHEN** a daemon is already listening on the socket and another one is started
- **THEN** the second one exits with a message that a daemon is already running

#### Scenario: Stale socket file
- **WHEN** the socket file exists but no daemon is listening
- **THEN** a new daemon removes the stale file and starts normally

### Requirement: One command at a time
The daemon SHALL run requests from several clients one after another, never
interleaved, so that a multi-step action such as a tap is not mixed with another
client's commands.

#### Scenario: Two clients tap at once
- **WHEN** two clients each request a tap at the same moment
- **THEN** one tap finishes completely before the other one starts

### Requirement: Recovery after an ESP32 reset or unplug
The daemon SHALL re-apply its motion settings (step, delay, click duration)
whenever the ESP32 reports `READY`, and SHALL reopen the port on the next
request after a serial error. It SHALL NOT repeat a command automatically after
an error, because the command may already have run.

#### Scenario: ESP32 resets
- **WHEN** the ESP32 prints `READY` while the daemon is running
- **THEN** the daemon sends `SET STEP`, `SET DELAY` and `SET CLICKMS` again before the next command

#### Scenario: USB cable is unplugged and plugged back
- **WHEN** a request fails with a serial error and the cable is plugged back in
- **THEN** that request reports an error
- **AND** the next request reopens the port and succeeds

### Requirement: Clear errors when the phone is not connected
Every action that needs the Bluetooth link SHALL fail with a message that says
the iPhone is not connected when the ESP32 reports no BLE connection.

#### Scenario: Tap while the phone is disconnected
- **WHEN** a client requests a tap and the iPhone is not connected over Bluetooth
- **THEN** the request fails with an error that says the iPhone is not connected

### Requirement: Firmware compatibility
The host SHALL work with firmware that lacks the `VERSION` command. Firmware 2.0
SHALL answer `VERSION` with its version and SHALL release all mouse buttons and
keys when the Bluetooth link drops.

#### Scenario: Old firmware
- **WHEN** the firmware answers `VERSION` with an error
- **THEN** status reports the firmware version as unknown and all other commands still work

#### Scenario: Link drops during a long press
- **WHEN** the BLE link drops while the mouse button is held
- **THEN** firmware 2.0 clears the button state, so the button is not held after reconnecting

### Requirement: Serial port detection
The daemon SHALL find the ESP32's serial port automatically when the configured
port is `auto` (the default) or does not exist, preferring the stable
`/dev/serial/by-id/` link of a known USB-serial chip, and SHALL detect it again
whenever it reopens the port.

#### Scenario: Port renumbered after a USB reconnect
- **WHEN** the ESP32 reappears as `/dev/ttyUSB1` while the config says `/dev/ttyUSB0`
- **THEN** the next request opens the ESP32 through its by-id link and succeeds

#### Scenario: Explicit port exists
- **WHEN** the configured port exists
- **THEN** exactly that port is used
