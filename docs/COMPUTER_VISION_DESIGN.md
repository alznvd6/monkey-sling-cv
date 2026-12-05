# Computer Vision Input Design (CV Edition)

Status: CV-3 full-range three-axis control and live camera preview implemented
and automated-verified on Windows (2026-12-05). Live human acceptance and
real-profile calibration are still outstanding; see
`CV_INTEGRATION_REPORT.md`.

This document describes how the Monkey Sling CV edition turns a webcam hand
gesture into an exact 3D slingshot shot. It covers process boundaries, the
Python recognition core, relative-depth estimation, guided calibration, the
versioned localhost protocol, the browser adapter, gameplay mapping, lifecycle
safety, diagnostics, and known limitations.

## 1. Goals and non-goals

Goals:

- Three independent hand axes:
  - **Depth → power**: a closed fist **anywhere in the frame** engages the ball;
    moving the fist **farther from the webcam** increases power. The calibrated
    maximum distance is 100 %.
  - **Vertical pull → pitch**: the aim is inverse to the pull. Pulling the fist
    **down** raises the arc; pulling it **up** flattens it through horizontal
    to a slight downward angle.
    The arc is rendered and simulated by Rapier.
  - **Lateral pull → yaw**: pulling **left** aims **right** and pulling
    **right** aims **left**, centred is neutral — a real slingshot launches
    opposite the pull. The image is mirrored exactly once, in `vision.py`; the
    inverse sign must not be flipped again in the browser or the overlay.
- Drive the existing `SlingshotController` with one shared launch path. There is
  no second physics or firing system.
- Keep the game fully playable with pointer input; gesture control remains an
  optional mode.
- Keep all camera processing local. Only small numeric state messages cross the
  loopback socket.
- Make the recognizer testable without a camera and the browser adapter
  testable without the recognizer.
- Fail safe: any loss of tracking, focus, camera, connection, level, or mode
  cancels a draw and can never launch an unintended shot.

Non-goals:

- Absolute metric depth, depth sensors, custom model training, multi-hand
  tracking, or skeletal animation.
- Sending video over the control WebSocket (the preview is a separate loopback
  MJPEG endpoint; only derived numbers and landmarks stay local).
- Network play, remote camera access, or exposing the service beyond loopback.
- Replacing pointer input or changing level data, scoring, or physics tuning.

## 2. Runtime architecture

```text
Webcam (1280x720 MJPG requested, achieved values read back, mirrored)
   │ frames
   ├──────────────────────► Preview (MJPEG 127.0.0.1:8766, annotated)
   ▼
VisionWorker  ──────────────  background thread, owns camera + MediaPipe
   │ gesture, score, landmarks
   ▼
GestureProcessor  ─────────  pure state machine + calibrated 3-axis math
   │ snapshot/events
   ▼
GestureService  ───────────  asyncio WebSocket server, protocol v1,
   │                         calibration persistence
   │ JSON @ 30 Hz + events
   ▼  ws://127.0.0.1:8765
GestureInputClient  ───────  handshake, validation, sequence, reconnect
   │ typed messages
   ▼
GestureInputAdapter  ──────  owns one gesture draw, suppresses unsafe releases
   │ begin/update/release/cancel
   ▼
SlingshotController  ──────  existing draw constraints, launch, ammo, reload
   │ explicit direction + speed
   ▼
Rapier projectile, trajectory preview, scoring, level session
```

`InputModeManager` selects `pointer` or `gesture`; `InputModePanel` shows the
mode, connection, phase, hand, power, pitch/yaw, calibration status, and errors.
`GameApp` wires the pieces and owns mode/lifecycle side effects. Camera and
level systems are untouched by CV code; a camera change cancels a draw rather
than moving the camera from gesture data.

The Python service never imports or opens the game. The browser never opens the
camera and never parses images. The only contract is protocol v1.

## 3. Axis semantics

| Axis | Hand outcome | Normalised output | Game result |
|---|---|---|---|
| Depth | Fist moves **away** from camera | `power` 0..1 | Launch speed; drawn distance |
| Vertical | Hand low / high | `steeringY` −1..+1 | Pitch −8°..+32° elevation (neutral 16°) |
| Lateral | Hand left / right | `steeringX` +1 / −1 | Yaw toward +Z (right) / −Z (left) |

