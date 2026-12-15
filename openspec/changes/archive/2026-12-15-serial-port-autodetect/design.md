# Design

## Context
Device numbers (`ttyUSBn`) change on reconnect; `/dev/serial/by-id/` links do not.

## Goals / Non-Goals
**Goals:** survive renumbering without config edits. **Non-Goals:** several ESP32s at once.

## Decisions
Prefer by-id links whose name matches a known USB-serial chip (CP210x, CH340/CH9102,
FTDI), then any by-id link, then the first `ttyUSB*`. Resolve at every open.

## Risks / Trade-offs
Another USB-serial adapter plugged in could be picked first → set `port` explicitly.
