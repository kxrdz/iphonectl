# Design

## Context

Hardware and constraints are unchanged from the prototype: iPhone 15 Pro
(portrait, 393×852 pt) mirrored with UxPlay; ESP32 DevKit as BLE HID mouse and
keyboard on `/dev/ttyUSB0`; AssistiveTouch pointer, colour Red, about 60 pt wide.
Mouse movement is relative and iOS accelerates it. No Mac, no Apple ID, no
WebDriverAgent. Opening the serial port resets the ESP32.

Where the prototype's tap time went (1–4 s):
- Python start plus numpy and Pillow import in every CLI call: ~0.3 s.
- Fixed settle of 0.35 s per frame wait, plus up to 0.1 s frame granularity
  (10 fps), and `videorate` can hold the newest frame back until the next one.
- One or more wiggles per tap (each = 2 moves of ~0.18 s + 2 frame waits).

## Goals / Non-Goals

**Goals:**
- Typical tap under 1 s, accuracy unchanged (±8 pt tolerance).
- Thin clients, all state in the daemon.
- Tests that run without hardware; lint and type checks.
- One place (OpenSpec specs) that says what the system does.

**Non-Goals:**
- Landscape, other iPhone models without config changes, non-ASCII typing.
- Rewriting in another language: the time is spent waiting for Bluetooth and
  AirPlay, not computing (measured: detection < 20 ms per frame).

## Decisions

**Python package, uv, src layout.** Keeps the proven detection code, numpy and
Tk. ruff (lint + format), mypy, pytest. Rust or Go would not reduce the waits.

**Daemon owns serial + frames + tracker; JSON lines over a unix socket.**
Request `{"op": "tap", "x": 1, "y": 2}` → `{"ok": true, "result": {...}}` or
`{"ok": false, "error": "..."}`. One lock serialises whole actions. The client
module imports only the standard library, so CLI calls start fast.
Alternative: keep the tracker in the client (prototype). Rejected: re-imports
numpy per call and needs a pointer cache file.

**Frame watcher thread.** Polls the frame file's mtime every 5 ms, stores the
raw bytes with arrival time, decodes lazily and caches the decoded points image.
Waiting for a frame is a condition-variable wait, not file polling in the action.

**Adaptive frame wait.** `wait_settled(t)`: return the newest frame once
`now ≥ t + latency_floor` and no frame arrived for `quiet`, or at `t + max_wait`.
Defaults: floor 0.15 s, quiet 0.10 s, max 1.2 s. Tuned with `iphonectl bench`.

**Single-frame pointer measurement.** In the settled frame, take red pixels in a
window around the expected position, label connected areas, merge areas near
each other into clusters, and accept exactly one cluster whose bounding box is
0.6–1.4× the learned pointer diameter and whose pixels changed against the frame
before the move (at least 30 %). Otherwise fall back to the wiggle. The pointer
diameter is learned from wiggle measurements (EMA), default 60 pt.

**Connected components with scipy.ndimage.label** instead of a Python flood
fill (about 100× faster on large masks).

**UxPlay pipeline without videorate.** `queue ! tee name=t ! queue leaky=downstream
max-size-buffers=2 ! jpegenc quality=85 ! multifilesink …`. The iPhone sends only
changed frames, capped at 30 fps by `-fps 30`, so encoding cost stays small.

**MCP server without SDK.** A small JSON-RPC 2.0 stdio loop (initialize,
tools/list, tools/call, ping) avoids a large dependency.

**Firmware 2.0, protocol compatible.** Adds `VERSION`, clears buttons and keys
on disconnect. The host treats `ERR` on `VERSION` as "unknown".

**Same config file as the prototype**, so learned scale and gain values carry
over. New socket name so old and new daemons cannot be mixed up.

## Risks / Trade-offs

- Single-frame detection could accept a wrong red ring → mitigated by the
  "pixels changed" rule, the size window, the search window and the uniqueness
  rule; anything ambiguous falls back to the wiggle.
- A too small latency floor could measure a frame from before the move → the
  closed loop corrects on the next iteration; `bench` exposes it and the floor
  is configurable.
- Writing every frame costs CPU while video plays (≤ 30 JPEG encodes per second).
- Hardware behaviour (gains, latency) cannot be tested in CI; tests use
  synthetic frames and a fake ESP32.