All three are independent:

- Power depends only on apparent palm shrink, never on pitch/yaw.
- Pitch and yaw are measured relative to the engage anchor and normalised by the
  **engage-time baseline scale**, not the live scale. Moving the hand closer or
  farther therefore cannot change the angular sensitivity.
- Hand rotation changes some palm chords; the robust median scale (Section 4)
  limits false power.
- Speed depends only on power. Pitch/yaw never change speed.
- Depth never changes the aim direction; vertical/lateral never change power.

## 4. Relative depth, not metres

MediaPipe landmark `z` is a weak, model-relative signal and is not treated as
camera-space depth. Instead the pipeline uses relative apparent size:

- `palm_scale_px` measures seven aspect-corrected palm chords between landmark
  pairs (`PALM_SCALE_PAIRS`) and takes the **median**. A hand rotated about the
  viewing axis foreshortens some chords but not all, so the median is far more
  stable than the single index–pinky span.
- The scale is smoothed with an EMA; the first pull frame resets the span so
  there is no stale open-palm lag.
- At fist engage the processor stores `baseline_scale`. Every subsequent ratio
  is relative to that value.
- `ratio = smoothed_scale / baseline_scale`. Moving away shrinks the apparent
  palm, lowers the ratio, and raises power.
- Baseline spans outside 25–420 px are rejected with a message instead of
  producing garbage.
- Calibration records `depth_min_ratio`, the smallest scale ratio the user
  reaches. Power is normalised so that this ratio is 100 %.

This is a per-user, per-camera relative estimate. It is never described or used
as an absolute distance.

## 5. Guided calibration

A personal profile stores dimensionless ranges, not pixels or metres:

```json
{
  "version": 2,
  "depth_min_ratio": 0.62,
  "vertical_low": -0.20,
  "vertical_high": 0.22,
  "lateral_left": -0.26,
  "lateral_right": 0.26,
  "measured": true,
  "saved_at": "..."
}
```

Workflow (one PULLING phase, no shots):

1. Press **Calibrate 3-axis** in the panel (or `C` in the lab). Any active pull
   is cancelled.
2. Close a fist anywhere (an open palm is optional). Calibration begins at
   engage.
3. `NEUTRAL` (1.2 s): hold a comfortable neutral fist.
4. `DEPTH` (3 s): move the fist away from the camera to maximum comfortable
   draw.
5. `VERTICAL` (3 s): move the fist down low, then up high.
6. `LATERAL` (3 s): move the fist left, then right.
7. Completion emits exactly one `CANCEL` with reason `calibration complete`,
   never a `RELEASE`. The profile is saved and applied immediately.

Rules:

- Each axis falls back to its default if its measured range is invalid, so a
  failed axis does not discard the others.
- Opening the hand for several confirmation frames aborts calibration with a
  `CANCEL`; `reset` also cancels it.
- Calibration drives the same mapping, so the captured ranges are exactly the
  travel the player can use during play.
- The profile is written atomically (temporary file + `os.replace`) to
  `tools/gesture_control/calibration.json`. That path is gitignored, together
  with `calibration.local.json`; personal calibration data must never be
  committed.
- A missing or corrupt profile silently loads defaults and the service reports
  it.

Profile v2 stores every axis in **normalised frame fractions** (depth ratio
0.62, vertical −0.20..+0.22, lateral ±0.26). Version-1 profiles used hand-width
units and are rejected: their ranges saturated the aim after roughly 8 % of the
frame, which is the defect this version replaces.

## 6. Python modules

| File | Responsibility |
|---|---|
| `config.py` | Frozen `GestureConfig`, landmark/chord constants, axis tuning (`CV_CONTROL_CONFIG`), origins, model/calibration paths. |
| `gesture_core.py` | Pure state machine, frame-fraction axis math, One Euro smoothing, snapshots/events, performance recording. No camera or I/O. |
| `hand_shape.py` | Landmark-geometry OPEN/FIST/PARTIAL/UNKNOWN classifier and fusion with the model label. |
| `filtering.py` | One Euro filter and EMA helpers (pure maths). |
| `preview.py` | Loopback MJPEG server plus the annotated camera overlay (landmarks, box, gesture, coords, depth, aim, power, state). |
| `calibration.py` | Profile model/validation, atomic load/save, timed guided session, per-axis fallback. |
| `vision.py` | Lazy MediaPipe/OpenCV adapter: recognizer, explicit 720p/MJPG camera setup with read-back, mirroring, VIDEO timestamps, detection extraction. |
| `gesture_service.py` | `VisionWorker` thread + WebSocket server, profile load/save, calibrate/reset commands, timing, origin/client checks. |
| `protocol.py` | Protocol v1 builders, sanitisation, inbound `reset`/`calibrate` parser. |
| `gesture_test.py` | Live diagnostic lab with the shared core; `C` calibrates, `--selftest` runs the suite. |
| `tests/` | Deterministic `unittest` coverage for core, calibration, protocol, and service. |

