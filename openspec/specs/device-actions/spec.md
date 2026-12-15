# device-actions Specification

## Purpose

Defines the actions a person or an agent can perform on the phone, their
coordinates and their limits, independent of which interface triggers them.

## Requirements

### Requirement: Tap
A tap at (x, y) in points SHALL move the pointer there and click once, and SHALL
report the measured position and the time it took.

#### Scenario: Tap an icon
- **WHEN** a tap at (60, 120) is requested
- **THEN** the pointer is brought within tolerance of (60, 120), one click is sent, and the result contains the final position and duration

### Requirement: Double tap
A double tap SHALL point once and click twice with a short pause.

#### Scenario: Zoom a photo
- **WHEN** a double tap at (196, 426) is requested
- **THEN** two clicks are sent at the same pointer position

### Requirement: Long press
A long press SHALL point, hold the button for the requested duration (default
800 ms, at most 10 s), and release it. The button SHALL be released even if an
error happens during the hold.

#### Scenario: Open a context menu
- **WHEN** a long press at (60, 120) for 800 ms is requested
- **THEN** the button is held for 800 ms and then released

#### Scenario: Too long
- **WHEN** a long press of 60 s is requested
- **THEN** the request is rejected with an error before anything moves

### Requirement: Swipe
A swipe SHALL press at the start point, move by (dx, dy) points, and release.
The remembered pointer position SHALL be forgotten afterwards.

#### Scenario: Scroll a list up
- **WHEN** a swipe from (196, 600) by (0, -300) is requested
- **THEN** the button goes down at (196, 600), the pointer moves about 300 points up, and the button is released

### Requirement: Scroll
Scroll SHALL send mouse wheel steps; positive values scroll up.

#### Scenario: Scroll down
- **WHEN** scroll -5 is requested
- **THEN** five wheel steps downwards are sent

### Requirement: Typing
Typing SHALL send text as US-layout key presses. Line breaks SHALL become Enter.
Characters outside ASCII SHALL be skipped and the number of skipped characters
SHALL be reported.

#### Scenario: Text with an umlaut
- **WHEN** "Grüße" is typed
- **THEN** "Gre" arrives and the result says 2 characters were skipped

### Requirement: Keys and shortcuts
Key presses SHALL accept named keys and combinations joined with `+`, such as
`ENTER`, `ESC`, `GUI+H` (home) and `GUI+SPACE` (search). Unknown names SHALL fail.

#### Scenario: Go home
- **WHEN** the key `GUI+H` is requested
- **THEN** the iPhone receives Command+H

#### Scenario: Unknown key
- **WHEN** the key `FOO` is requested
- **THEN** the request fails with "unknown key"

### Requirement: Emergency release
A release action SHALL let go of all mouse buttons and keys at once.

#### Scenario: Stuck button
- **WHEN** release is requested while the button is held
- **THEN** the button and all keys are released

### Requirement: Coordinates
All action coordinates SHALL be iPhone points with the origin at the top left in
portrait, 393×852 for the iPhone 15 Pro, configurable through the config file.

#### Scenario: Screen centre
- **WHEN** a tap at (196, 426) is requested
- **THEN** the pointer goes to the centre of the screen
