# control-interfaces Specification

## Purpose

Gives people and AI agents ways to use the phone: a command line, a viewer
window, a Python client and an MCP server, plus diagnostics and an installer.

## Requirements

### Requirement: Command line
The `iphonectl` command SHALL offer every device action plus `daemon`, `status`,
`doctor`, `where`, `point`, `screenshot`, `bench`, `config`, `view`, `mcp` and
`raw`. It SHALL exit with status 0 on success and non-zero with a one-line
`Error:` message on failure.

#### Scenario: Daemon not running
- **WHEN** `iphonectl tap 10 10` runs while no daemon is running
- **THEN** it prints an error that says how to start the daemon and exits non-zero

#### Scenario: Fast start
- **WHEN** a simple command such as `iphonectl ping` runs
- **THEN** the client does not load the image-processing libraries

### Requirement: Status and diagnostics
`status` SHALL report daemon, ESP32, Bluetooth link, firmware version and frame
age. `doctor` SHALL check every part of the setup (serial device, permissions,
daemon, mirror process, frame file, config) and print a fix for each problem.

#### Scenario: User not in the serial group
- **WHEN** doctor runs and the user cannot open the serial device
- **THEN** it reports the permission problem and how to fix it

### Requirement: Viewer
The viewer SHALL show the mirrored screen and map input to actions: click to
tap, drag to swipe, hold to long press, Ctrl+click to double tap, right click
to secondary click, wheel to scroll, keys to typing. A plain click SHALL be sent
at once (no waiting for a possible second click). It SHALL show the result
and duration of each action and stay responsive while actions run.

#### Scenario: Click in the viewer
- **WHEN** the user clicks the viewer at a spot
- **THEN** a tap is sent at the corresponding point and the status line shows its duration

### Requirement: MCP server
`iphonectl mcp` SHALL run a Model Context Protocol server on stdio that offers
tools to take a screenshot (as an image in point coordinates), tap, double tap,
long press, swipe, scroll, type, press a key, and read the status.

#### Scenario: Agent takes a screenshot
- **WHEN** an MCP client calls the screenshot tool
- **THEN** it receives a PNG image of 393×852 pixels whose pixels are tap coordinates

#### Scenario: Tool error
- **WHEN** a tool call fails, for example because the phone is not connected
- **THEN** the tool result is marked as an error and contains the message, and the server keeps running

### Requirement: Configuration
Settings SHALL live in one JSON file. Unknown keys SHALL be ignored with a
warning, missing keys SHALL get defaults, invalid values SHALL be rejected, and
the file SHALL be written atomically.

#### Scenario: Set a value
- **WHEN** `iphonectl config quiet 0.08` runs
- **THEN** the value is validated, saved, and used by the daemon from the next request on

#### Scenario: Invalid value
- **WHEN** `iphonectl config tol abc` runs
- **THEN** it fails with an error and the file is unchanged

### Requirement: Install
An install script SHALL set up the environment, install the `iphonectl`
command for the user, and install (but not enable) systemd user units for the
daemon and the mirror.

#### Scenario: Fresh install
- **WHEN** the install script runs
- **THEN** `iphonectl --help` works from a new shell