## 7. Browser modules

| File | Responsibility |
|---|---|
| `src/input/gestureProtocol.ts` | Types, constants, strict parser, reset/calibrate commands. |
| `src/input/GestureInputClient.ts` | One WebSocket: handshake, sequence, timeout, reconnect, reset/calibrate. |
| `src/input/GestureInputAdapter.ts` | begin/update/release/cancel gating and telemetry. |
| `src/input/gestureMapping.ts` | Power/pitch/yaw → exact 3D direction, speed, velocity, pouch offset. |
| `src/gameplay/CVAimConfig.ts` | Pitch −8…+32° (neutral 16°), yaw ±22° limits shared by mapping and UI. |
| `src/input/InputModeManager.ts` | Observable `pointer`/`gesture` mode. |
| `src/ui/InputModePanel.ts` | Mode, connection, live MJPEG preview, gesture/state badge, coordinates/depth, power/pitch/yaw, calibration, debug. |
| `src/gameplay/SlingshotController.ts` | External-input API; gesture launch uses the explicit aim velocity. |
| `src/gameplay/TrajectoryPreview.ts` | Existing 3D sampler: same start, velocity, gravity, and dt. |
| `src/app/GameApp.ts` | Wiring, calibration command, lifecycle cancellation. |

## 8. Recognition and gesture state machine

- Frames are mirrored once, then used consistently for preview and math.
- The MediaPipe label is fused with a landmark classifier (`hand_shape.py`, see
  §8a). Only `Open_Palm` and `Closed_Fist` advance the machine; `Partial_Hand`
  is reported to the UI but is inert.
- A stable gesture requires 5 of the last 7 matching frames.
- **Palm centre** uses `(0, 5, 9, 13, 17)` only, so finger extension does not
  move the aim.
- A closed fist engages **anywhere in the frame**; there is no centred/ROI gate
  and no safe-area abort. Tracking loss for 0.35 s, or a reset, cancels the
  pull. Moving to the very edge clamps the aim and keeps tracking.
- Aim and power are updated only while the fist is held. Opening the hand for
  release freezes the most recent aim and peak power.

| State | Meaning | Exit |
|---|---|---|
| `WAIT_FOR_OPEN_PALM` | Startup/recovery label only | Stable open palm → `IDLE`; stable fist → `PULLING` |
| `IDLE` | Ready, power 0 | Stable closed fist → `PULLING` (captures anchor + baseline) |
| `PULLING` | Fist held; calibrated axes update | 3 open-palm frames → release check; loss/reset → cancel |
| `RELEASE` | 1 s display of the emitted values | → `IDLE` |

Release rules:

- A release is emitted at most once per pull.
- Peak power below `min_release_power = 0.20` returns to `IDLE` with no event.
  That maps to 0.48 m of draw, clearing the game's 0.45 m `minDraw`.
- Only a valid release can become a shot. `CANCEL` is never converted to
  `RELEASE` by the processor, adapter, controller, or service.

## 8a. Gesture classification

`classify_shape` computes, per finger, `straightness = |tip − mcp| /
(|mcp − pip| + |pip − dip| + |dip − tip|)` and the PIP angle, blended
70/30 into a 0..1 score. Fingers ≥ 0.62 are extended, ≤ 0.38 curled. The thumb
adds a straightness/abduction term. Four extended fingers → `Open_Palm`; four
curled → `Closed_Fist`; anything between → `Partial_Hand`; unusable geometry →
`UNKNOWN`. The classifier is scale-, translation- and mirror-invariant.

Fusion rules:

- confident geometry is primary; a missing/low-score model label still works;
- `Partial_Hand` is **sticky** and can never be promoted to open by a
  confident model label (the accidental-release case);
- a very confident model label vetoes only a *moderate* geometry reading
  (hands aimed at the lens);
- collapsed/degenerate landmarks return `UNKNOWN` rather than inventing a
  gesture.

## 9. Axis math

Everything below is a **normalised frame fraction**; nothing depends on pixel
resolution or apparent hand size.

```text
max_shrink    = 1 - profile.depth_min_ratio
power_shrink  = clamp(1 - ratio, 0, 1)          # ratio = scale / engage scale
power_raw     = clamp((power_shrink - power_deadzone) /
                      (max_shrink - power_deadzone), 0, 1)
power         = EMA(power_raw, power_smoothing)

dx     = center_x - anchor_x   # + = hand pulled to the player's right
dy_up  = anchor_y - center_y   # + = hand pulled up

# Inverse slingshot mapping: the aim is the negation of the pull.
# vertical: pull down raises the arc, pull up flattens it; the anchor is
# the middle of the launch arc.
pull_down_t = clamp((-dy_up - dz) / (-vertical_low - dz), 0, 1)
pull_up_t   = clamp(( dy_up - dz) / ( vertical_high - dz), 0, 1)
steeringY   = +pull_down_t  or  -pull_up_t
elevation   = 0.5 + 0.5 * steeringY

# lateral: pull left aims right (+Z), pull right aims left
steeringX = -sign(dx) * clamp((|dx| - dz) /
                  (lateral_left_or_right - dz), 0, 1)
```

Tuning: axis deadzone 0.02 of the frame (~13 px at 640, ~26 px at 1280 — a
real hold-still gate at any resolution), steering EMA 0.35, power EMA 0.45.
Palm centre and palm scale are filtered with a One Euro filter
(`min_cutoff 2.5/1.0`, `beta 0.02/0.10`), which removes jitter when the hand is
still and lag when it moves. Filters reset on reacquisition.

## 10. Mapping to the slingshot

`mapGestureToAim(power, steeringX, steeringY)` is pure and clamped:

```text
pitchDeg = 0 + (steeringY + 1) / 2 * 32
yawDeg   = steeringX * 22
direction = (cos(pitch)cos(yaw), sin(pitch), cos(pitch)sin(yaw))
speed     = 10 + power * 30                             # m/s
velocity  = direction * speed
back      = power * 2.4                                 # maxDraw
offset    = -direction * back                           # visual pouch
```

- World forward is +X, up is +Y, shooter right is +Z.
- Both aim axes are **inverse** to the pull: pulling left/down produces
  `steeringX/steeringY` positive, which yaws toward +Z (the player's right, as
  seen from behind the slingshot in POV) and raises the pitch. The Python sign
  conversion happens once; the browser and overlay must not mirror again.
  The isometric preset looks at the lane from the far corner, so +Z appears
  screen-left there — that presentation quirk is not the gameplay direction.
- The pouch/bands are offset **opposite** the launch direction, so the visual
  draw agrees with the actual shot even at high pitch or yaw.
- On release the controller uses `gestureAim.velocity` directly, not a
  velocity inferred from the projected pouch offset. The shot therefore
  matches the preview exactly.
- The intended draw length `power * maxDraw` (not the 3D offset length) is used
  for the `minDraw` check, so a steep arc cannot shrink the effective draw.
- Firing still calls `endAim(true)` → `fire()`, so ammo, reload, scoring, HUD,
  and Rapier bodies are shared with pointer input.
- `TrajectoryPreview` samples the same start position, launch velocity, gravity,
  and fixed physics timestep, and is updated on every power/pitch/yaw change.

## 11. Safety invariants

Three independent gates must agree before a gesture shot can happen:

1. **Python** emits `release` only after open-palm confirmation, peak power
   ≥ 0.20, and once per pull. Calibration completion and every abort emit
   `CANCEL`.
2. **Browser adapter** forwards `release` only while it owns an active draw
   that began from `PULLING`. Cancel/disconnect/mode/camera/level/blur/hidden
   sets a suppression latch; only a non-`PULLING` frame clears it.
3. **Controller** still checks external mode, `canAim`, ammo, level status, and
   camera transition; the draw must be ≥ 0.45 m. There is no separate firing
   path.

Consequences:

