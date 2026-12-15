## ADDED Requirements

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
