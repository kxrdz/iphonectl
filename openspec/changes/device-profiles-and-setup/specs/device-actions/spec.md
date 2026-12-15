# Spec Delta

## MODIFIED Requirements

### Requirement: Coordinates
All action coordinates SHALL be iPhone points with the origin at the top left in
portrait, within the active phone's screen size from its device profile (for
example 393×852 for the iPhone 15 Pro).

#### Scenario: Screen centre
- **WHEN** the active phone is 393x852 points and a tap at (196, 426) is requested
- **THEN** the pointer goes to the centre of the screen

#### Scenario: Screen centre of another phone
- **WHEN** the active phone is 402x874 points and a tap at (201, 437) is requested
- **THEN** the pointer goes to the centre of that phone's screen