- A lost hand, a stale release after cancel, an empty magazine, a resolving
  level, or a state frame alone can never launch.
- Switching input mode, camera, or level cancels the draw without spending ammo.
- The service resets the recognizer when the last browser disconnects.

## 12. Protocol v1

Transport: one WebSocket at `ws://127.0.0.1:8765`, JSON text, compression
disabled, one browser client. The server sends `hello` on accept and `state` at
30 Hz; `release`/`cancel`/`status` precede the next state frame. `seq` starts at
1 per session.

### Server → browser

| Type | Fields |
|---|---|
| `hello` | `version`, `type`, `service`, `cameraIndex`, `mirrored`, `previewUrl`, `cameraWidth`, `cameraHeight`, `cameraFps` |
| `state` | `seq`, `phase`, `handPresent`, `gesture` (`Open_Palm`/`Closed_Fist`/`Partial_Hand`/null), `confidence`, `power`, `steeringX`, `steeringY`, `calibrated`, `baselineSpan`, `centered`, `calibrationMessage`, `interaction` (`IDLE`/`GRABBED`/`READY_TO_RELEASE`) |
| `release` | `seq`, `power`, `steeringX`, `steeringY` |
| `cancel` | `seq`, `reason` |
| `status` | `seq`, `level` (`info`/`error`), `message` |

Optional `state` diagnostics (older servers may omit them): `calibrating`,
`calibrationStep`, `depthRatio`, `elevation`, `lateral`, `fps`,
`processingMs`, `handX`, `handY`, `fingerExtended`, `shapeConfidence`. The
browser validates optional values when present and applies defaults otherwise.
`previewUrl` must be a loopback `http(s)` URL or null; anything else is a
protocol error, so a spoofed service cannot make the panel load a remote image.

No camera frames cross this socket. The preview is a separate
`multipart/x-mixed-replace` MJPEG stream on `http://127.0.0.1:8766/preview.mjpg`
(`--preview-port`, `0` disables it), so the control path stays numeric and
cheap.

### Browser → server

- `{"version":1,"type":"reset"}` — cancel any pull and reset recognition.
- `{"version":1,"type":"calibrate"}` — start guided calibration (refused by the
  processor if disabled; it cancels any active pull first).

Anything else (oversized frame, invalid UTF-8/JSON, wrong version, unknown
command) closes with **1008**. A second client replaces the first with **1013**.
Inbound frames are capped at 4096 bytes; the browser rejects outbound
structures over 16,384 characters.

### Handshake and reconnect

- The browser is connected only after a valid hello with
  `service === "monkey-sling-gesture"`; a 4 s timeout closes and retries.
- Missing hello, state before hello, binary frames, malformed frames, wrong
  version, and wrong service name are fatal and stop automatic reconnects.
  Duplicate hello and stale/duplicate `seq` are non-fatal.
- Unexpected close while gesture mode is wanted reconnects after 2 s; each
  hello resets the sequence baseline.

### Origin and network policy

Loopback binding only. Default allowed origins are Vite dev/preview on
`127.0.0.1`/`localhost` ports 5173 and 4173; `MONKEY_SLING_CV_ORIGINS`
(comma-separated) replaces them. Disallowed origins receive **1008**. There is
no auth token because the service is a local, loopback-only developer tool.

## 13. Lifecycle cancellation matrix

| Event | Adapter | Client | Controller |
|---|---|---|---|
| Pointer mode selected | `cancelActive()` | `disconnect()` | external input off; cancels gesture aim |
| Gesture mode selected | idle | `connect()` | external input on; stale pointer draw ends |
| Camera button | `cancelActive()` | `sendReset()` | `cancelAim()` |
| Level load/restart/next | `cancelActive()` | `sendReset()` | old slingshot disposed |
| Victory/defeat/resolving | `cancelActive()` | `sendReset()` | `cancelAim()` |
| Recalibrate | `cancelActive()` | `sendReset()` | gesture aim cancelled |
| Calibrate 3-axis | `cancelActive()` | `sendCalibrate()` | cancel; no shot |
| Window blur / tab hidden | `cancelActive()` | `sendReset()` | gesture aim cancelled |
| Status ≠ connected | `cancelActive()` | reconnect logic | next begin refused |
| Last browser disconnect | – | – | Python worker reset |

