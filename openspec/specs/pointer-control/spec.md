# pointer-control Specification

## Purpose

Moves the iPhone's AssistiveTouch pointer to a target given in iPhone points,
although the mouse only moves relatively and iOS accelerates it, by watching
the pointer in the mirrored frames and correcting in a closed loop.

## Requirements

### Requirement: Pointer recognition
The system SHALL recognise the pointer as a red ring (the iOS pointer colour
setting Red) that changed between two frames. Red screen content that did not
change SHALL NOT be taken for the pointer.

#### Scenario: Red notification badge
- **WHEN** a static red badge is on screen near the pointer
- **THEN** the measured pointer position is the ring, not the badge

#### Scenario: Pointer over a colourful background
- **WHEN** the pointer moves over a photo
- **THEN** the pointer is found, or the search reports failure; it never reports a wrong position silently

### Requirement: Single-frame measurement after a move
After the pointer is moved, the system SHALL first try to measure its new
position from the next settled frame alone: a red ring of the learned pointer
size, near the expected position, whose pixels changed. Only if that is
ambiguous SHALL it fall back to a wiggle (move away and back, compare frames).

#### Scenario: Normal tap target
- **WHEN** the pointer is moved to a target on a normal screen
- **THEN** no wiggle is needed for the measurement

#### Scenario: Ambiguous frame
- **WHEN** two ring-shaped red areas are near the expected position
- **THEN** the system measures with a wiggle instead of guessing

### Requirement: Adaptive frame wait
After an action, the system SHALL wait at least the latency floor, then until no
new frame arrived for a quiet time, and after a pointer move also until at least
one new frame arrived; it SHALL then use the newest frame. A maximum wait caps
it. All three times SHALL be configurable.

#### Scenario: Screen keeps changing
- **WHEN** a video plays so frames never become quiet
- **THEN** the wait ends at the maximum wait with the newest frame

#### Scenario: Nothing changes after an action that does not move the pointer
- **WHEN** no new frame arrives after such an action
- **THEN** the wait ends after the latency floor (at least the quiet time after the last frame) with the newest frame

#### Scenario: Pointer pinned at an edge
- **WHEN** a move does not change the screen, so no new frame arrives
- **THEN** the wait ends at the maximum wait with the newest frame

### Requirement: Closed-loop accuracy
Pointing SHALL end within the tolerance (default 8 points) of the target or
report an error after the maximum number of corrections (default 6). Targets
outside the screen SHALL be clamped to the screen.

#### Scenario: Accurate pointing
- **WHEN** the pointer is sent to (196, 426)
- **THEN** its measured final position is within 8 points of (196, 426)

#### Scenario: Target off screen
- **WHEN** the target is (500, -20)
- **THEN** the pointer is sent to (392, 0)

### Requirement: Learning the overshoot
The system SHALL learn the overshoot of long moves (60 points or more) per axis
from measured moves, smooth it, keep it between 0.5 and 2, and store it in the
config file, so it carries over to the next start.

#### Scenario: Long move overshoots
- **WHEN** a long horizontal move travels 20 % farther than planned
- **THEN** the stored horizontal gain moves towards 1.2

### Requirement: Remembered position
The daemon SHALL remember the last measured pointer position in memory and use
it as the start of the next move. Commands that move the pointer outside the
tracker SHALL forget it.

#### Scenario: Two taps in a row
- **WHEN** a second tap follows the first one
- **THEN** it starts from the first tap's measured position without a search

#### Scenario: Raw relative move
- **WHEN** the user runs a raw relative move
- **THEN** the next tap searches for the pointer first

### Requirement: Measurable latency
The system SHALL offer a benchmark that moves the pointer to random targets
without clicking and reports per-move time, number of wiggles and final error,
plus their median and maximum.

#### Scenario: Benchmark run
- **WHEN** the benchmark runs 10 moves
- **THEN** it prints one line per move and a summary with median and maximum time and error
- **AND** no click is sent
