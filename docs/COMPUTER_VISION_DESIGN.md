# Computer Vision Input Design (CV Edition)

Status: implemented and automated-verified on Windows (2026-12-04). One manual
human-gesture acceptance run remains; see `CV_INTEGRATION_REPORT.md`.

This document describes how the Monkey Sling CV edition turns a webcam hand
gesture into the existing slingshot pipeline. It covers process boundaries, the
Python recognition core, the versioned localhost protocol, the browser input
adapter, gameplay mapping, lifecycle safety, and known limitations.

## 1. Goals and non-goals

Goals:

- Drive the existing `SlingshotController` with a hand gesture without
  duplicating draw, launch, ammo, reload, or physics logic.
- Keep the game fully playable with pointer input; gesture control is an
  optional mode.
- Keep all camera processing local. No video frame is sent to the browser or
  any network service; only small numeric state messages cross the loopback
  socket.
- Make the recognizer testable without a camera and the browser adapter
  testable without the recognizer.
- Fail safe: any loss of tracking, focus, camera, connection, level, or mode
  cancels a draw and can never launch an unintended shot.

Non-goals:

- Custom model training, multi-hand tracking, skeletal animation, or depth
  sensing.
- Sending video over the WebSocket or rendering the camera feed in the game UI.
- Network play, remote camera access, or exposing the service beyond loopback.
- Replacing pointer input or changing the game's physics/tuning.

## 2. Runtime architecture

```text
Webcam (640x480, mirrored)
   │ frames
   ▼
VisionWorker  ──────────────  background thread, owns camera + MediaPipe
   │ GestureSnapshot
   ▼
GestureProcessor  ─────────  pure state machine + calibration math
   │ snapshot/events
   ▼
GestureService  ───────────  asyncio WebSocket server, protocol v1
   │ JSON @ 20 Hz + events
   ▼  ws://127.0.0.1:8765
GestureInputClient  ───────  handshake, validation, sequence, reconnect
   │ typed messages
   ▼
GestureInputAdapter  ──────  owns one gesture draw, suppresses unsafe releases
   │ begin/update/release/cancel
   ▼
SlingshotController  ──────  existing draw constraints, launch, ammo, reload
   │ launch velocity + LevelState
   ▼
Existing Rapier physics, scoring, and level session
```

`InputModeManager` selects `pointer` or `gesture`; `InputModePanel` shows the
mode, connection, phase, hand, power, steering, calibration hint, and errors.
`GameApp` wires the pieces and owns mode/lifecycle side effects. Camera and
level systems are untouched by CV code; a camera change cancels a draw rather
than moving the camera from gesture data.

The Python service never imports or opens the game. The browser never opens the
camera and never parses images. The only contract is protocol v1.

## 3. Python modules

| File | Responsibility |
|---|---|
| `config.py` | Frozen `GestureConfig` defaults, landmark constants, allowed origins, model path/URL. |
| `gesture_core.py` | Pure recognition state machine, calibration, power/steering math, snapshots/events, legacy event log. No camera or I/O. |
| `vision.py` | Lazy MediaPipe/OpenCV adapter: build recognizer, open camera, mirror frames, VIDEO timestamps, extract detection. Typed `VisionUnavailableError`/`CameraUnavailableError`. |
| `gesture_service.py` | `VisionWorker` thread + `GestureService` WebSocket server, origin/client checks, broadcast loop, CLI. |
| `protocol.py` | Protocol v1 message builders, JSON encoding, inbound command parser, sanitisation. |
| `download_model.py` | Atomic model download (`.part` → rename), content-length check, SHA-256 display/optional verification. |
| `gesture_test.py` | Optional live lab/preview built on `gesture_core` and `vision`; `--selftest` runs the unittest discovery without a camera. |
| `tests/` | Deterministic stdlib `unittest` suites for core, protocol, and service. |

The lab is a diagnostic tool only; the game uses `gesture_service.py`.

## 4. Browser modules

