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
mirrored preview, landmarks, palm span/shrink, anchor, steering arrow, power,
history, and a help/debug overlay. Use it to isolate recognition from the game:

- No phase changes at all → camera/lighting/model, not the protocol.
- Power barely rises on a pull → calibrate shrink per user/camera distance
  (`MIN_SHRINK`/`MAX_SHRINK` are initial values, not universal).
- Aim wanders → raise the deadzone or check that fingers are not crossing the
  palm center; aim uses landmarks 0/5/9/13/17 only.
- Release jumps → verify the palm opens cleanly for 3 frames; the release
  remembers peak power and latest steering by design.

`R` resets the machine (an active pull becomes a cancel). `--selftest` runs the
unit suite without a camera.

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
__debug.slingshot.debugInfo            // state, aiming, drawRatio, externalInput, gestureAiming
__debug.levelState.state / .status / .shotsUsed
__debug.slingshot.launchedCount
__debug.inputModePanel                 // panel instance
```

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

- **One pull → one launch:** pull past 20 %, open the palm. The shot count
  increases by exactly 1; holding the palm open produces no more shots until a
  fresh fist appears.
- **Cancel → zero launches:** pull, then hide the hand, hit the frame edge,
  switch camera/level/mode, blur, or press Recalibrate. Release later; shots
  and `launchedCount` must not change.
- **No state-only launches:** a stream of `PULLING` states shows the draw but
  never increments shots.
- **Weak pull:** peak power below 0.20 returns to IDLE with no event.

Automated coverage:

- `tests/cv/gestureIntegration.test.ts` drives the real client + adapter with a
  fake WebSocket: release = 1 launch; cancel/IDLE-then-release/duplicate seq = 0
  or 1 as expected.
- `tools/gesture_control/tests/` covers the state machine, protocol, and
  service, including origin/oversize/malformed/duplicate-client handling.
- `CV_INTEGRATION_REPORT.md` records the scripted browser run (11/11) and the
  real camera/service run (7/7).

## 6. Common failure signatures

| Observation | Likely cause | Fix |
|---|---|---|
| Panel `Connected`, phase always `Waiting`, hand `No hand` | Camera sees nothing usable | Lighting, palm face-on, move closer; check lab preview. |
| Phase `Pulling`, power stays 0 | Span not shrinking (hand orientation/distance) | Pull toward the camera/body, recalibrate, adjust shrink range. |
| `Pull cancelled: tracking lost` right after fist | Hand unstable or outside edges | Steady the fist, move inward, raise edge margin in config. |
| Release fires but no shot | Controller refuses (empty ammo, resolving/finished level, camera transition) | Check `levelState`/`debugInfo`; wait for reload/transition. |
| Two shots from one pull | Not reproducible in tests; check for duplicate clients | Only one browser client is allowed; close extra tabs. |
| Shots fire when switching modes | Should be impossible: switching cancels and resets | Update to current code; verify `setExternalInputEnabled` gate. |
| Service keeps camera after browser closes | Worker reset should stop pulls; camera closes only on service stop | Stop the service process to release the device. |
| Browser never connects | Origin rejected or port conflict | See setup troubleshooting (1008, port). |

## 7. Collecting a report

Include:

- OS, Python version, Node version, browser, camera index.
- Service command and log tail (DEBUG), including any 1008/1013/status lines.
- Panel status, phase, hand/confidence, power/steering, and error text.
- `__debug.gestureClient.status`, `.lastSequence`, `.hello`,
  `__debug.gestureAdapter.isActive/.isSuppressed`, `levelState.shotsUsed`.
- Whether the same gesture works in `gesture_test.py`.
- Steps from the manual checklist that passed/failed.

Do not attach camera images or full frame data; they are not needed to debug
the protocol and should stay local.
