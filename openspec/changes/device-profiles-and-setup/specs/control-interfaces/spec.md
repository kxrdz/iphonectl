# Spec Delta

## MODIFIED Requirements

### Requirement: Command line
The `iphonectl` command SHALL offer every device action plus `daemon`, `status`,
`doctor`, `where`, `point`, `screenshot`, `bench`, `config`, `setup`, `device`,
`view`, `mcp` and `raw`. It SHALL exit with status 0 on success and non-zero
with a one-line `Error:` message on failure.

#### Scenario: Daemon not running
- **WHEN** `iphonectl tap 10 10` runs while no daemon is running
- **THEN** it prints an error that says how to start the daemon and exits non-zero

#### Scenario: Fast start
- **WHEN** a simple command such as `iphonectl ping` runs
- **THEN** the client does not load the image-processing libraries

#### Scenario: Help without a fixed model
- **WHEN** `iphonectl --help` runs
- **THEN** the text does not name a particular iPhone model or screen size

### Requirement: Status and diagnostics
`status` SHALL report daemon, ESP32, Bluetooth link, firmware version, frame
age, the active phone (name, model, screen size) and the mirroring phone.
`doctor` SHALL check every part of the setup (serial device, permissions,
daemon, mirror process, frame file, config, active profile and whether it has
been calibrated) and print a fix for each problem.

#### Scenario: User not in the serial group
- **WHEN** doctor runs and the user cannot open the serial device
- **THEN** it reports the permission problem and how to fix it

#### Scenario: Phone not calibrated
- **WHEN** doctor runs and the active phone's profile has never been calibrated
- **THEN** it reports that and says to run `iphonectl setup`

### Requirement: MCP server
`iphonectl mcp` SHALL run a Model Context Protocol server on stdio that offers
tools to take a screenshot (as an image in point coordinates), tap, double tap,
long press, swipe, scroll, type, press a key, and read the status. Its
instructions and tool descriptions SHALL name the active phone's model and
screen size instead of a fixed one.

#### Scenario: Agent takes a screenshot
- **WHEN** an MCP client calls the screenshot tool and the active phone is 393x852 points
- **THEN** it receives a PNG image of 393×852 pixels whose pixels are tap coordinates

#### Scenario: Another phone is active
- **WHEN** the active phone is 402x874 points
- **THEN** the screenshot is 402×874 pixels and the tool result states that size

#### Scenario: Tool error
- **WHEN** a tool call fails, for example because the phone is not connected
- **THEN** the tool result is marked as an error and contains the message, and the server keeps running

### Requirement: Configuration
Machine settings SHALL live in one JSON file and per-phone settings in one JSON
file per phone. For both, unknown keys SHALL be ignored with a warning, missing
keys SHALL get defaults, invalid values SHALL be rejected, and files SHALL be
written atomically. `iphonectl config` SHALL set per-phone keys in the active
phone's profile.

#### Scenario: Set a value
- **WHEN** `iphonectl config quiet 0.08` runs
- **THEN** the value is validated, saved, and used by the daemon from the next request on

#### Scenario: Invalid value
- **WHEN** `iphonectl config tol abc` runs
- **THEN** it fails with an error and the file is unchanged

#### Scenario: Set a per-phone value
- **WHEN** `iphonectl config scale_x 1.5` runs while phone A is active
- **THEN** A's profile holds 1.5 and the machine config and other profiles are unchanged