| File | Responsibility |
|---|---|
| `src/input/gestureProtocol.ts` | Types, constants, strict parser, reset serialisation. |
| `src/input/GestureInputClient.ts` | One WebSocket: handshake, sequence, timeouts, reconnect, status/error callbacks, reset. |
| `src/input/GestureInputAdapter.ts` | Converts validated messages into begin/update/release/cancel calls with safety suppression. |
| `src/input/gestureMapping.ts` | Normalised power/steering → slingshot draw offset (world units). |
| `src/input/InputModeManager.ts` | Observable `pointer`/`gesture` mode. |
| `src/ui/InputModePanel.ts` | Mode buttons, connection dot, telemetry, calibration hint, recalibrate, error. |
| `src/gameplay/SlingshotController.ts` | External-input API layered on the existing pointer/fire path. |
| `src/app/GameApp.ts` | Wiring and lifecycle cancellation points. |

## 5. Recognition pipeline

- Camera frames are read at the device rate (target 640×480), mirrored
  horizontally, and passed to MediaPipe Tasks Gesture Recognizer in VIDEO mode
  with monotonic timestamps. Mirrored coordinates are used consistently for
  everything downstream, so the visual preview matches the measured data.
- Classification uses only `Open_Palm` and `Closed_Fist`. Other categories do
  not advance the state machine.
- Confidence defaults: detection/presence/tracking 0.6; score threshold 0.65.
  A stable gesture requires 4 of the last 5 matching frames.
- **Palm center** uses landmarks `(0, 5, 9, 13, 17)` only, not all 21. This keeps
  aim stable when fingers extend for release; the full-landmark mean jumps.
- **Palm span** is the pixel distance between landmarks 5 and 17. Shrink of this
  span relative to the fist-engage baseline is the power proxy. It is an
  appearance estimate, not depth.
- Center and span are smoothed with EMA α = 0.25. Power uses the smoothed span;
  release uses the **peak power of the pull** plus the **latest steering**, so
  opening the hand cannot erase the shot strength or snap the aim.
- Tracking loss for 0.20 s, entering the outer 3 % frame border, or a reset
  cancels the pull. After any cancellation, a stable open palm must be shown
  again before a new fist can start a pull.

## 6. Gesture state machine

| State | Meaning | Exit |
|---|---|---|
| `WAIT_FOR_OPEN_PALM` | Startup and recovery. A fist here cannot begin a pull. | Stable open palm, centered → `IDLE` |
| `IDLE` | Ready, power 0. | Stable closed fist → `PULLING` (captures anchor + baseline span) |
| `PULLING` | Fist held; pull sets power, sideways offset sets steering. | 3 consecutive valid open-palm frames → release check; loss/edge/reset → `CANCEL` |
| `RELEASE` | 1 s display of the emitted values. | → `IDLE` (a new pull needs a fresh stable fist) |

Release rules:

- A release is emitted at most once per pull.
- If peak power is below `min_release_power = 0.20`, the pull returns to `IDLE`
  without an event. 0.20 maps to a 0.48 m draw, which clears the game's
  `minDraw` of 0.45 m.
- Only a release can become a shot. Cancellation never emits a release.

## 7. Calibration math

With `initial_span` captured when the fist engages:

```text
shrink      = 1 - current_span / initial_span
power       = clamp((shrink - 0.04) / (0.25 - 0.04), 0, 1)       # EMA smoothed
dx_norm     = (palm_x - anchor_x) / initial_span
steering_x  = 0 inside deadzone 0.12; otherwise clamp(dx_norm / 0.9, -1, 1)
```

- Neutral steering is `0` at the anchor. Left of the anchor is negative (aim
  left), right is positive (aim right). The original lab's default rightward
  aim was intentionally removed because the game needs a neutral centre.
- Baseline spans outside 40–500 px are rejected rather than divided by;
  calibration reports a message instead of producing garbage.
- Vertical aim is disabled by default. `steeringY` exists in protocol v1 but
  is 0 unless explicitly enabled in Python; the game maps it only if non-zero.

## 8. Mapping to the slingshot

`mapGestureToOffset()` converts service output into the same draw volume the
pointer uses:

```text
back = clamp(power, 0, 1) * 2.4              # maxDraw
x    = -back                                  # +X is the firing direction
z    = clamp(steeringX, -1, 1) * 0.5          # maxLateral
y    = steeringY >= 0
       ? -steeringY * 0.95                    # pull down => aim up
       : -steeringY * 0.70                    # down limit is smaller
```

The controller then applies the existing clamps (back 0–2.4, vertical
−0.95..0.7, lateral ±0.5, 55° pitch / 18° yaw cone, `maxDraw` magnitude). The
same `drawRatio` drives speed (10–40 m/s) and the trajectory preview. Gesture
mode therefore shares the exact launch path, ammo consumption, reload, HUD
power meter, and physics with pointer mode.

## 9. Safety invariants

Three independent gates must agree before a gesture shot can happen:

1. **Python** emits `release` only after a valid open-palm confirmation,
   peak power ≥ 0.20, and only once per pull.
2. **Browser adapter** forwards `release` only while it owns an active draw that
   began from a `PULLING` state. A cancel, disconnect, mode/camera/level change,
   blur, or hidden tab sets a suppression latch; only a non-`PULLING` state
   clears it.
3. **Slingshot controller** still checks external mode, `canAim`, ammo, draw
   distance, level status, and camera transition. A gesture release calls
   `endAim(true)`, so there is no separate firing path.

Consequences:

- A lost hand, a stale release after cancel, or a state frame alone can never
  launch.
- Switching input mode, camera, or level cancels the draw without spending ammo.
- The service requests a recognizer reset whenever the last browser disconnects,
  so the camera thread cannot keep a stale pull alive.

## 10. Protocol v1

Transport: a single WebSocket at `ws://127.0.0.1:8765`, JSON text frames,
compression disabled, one browser client at a time. The server sends `hello`
immediately after accept, then `state` at 20 Hz. `release`/`cancel`/`status`
events are sent before the next state frame. `seq` starts at 1 per session and
increases monotonically.

### Server → browser

| Type | Fields |
|---|---|
| `hello` | `version`, `type`, `service` (`monkey-sling-gesture`), `cameraIndex`, `mirrored` |
| `state` | `seq`, `phase`, `handPresent`, `gesture`, `confidence`, `power`, `steeringX`, `steeringY`, `calibrated`, `baselineSpan`, `centered`, `calibrationMessage` |
| `release` | `seq`, `power`, `steeringX`, `steeringY` |
| `cancel` | `seq`, `reason` |
| `status` | `seq`, `level` (`info`/`error`), `message` |

All messages carry `version: 1` and `type`. Numeric fields are finite and
range-checked by the browser (`confidence/power` 0–1, steering −1–1,
`baselineSpan` positive or null). Non-finite values are sanitised in Python
before sending.

### Browser → server

Only `{"version":1,"type":"reset"}` is accepted. It has no arguments. Anything
else (oversized frame, invalid UTF-8/JSON, wrong version, unknown command)
closes the connection with policy violation **1008**. A second client replaces
the first with **1013** (try again later). Inbound frames are limited to 4096
bytes; the browser rejects outbound frames over 16,384 characters.

### Handshake, sequence, and reconnect

- The browser marks itself connected only after a valid `hello` with the
  expected service name; a 4 s handshake timeout closes and retries.
- A missing hello, duplicate hello (non-fatal), state before hello (fatal),
  binary frame (fatal), malformed frame (fatal), unsupported version (fatal), or
  wrong service name (fatal) is reported to the panel. Fatal protocol errors
  stop automatic reconnects and detach the socket; toggling the mode retries.
- Stale/duplicate `seq` values are ignored as non-fatal errors.
- Unexpected close while gesture mode is wanted triggers a reconnect after
  2 s; every reconnect expects a fresh hello and resets the sequence baseline.

### Origin and network policy

The service binds loopback and refuses non-loopback hosts. Default allowed
origins are Vite dev/preview on `127.0.0.1`/`localhost` ports 5173 and 4173;
`MONKEY_SLING_CV_ORIGINS` (comma-separated) replaces them. A disallowed origin
is closed with **1008**. No authentication token exists because the service is
loopback-only and accepts only `reset`; this is a local developer tool, not a
network service.

