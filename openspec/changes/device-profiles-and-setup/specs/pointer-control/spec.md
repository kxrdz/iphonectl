# Spec Delta

## MODIFIED Requirements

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

#### Scenario: Other pointer size setting
- **WHEN** the iOS pointer size setting makes the ring 40 or 110 points wide and the profile's pointer size has been learned
- **THEN** the ring and its centre dot are recognised as reliably as with the default size, without a wiggle on a normal screen

### Requirement: Closed-loop accuracy
Pointing SHALL end within the tolerance (default 8 points) of the target or
report an error after the maximum number of corrections (default 6). Targets
outside the active phone's screen SHALL be clamped to that screen.

#### Scenario: Accurate pointing
- **WHEN** the pointer is sent to (196, 426)
- **THEN** its measured final position is within 8 points of (196, 426)

#### Scenario: Target off screen
- **WHEN** the active phone is 393x852 points and the target is (500, -20)
- **THEN** the pointer is sent to (392, 0)

### Requirement: Learning the overshoot
The system SHALL learn the overshoot of long moves (60 points or more) per axis
from measured moves, smooth it, keep it between 0.5 and 2, and store it in the
active phone's profile, so it carries over to the next start.

#### Scenario: Long move overshoots
- **WHEN** a long horizontal move travels 20 % farther than planned
- **THEN** the stored horizontal gain of the active phone moves towards 1.2

## ADDED Requirements

### Requirement: Per-phone mouse scale
The mouse counts per point for short moves SHALL be a per-phone value from the
active profile, measured by calibration, not a fixed constant.

#### Scenario: Two phones with different scales
- **WHEN** phone A's profile has scale 1.4 and phone B's has 1.8 and B becomes active
- **THEN** short moves on B use 1.8 counts per point