## 14. UI and diagnostics

`InputModePanel` matches the glass HUD and shows:

- **Mouse / Touch** and **Hand Gesture** mode buttons with `aria-pressed`.
- Connection dot/label (Off, Connecting…, Connected, Not running, connection
  error, protocol error), upgraded to `Camera N · live` after hello.
- A **live camera preview** (the exact mirrored frame the recognizer used,
  with landmarks, hand box, gesture, confidence, normalised x/y, depth, aim
  arrow, power bar, and interaction state drawn by Python). It shows a clear
  placeholder when the camera is unavailable, the hand is absent, or the
  service is older than the preview protocol.
- Phase, hand/gesture/confidence/fingers, tracking x/y/depth, power meter,
  lateral Centre/Left/Right bar, pitch meter, and the server calibration
  prompt.
- Calibration step and progress while calibrating.
- **Calibrate 3-axis** and **Recalibrate** buttons, enabled only in gesture
  mode (Calibrate while connected).
- Error line; server strings are assigned with `textContent`.

`?cvDebug=1` adds a raw debug block (depth ratio, elevation, lateral, FPS,
processing time) outside the normal UI. The Python lab (`gesture_test.py`) shows
the same values, plus pitch/yaw in degrees and the active calibration step;
`C` starts calibration and saves the profile locally.

## 15. Performance

- Camera and MediaPipe run on one worker thread; the asyncio server serialises
  snapshots at 30 Hz. No image data crosses the control protocol.
- Preview frames are annotated and JPEG-encoded **only while a browser is
  watching the MJPEG stream**, at `preview_fps` (15) and `preview_max_width`
  (720), so an unused preview costs one boolean check per frame.
- The service measures recognition-loop FPS and processing milliseconds and
  exposes them as optional state fields for diagnosis; no artificial latency is
  introduced by the browser.
- The browser parses at most 30 control frames/s and only performs DOM
  text/style writes; it does no per-frame image work. The preview is decoded by
  the browser's native image pipeline, not JavaScript.
- The worker closes the camera/recognizer on stop and bounds read failures.
- Gesture state never feeds the fixed-step physics update; it only moves the
  same pouch offset and launch velocity pointer input uses.
- Calibration/smoothing constants live in `CV_CONTROL_CONFIG` (Python) and
  `CVAimConfig` (browser); keep them in sync.

## 16. Verification and limitations

Automated evidence (2026-12-05):

- Python: `unittest` tests pass, including frame-fraction mapping, full-range
  travel, inverse lateral/vertical signs in all four diagonals, monotonic
  depth→power, gesture
  geometry and fusion, One Euro filtering, MJPEG preview, guided calibration
  completion/fallback, profile v2 validation/atomic persistence, protocol
  fields, service commands, and safety.
- TypeScript: 51 Vitest tests pass, including `mapGestureToAim` direction
  signs, speed/aim independence, clamping, protocol optional fields and
  loopback-preview validation, reset/calibrate gating, adapter telemetry, and
  end-to-end release/cancel/suppression.
- `npm run build` passes (tsc + Vite, 95 modules; chunk-size advisory only).
- No webcam exists in this automated environment, so no human three-axis
  interaction or real-profile calibration was performed. That acceptance is
  recorded as outstanding, not as verified.

Known limitations:

- Relative palm-size depth is sensitive to hand orientation, lighting, camera
  distance, and hand shape. Calibrate per user and camera position. It is a
  monotonic proxy for distance, not a metric measurement: forearm rotation can
  change the apparent palm scale without moving closer or farther.
- The preview adds a second loopback port (8766). If it is busy the service
  continues without a preview and logs the reason.
- Rapid in/out motion is smoothed; power follows with a short lag by design.
- Guided calibration assumes a cooperative user holding the fist through each
  timed step; there is no automatic quality score beyond range validation.
- One hand, one user, one browser client; no identity or anti-spoofing.
- MediaPipe landmark `z` is not used as absolute depth.
- Only Windows + mediapipe 1.1.1 was exercised; macOS/Linux and other browsers
  are expected to work but remain untested.

Extension points:

- Add a different recognizer behind `vision.py` without touching the state
  machine or protocol.
- Add protocol messages only by bumping the version on both sides.
- Extend calibration with additional quality checks while keeping the
  dimensionless profile format.