## 11. Lifecycle cancellation matrix

| Event | Adapter | Client | Controller |
|---|---|---|---|
| Pointer mode selected | `cancelActive()` | `disconnect()` | external input off, cancels gesture aim |
| Gesture mode selected | stays idle | `connect()` | external input on; a stale pointer draw ends |
| Camera button | `cancelActive()` | `sendReset()` | `cancelAim()` |
| Level load / restart / next | `cancelActive()` | `sendReset()` | old slingshot disposed |
| Victory / defeat / resolving | `cancelActive()` | `sendReset()` | `cancelAim()` |
| Recalibrate | `cancelActive()` | `sendReset()` | gesture aim cancelled |
| Window blur | `cancelActive()` | `sendReset()` | gesture aim cancelled |
| Tab hidden | `cancelActive()` | `sendReset()` | gesture aim cancelled |
| Client status ≠ connected | `cancelActive()` | reconnect logic | next begin refused or cancelled |
| Last browser disconnects | – | – | Python worker reset |

## 12. UI and calibration UX

`InputModePanel` is a compact glass panel matching the HUD:

- **Mouse / Touch** and **Hand Gesture** mode buttons with `aria-pressed`.
- Connection dot and label: Off, Connecting…, Connected, Not running,
  Connection error, Protocol error. After hello it shows `Camera N · live`.
- Phase (Waiting/Ready/Pulling/Released, plus "(paused)" when suppressed), hand
  and confidence, power meter, steering bar (Left/Centre/Right), calibration
  hint, Recalibrate (enabled only in gesture mode while connected), and an error
  line.
- Server strings are written with `textContent`; the panel uses static HTML and
  no user-derived markup.
- Pointer mode hides telemetry, meter, aim, recalibrate, and errors.

Calibration is simply showing an open palm and then a fist; the baseline span
is captured at fist engage. Recalibrate cancels the current pull and resets the
recognizer state. A failed baseline reports a hint and refuses the pull.

## 13. Performance and resource behaviour

- Camera and MediaPipe run on one worker thread; the asyncio server only
  serialises snapshots at 20 Hz. No image data crosses the protocol.
- The browser parses at most 20 state frames/s and does no per-frame work in the
  game loop; telemetry updates are DOM text/style writes.
- The worker closes the camera and recognizer on stop, bounds consecutive read
  failures, and exits with an error instead of spinning.
- The client clears timers on disconnect/dispose; the adapter and panel clear
  listeners; GameApp nulls and disposes every CV object in `stop()`.
- Gesture state never feeds the fixed-step physics update; it only moves the
  same pouch offset pointer input moves.

## 14. Privacy and security

- Frames stay in the Python process. Only hand landmarks and derived scalars
  are processed; no images are stored or transmitted.
- The service is loopback-only and origin-checked, accepts only `reset`, caps
  frame size, and disables compression.
- The browser validates every field before use and uses a fatal-error path for
  anything structurally wrong, preventing malformed data from reaching gameplay.
- Model binaries are gitignored; the downloader supports SHA-256 verification
  (the shipped model is reported with its hash).

## 15. Limitations and extension points

Known limitations:

- Palm-span power is orientation-sensitive and must be calibrated per user,
  camera distance, and lighting.
- One hand, one user, one browser client. No identity or anti-spoofing.
- Actual human-gesture launch has not yet been performed in the automated
  validation; the deterministic scripted stream and the real camera stream were
  verified separately (see the integration report).
- Only Windows + Chrome headless was exercised. macOS/Linux and other browsers
  are expected to work but are untested.
- Vertical aim is implemented in the protocol/mapping but disabled in the
  recognizer.

Extension points:

- Enable vertical steering in `GestureConfig` and verify the game's pitch cone.
- Add new protocol messages only by bumping `PROTOCOL_VERSION` on both sides.
- Add a different recognizer behind `vision.py` without touching the state
  machine or protocol.
- Replace the pointer/gesture selector with additional input sources via
  `InputModeManager`.
