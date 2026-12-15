# pointer-control Specification

## Purpose

Moves the iPhone's AssistiveTouch pointer to a target given in iPhone points,
although the mouse only moves relatively and iOS accelerates it, by watching
the pointer in the mirrored frames and correcting in a closed loop.

## Requirements

### Requirement: Pointer recognition
The system SHALL recognise the pointer as a red ring (the iOS pointer colour
setting Red) that changed between two frames. Red screen content that did not
change SHALL NOT be taken for the pointer. The position SHALL be the ring's
centre, taken from its red centre dot when visible, so that other red content
that changed next to the ring cannot shift it; only a measurement that is the
pointer alone SHALL teach the pointer size.

#### Scenario: Red notification badge
- **WHEN** a static red badge is on screen near the pointer
- **THEN** the measured pointer position is the ring, not the badge

#### Scenario: Pointer over a colourful background
- **WHEN** the pointer moves over a photo
- **THEN** the pointer is found, or the search reports failure; it never reports a wrong position silently

#### Scenario: Red icon changes under the pointer
- **WHEN** red content next to the pointer changes because the pointer hovers over it (for example a home-screen folder that dims, so its red app icons change)
- **THEN** the measured position is the ring's centre, within 2 pt
- **AND** the learned pointer size does not change from that measurement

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
significantly changed frame arrived for a quiet time, and after a pointer move
also until at least one significantly changed frame arrived; it SHALL then use
the newest frame. A frame is significantly changed if more pixels than a
threshold differ from the frame before it; by default the threshold follows the
pointer size. A maximum wait caps it. The three times and the threshold SHALL
be configurable.

#### Scenario: Screen keeps changing
- **WHEN** a video plays so large parts of the screen change in every frame
- **THEN** the wait ends at the maximum wait with the newest frame

#### Scenario: Small animation on screen
- **WHEN** the pointer is moved while a small animation keeps sending frames (for example the second hand of the Clock icon, about 180 changed pixels per frame)
- **THEN** the wait ends about the quiet time after the pointer stopped, well before the maximum wait, with the newest frame
- **AND** the measured position is as accurate as without the animation

#### Scenario: No animation on screen
- **WHEN** nothing on the screen animates and the pointer is moved
- **THEN** the wait ends the quiet time after the last frame of the move, as before this change

#### Scenario: Nothing changes after an action that does not move the pointer
- **WHEN** no new frame arrives after such an action
- **THEN** the wait ends after the latency floor (at least the quiet time after the last frame) with the newest frame

#### Scenario: Pointer pinned at an edge
- **WHEN** a move does not change the screen, so no significantly changed frame arrives (small animations may still send frames)
- **THEN** the wait ends at the maximum wait with the newest frame

#### Scenario: Old behaviour on request
- **WHEN** the threshold is set to 1 pixel
- **THEN** every frame that differs at all counts as a change, as before this change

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
