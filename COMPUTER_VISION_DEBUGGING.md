# Computer Vision Debugging

Use this guide when the hand-gesture path misbehaves. It assumes the setup in
`COMPUTER_VISION_SETUP.md` and the architecture in
`docs/COMPUTER_VISION_DESIGN.md`.

## 1. Narrow the layer first

The pipeline has four observable layers:

```text
camera → recognizer state machine → WebSocket protocol → browser adapter/controller
```

Check them in that order:

1. **Python log** shows `listening on ws://127.0.0.1:8765`.
2. **Panel connection** reads `Connected` and `Camera 0 · live`.
3. **Panel phase/hand/power** changes when you move your hand.
4. **Game** draws and fires when phase reaches `Pulling` and then `Released`.

If a layer has no signal, the layers after it cannot work. Fix the earliest
empty layer.

## 2. Panel status meanings

| Status | Meaning | First check |
|---|---|---|
| `Off` / `idle` | Pointer mode; client not connected. | Select Hand Gesture. |
| `Connecting…` | Socket open, waiting for `hello`. | Is the service running? Watch for a 4 s handshake timeout. |
| `Connected` | Hello validated, sequence tracking active. | If telemetry never moves, check the service log/camera. |
| `Not running` / `disconnected` | Closed or never opened. | Service process, port, firewall; the client retries every 2 s. |
| `Connection error` | `onerror` from the socket. | Service crash, wrong URL, port conflict. |
| `Protocol error` | Fatal frame/shape/version/service error; automatic reconnect stopped. | Fix the service/version, then toggle pointer→gesture to retry. |
| Error line visible | Python `status(level=error)` or client error. | Read the message; it is plain text. |

The connection dot is `data-cv-connection` on `.cv-panel`; the phase is
`data-cv-phase`; the mode is `data-cv-mode`.

## 3. Python diagnostics

Run with full logging:

```bash
cd tools/gesture_control
source .venv/Scripts/activate
python gesture_service.py --log-level DEBUG
```

Look for:

- camera open/index failures (`CameraUnavailableError`);
- model load failures (`VisionUnavailableError`);
- origin rejects (`1008`) and client replacement (`1013`);
- reset requests after mode/camera/level changes;
- worker read-failure or fatal-error messages.

The service intentionally closes the camera and recognizer on stop and requests
a recognizer reset when the last browser disconnects. A disconnect should not
leave the camera light on or a pull latched.

### Live recognition lab

`python gesture_test.py` runs the same `gesture_core` state machine with a
mirrored preview, landmarks, palm scale/shrink, depth ratio, pitch/yaw, anchor,
steering arrow, power, history, calibration step, and a help/debug overlay. Use
it to isolate recognition from the game:

- No phase changes at all → camera/lighting/model, not the protocol.
- Power stays 0 while the fist moves **toward** the camera → wrong direction.
  Power comes from moving the fist **away** (apparent palm shrinks; depth ratio
  falls below 1.0).
- Power barely rises at maximum reach → run guided calibration (`C`) so
  `depth_min_ratio` matches the user; check the palm faces the camera.
- Aim wanders → raise the deadzone or check that fingers are not crossing the
  palm center; aim uses landmarks 0/5/9/13/17 only.
- Aim is inverted → expected mapping is hand **left** → aim **right**
  (+steeringX). Do not mirror in both Python and the browser.
- Arc seems inverted → the mapping is inverse: pull **down** for a high arc,
  pull **up** to flatten it; check VERTICAL calibration and
  `enable_vertical_aim`.
- Release jumps → verify the palm opens cleanly for 3 frames; the release
  remembers peak power and the latest pitch/yaw by design.

`R` resets the machine (an active pull becomes a cancel). `C` starts guided
calibration and saves `calibration.json` (gitignored); opening the palm or
pressing `R` aborts it. `--selftest` runs the unit suite without a camera.

## 4. Browser diagnostics

Dev builds expose `window.__debug` (production builds do not). Useful fields:

```js
__debug.inputModeManager.mode          // 'pointer' | 'gesture'
__debug.setInputMode('gesture')        // same path as the panel buttons
__debug.gestureClient.status           // idle | connecting | connected | ...
__debug.gestureClient.hello            // null or { cameraIndex, mirrored, ... }
__debug.gestureClient.lastSequence     // increases at ~20/s while live
__debug.gestureAdapter.isActive        // adapter owns a draw
__debug.gestureAdapter.isSuppressed    // waiting for a non-PULLING frame
__debug.slingshot.debugInfo            // state, aiming, drawRatio, gesturePitch/Yaw/Speed
__debug.levelState.state / .status / .shotsUsed
__debug.slingshot.launchedCount
__debug.inputModePanel                 // panel instance
```

Add `?cvDebug=1` to the page URL to reveal the panel's raw diagnostic block
(depth ratio, elevation, lateral, FPS, processing time) outside the normal UI.
The panel also shows the calibration step and prompt while calibrating.

Console errors: `GestureInputClient` reports every parse/sequence/problem through
`onError`; the panel shows the message. Fatal errors also detach the socket, so
the client is not left waiting forever.

If `lastSequence` freezes:

- The service stopped broadcasting or the tab is backgrounded (the browser may
  throttle timers; the game is not stepped while hidden).
- The connection is half-open; toggle the mode to disconnect/reconnect.
- A fatal protocol error stopped reconnecting; fix and retry.

If `lastSequence` advances but `isActive` stays false:

- The level is not ready/playing, ammo is empty, or a camera transition is in
  progress (`canAim`/`beginGestureAim` refuse).
- `isSuppressed` is true after a cancel/disconnect. Send a non-`PULLING` state
  (an open palm/IDLE frame) or wait for one; only then can a new pull begin.
- `inputModeManager.mode` is not `gesture`, or `externalInput` is false.

## 5. Proving release semantics

The important invariants are covered by tests and can be re-checked manually:

- **One pull → one launch:** move the fist away past 20 %, set an arc/aim, open
  the palm. The shot count increases by exactly 1; holding the palm open
  produces no more shots until a fresh fist appears.
- **Cancel → zero launches:** pull, then hide the hand, hit the frame edge,
  switch camera/level/mode, blur, or press Recalibrate. Release later; shots
  and `launchedCount` must not change.
- **Calibration → zero launches:** press Calibrate 3-axis, complete or abort
  the NEUTRAL/DEPTH/VERTICAL/LATERAL steps. The service emits a cancel, the
  shot count stays unchanged, and a completed profile is applied.
- **No state-only launches:** a stream of `PULLING` states shows the draw but
  never increments shots.
- **Weak pull:** peak power below 0.20 returns to IDLE with no event.

Automated coverage:

- `tests/cv/gestureIntegration.test.ts` drives the real client + adapter with a
  fake WebSocket: release = 1 launch; cancel/IDLE-then-release/duplicate seq = 0
  or 1 as expected.
- `tests/cv/gestureMapping.test.ts` checks pitch/yaw direction signs, speed/aim
  independence, clamping, unit direction, and pouch-offset agreement.
- `tools/gesture_control/tests/` covers the state machine, axis independence,
  guided calibration and profile persistence, protocol fields, service
  commands, origin/oversize/malformed handling, and duplicate clients.
- `CV_INTEGRATION_REPORT.md` records the earlier CV-1 scripted and real-camera
  runs plus the CV-2 automated evidence; human three-axis validation remains
  outstanding.

## 6. Common failure signatures

| Observation | Likely cause | Fix |
|---|---|---|
| Panel `Connected`, phase always `Waiting`, hand `No hand` | Camera sees nothing usable | Lighting, palm face-on, move closer; check lab preview. |
| Phase `Pulling`, power stays 0 | Hand moving toward the camera or palm not shrinking | Move the fist **away**; watch `depthRatio` fall; run Calibrate 3-axis. |
| Depth ratio changes but pitch/yaw twitch | Hand rotating/drifting near the anchor | Hold the fist steadier; raise pitch/yaw deadzones; recalibrate. |
| Hand left aims left | Mirrored sign inverted | Expected hand-left → aim-right; check the Python sign conversion and that the browser does not mirror again. |
| Pulling up still raises the arc | Vertical sign direct or disabled | Expected pull-down → aim-up; check the Python sign conversion and `enable_vertical_aim`. |
| Calibration never starts | Not in gesture mode/connected, or palm not stable | Connect, show a centred open palm, then close a fist; opening aborts. |
| `Pull cancelled: tracking lost` right after fist | Hand unstable or outside edges | Steady the fist, move inward, raise edge margin in config. |
| Release fires but no shot | Controller refuses (empty ammo, resolving/finished level, camera transition) | Check `levelState`/`debugInfo`; wait for reload/transition. |
| Two shots from one pull | Not reproducible in tests; check for duplicate clients | Only one browser client is allowed; close extra tabs. |
| Shots fire when switching modes | Should be impossible: switching cancels and resets | Update to current code; verify `setExternalInputEnabled` gate. |
| Service keeps camera after browser closes | Worker reset should stop pulls; camera closes only on service stop | Stop the service process to release the device. |
| Browser never connects | Origin rejected or port conflict | See setup troubleshooting (1008, port). |

## 7. Collecting a report

Include:

- OS, Python version, Node version, browser, camera index.
- Service command and log tail (DEBUG), including any 1008/1013/status lines
  and whether a saved calibration profile was loaded.
- Panel status, phase, hand/confidence, power, pitch/yaw, calibration step, and
  error text; with `?cvDebug=1`, the raw depth ratio/elevation/lateral/FPS.
- `__debug.gestureClient.status`, `.lastSequence`, `.hello`,
  `__debug.gestureAdapter.isActive/.isSuppressed`, `levelState.shotsUsed`, and
  `slingshot.debugInfo` (`gesturePitchDeg`, `gestureYawDeg`, `gestureSpeed`).
- The calibration profile's dimensionless ranges if relevant (depth ratio,
  vertical low/high, lateral left/right). Do not include identifying data.
- Whether the same gesture works in `gesture_test.py`.
- Steps from the manual checklist that passed/failed.

Do not attach camera images or full frame data; they are not needed to debug
the protocol and should stay local.
