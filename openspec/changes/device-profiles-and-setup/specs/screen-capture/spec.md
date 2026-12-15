# Spec Delta

## MODIFIED Requirements

### Requirement: Phone area in point coordinates
The system SHALL crop the phone area out of the video frame using only the
screen's aspect ratio, taken from the active phone's screen size in portrait,
and SHALL offer screenshots scaled to exactly that screen size in points, so
that an image pixel is a tap coordinate.

#### Scenario: Landscape video with black bars
- **WHEN** the active phone is 393x852 points and the video frame is 1920×1080 with the portrait phone in the centre
- **THEN** the crop is the centred 498×1080 area
- **AND** a points screenshot is 393×852 pixels

#### Scenario: Another phone
- **WHEN** the active phone is 440x956 points
- **THEN** a points screenshot is 440×956 pixels and its pixels are that phone's tap coordinates

#### Scenario: Dark app content
- **WHEN** the app on the phone has a black background
- **THEN** the crop is the same as with a bright background
