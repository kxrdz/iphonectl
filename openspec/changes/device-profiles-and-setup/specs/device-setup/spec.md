# Spec Delta

## Purpose

Lets any user control their own iPhone, and switch between several phones,
without changing code: it identifies the connected phone, keeps a calibrated
profile per phone, and guides setup and calibration.

## ADDED Requirements

### Requirement: Connected phone is identified
When a phone starts mirroring, the system SHALL record its display name, model
identifier and AirPlay deviceID from the mirror server's connection message in
a runtime state file. The mirror's own output SHALL still be shown unchanged.

#### Scenario: Phone starts mirroring
- **WHEN** the mirror prints `connection request from My iPhone (iPhone16,1) with deviceID = 02:00:00:AA:BB:CC`
- **THEN** the client state file holds name `My iPhone`, model `iPhone16,1` and deviceID `02:00:00:AA:BB:CC`
- **AND** the line is still printed on the mirror's output

#### Scenario: Unrecognised mirror output
- **WHEN** the mirror prints a connection message in a format the system does not recognise
- **THEN** the mirror keeps running and the client state file is not changed

### Requirement: Model table
The system SHALL ship a table that maps iPhone model identifiers to a model name
and portrait screen size in points. No other part of the system SHALL assume a
particular model or screen size.

#### Scenario: Known model
- **WHEN** the model identifier is `iPhone16,1`
- **THEN** the model is iPhone 15 Pro with a screen of 393x852 points

#### Scenario: Unknown model
- **WHEN** the model identifier is not in the table
- **THEN** setup asks for the screen size in points (or accepts it as an option) and stores it in the profile

### Requirement: One profile per phone
The system SHALL keep one device profile per phone, keyed by its deviceID. A
profile SHALL hold the phone's display name, model, screen size and its
calibrated values (mouse scale, long-move gain and pointer size). Profiles
SHALL live in the user's configuration directory, never in the repository.

#### Scenario: Second phone
- **WHEN** a phone with a new deviceID connects
- **THEN** a new profile is created with the model's screen size and default calibration values
- **AND** the existing profiles are unchanged

#### Scenario: Learned values go to the active phone
- **WHEN** the pointer size or the gain is learned while a phone is active
- **THEN** the new value is stored in that phone's profile only

### Requirement: Automatic switching
The daemon SHALL use the profile of the phone that is mirroring. When a
different phone starts mirroring, the daemon SHALL switch to its profile from
the next request on and forget the remembered pointer position. Without a
known client it SHALL use the profile that was active last.

#### Scenario: Owner switches phones
- **WHEN** phone A is active and phone B starts mirroring
- **THEN** the next tap uses B's screen size and calibration
- **AND** the pointer is searched before the first move on B

#### Scenario: Daemon starts without a mirror
- **WHEN** the daemon starts, no client is recorded, and phone A was active last
- **THEN** A's profile is used

#### Scenario: No profile at all
- **WHEN** no client is recorded, no profile exists and the config file holds no per-phone values to migrate
- **THEN** pointer and screen requests fail with an error that says to start mirroring and run `iphonectl setup`

### Requirement: Manual device control
The `iphonectl device` command SHALL list profiles (marking the active and the
connected one), show one profile, make a profile active by name or deviceID,
and delete a profile.

#### Scenario: Use a profile by name
- **WHEN** `iphonectl device use "My iPhone"` runs
- **THEN** that profile is active from the next request on

#### Scenario: Mirroring phone differs from the chosen profile
- **WHEN** a profile is chosen manually while another phone is mirroring
- **THEN** status and doctor warn that the active profile is not the mirroring phone

### Requirement: Guided setup
`iphonectl setup` SHALL identify the mirroring phone, create or update its
profile, check what it can observe (frames arrive, the frame aspect matches the
model's screen size, the ESP32 is connected), print the iPhone settings it
cannot observe, then calibrate. Each failed check SHALL print a fix.

#### Scenario: Mirror not running
- **WHEN** setup runs and no frames arrive
- **THEN** it stops and says to start the mirror and turn on Screen Mirroring on the iPhone

#### Scenario: Wrong screen size
- **WHEN** the frame aspect differs from the profile's screen size by more than 2 %
- **THEN** setup stops and reports both aspects and how to correct the screen size

#### Scenario: Settings checklist
- **WHEN** setup reaches the checklist
- **THEN** it lists pointer colour Red, contrast on, auto-hide off, pointer animations off, Dwell off, Display Zoom Standard and US keyboard

### Requirement: Move-only calibration
Calibration SHALL only move the pointer: it SHALL NOT click, tap, scroll or
type. It SHALL measure the mouse scale per axis from short moves, the long-move
gain per axis and the pointer size, store them in the profile, and finish with
a benchmark that reports pass or fail against the tolerance.

#### Scenario: Calibrating a simulated phone
- **WHEN** calibration runs on a simulated phone whose true scale is 1.6 / 1.5 counts per point and whose pointer is 80 points wide
- **THEN** the stored scale is within 5 % of 1.6 / 1.5 and the pointer size within 10 % of 80
- **AND** the final benchmark passes
- **AND** no click, scroll or key is sent

#### Scenario: Re-calibration
- **WHEN** `iphonectl setup` runs for a phone that already has a profile
- **THEN** the profile's calibration values are replaced by the new measurement and its name and screen size are kept unless changed

### Requirement: Pointer must be visible
Before calibrating, setup SHALL move the pointer and check that a red pointer
moves in the mirror. If not, it SHALL stop and name the likely causes: the
ESP32 is paired with a different phone than the one mirroring, AssistiveTouch
is off, or the pointer colour is not Red.

#### Scenario: ESP32 paired with another phone
- **WHEN** the mirroring phone shows no pointer movement after the test moves
- **THEN** setup stops with the message listing the causes, including the ESP32 being paired with a different phone
- **AND** the profile's calibration values are unchanged

### Requirement: Existing settings are migrated
When the configuration file still holds per-phone values from before profiles
existed, the system SHALL move them into the profile of the first phone that is
identified, and remove them from the configuration file.

#### Scenario: Owner upgrades
- **WHEN** the config file holds `scale_x 1.4`, `gain_x 1.192` and `pointer_d 74.4`, and the iPhone 15 Pro connects for the first time after the upgrade
- **THEN** its new profile holds those values
- **AND** the config file no longer holds them
- **AND** pointing works without running setup
