# screen-capture Specification

## Purpose

Delivers the mirrored iPhone screen to programs: the newest frame, cropped to
the phone and mapped to iPhone point coordinates, so that what an agent sees
matches where it taps.

## Requirements

### Requirement: Newest frame is never held back
The mirror pipeline SHALL write every decoded frame to the frame file, so the
file always shows the newest picture the iPhone sent. The iPhone only sends
frames when the screen changes, so no frame rate limiter is used.

#### Scenario: Pointer stops moving
- **WHEN** the pointer stops and the iPhone sends its last frame
- **THEN** that last frame is in the frame file within one frame time of its arrival

### Requirement: Frames are complete
Readers SHALL only use frames that are completely written and SHALL retry a
partly written frame instead of failing.

#### Scenario: Read during a write
- **WHEN** a frame is read while UxPlay is still writing it
- **THEN** the reader retries and returns a complete frame

### Requirement: Phone area in point coordinates
The system SHALL crop the phone area out of the video frame using only the
screen's aspect ratio (393:852 in portrait), and SHALL offer screenshots scaled
to exactly the screen size in points, so that an image pixel is a tap coordinate.

#### Scenario: Landscape video with black bars
- **WHEN** the video frame is 1920×1080 with the portrait phone in the centre
- **THEN** the crop is the centred 498×1080 area
- **AND** a points screenshot is 393×852 pixels

#### Scenario: Dark app content
- **WHEN** the app on the phone has a black background
- **THEN** the crop is the same as with a bright background

### Requirement: Labelled grid
Screenshots SHALL optionally carry a labelled coordinate grid every N points.

#### Scenario: Grid every 50 points
- **WHEN** a screenshot is taken with grid 50
- **THEN** lines are drawn at x and y = 0, 50, 100, … with their values written next to them

### Requirement: Clear errors without frames
When no frame file exists, every screen-dependent request SHALL fail with a
message that explains how to start the mirror. A frame older than the freshness
limit SHALL be reported by the status and doctor commands, but SHALL still be
used, because a static screen sends no new frames.

#### Scenario: Mirror not running
- **WHEN** a screenshot is requested and no frame file exists
- **THEN** the error says to start the mirror and turn on Screen Mirroring on the iPhone
