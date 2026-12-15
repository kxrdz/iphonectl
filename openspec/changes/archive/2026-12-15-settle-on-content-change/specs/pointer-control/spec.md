## MODIFIED Requirements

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
