# CV Integration Report

Date: 2026-12-04 (CV-1); CV-2 addendum 2026-12-05
Repository: `D:\Projects\monkey-sling-cv` (standalone CV edition)
Original game: `D:\Projects\monkey-sling` (read-only during this work)
Reference lab: `D:\gesture_test` (read-only source)

## 0. CV-3 addendum — full-range interaction, geometry classification, live preview (2026-12-05)

Status: **PARTIALLY COMPLETE**. Implemented and automated-verified: the
retuned capture pipeline, landmark-geometry gesture classification, One Euro
stabilisation, frame-normalised full-range mapping, calibrated depth→power,
inverse lateral/vertical aim, live annotated camera preview, and the
protocol/UI changes.
A live human webcam run and a real calibration profile were **not** performed
(this environment has no usable camera) and are not claimed as verified.

### Root causes of the restricted movement range

1. **Axis ranges were measured in hand widths.** `dx = Δx_px / palm_px`, and the
   profile asked for only `±0.55` palm widths. With a ~100 px palm that is
   ~55 px ≈ **8 % of a 640 px frame** of travel for the full ±18° yaw. Vertical
   was `−0.35..0.65` palm ≈ 13 % of the frame height. The aim saturated after a
   few centimetres of hand movement, so most of the camera frame did nothing.
2. **A 15 % centre gate blocked engagement.** `WAIT_FOR_OPEN_PALM` required a
   stable open palm inside the central 70 % of the frame before a fist could
   ever start a pull, and a fist alone could never engage.
3. **The 3 % edge abort used the whole hand bounding box.** A fist is about 1.5
   palm widths wide, so entering the outer ~3 % border cancelled the pull
   instead of clamping the aim. The usable area was smaller still.
4. **Power saturated after ~15 cm.** `depth_min_ratio 0.74` means only a 26 %
   palm-scale shrink was needed for 100 % power; there was no usable depth
   travel and `min_shrink/max_shrink` were dead config.
5. **Capture was 640×480 with no format/FPS request or read-back.** Many webcams
   then deliver ~15–30 fps YUY2 at low resolution, which degrades landmarks near
   the frame boundary and during fast motion. High confidences (0.6/0.6/0.6 plus
   a 0.65 gesture-score filter) made the detector drop the hand at the edges.
6. **Fixed-weight EMA (0.25) on the palm centre** added ~130 ms of lag with no
   outlier rejection, so the aim felt both slow and jumpy.
7. **Yaw was judged inverted by comparing it with the mirrored preview.** The
   mirrored preview is not the gameplay frame: the isometric preset views the
   lane from the far (+X,+Z) corner, so hand-left/aim-right *looked* mirrored
   there even though it is the correct slingshot direction. POV — behind the
   slingshot, looking down +X — confirms world +Z is the player's right. CV-2's
   inverse sign was right; the "direct" change below was the regression, and
   CV-3b restores inverse aiming on both axes.

### Implemented

- **Capture** (`vision.py`, `config.py`): request 1280×720, MJPG, 30 fps, buffer
  size 1; read the negotiated width/height/FPS back and report them in `hello`
  and the preview; moderate confidences 0.5/0.5/0.5 and gesture score 0.45.
- **Gesture classification** (`hand_shape.py`): per-finger straightness + PIP
  angle → OPEN / CLOSED / PARTIAL / UNKNOWN, thumb abduction, degenerate-
  landmark guard, and fusion with the MediaPipe label. `Partial_Hand` is sticky
  and can never be promoted to open by a confident model label.
- **Stabilisation** (`filtering.py`): One Euro filter on palm centre and scale
  (low jitter when still, low lag when moving), reset on reacquisition; steering
  EMA 0.35 / power EMA 0.45; deadzones are frame fractions (0.02) with smooth
  rescaling instead of a snap.
- **Mapping** (`gesture_core.py`): all axes in normalised frame fractions from
  the engage anchor. Full lateral range = ±0.26 frame width (≈ 60 % of the frame
  for the full swing), vertical −0.20/+0.22 of the height with the anchor at the
  middle of the arc, depth range `0.62` scale ratio (≈ 60 % further away).
  Neutral is the engage point. Inverse signs on both axes: pull left → aim
  right (+Z), pull right → aim left, pull down → aim up, pull up → aim down.
- **Interaction**: a closed fist **anywhere** engages; no centre gate, no ROI,
  no edge abort; edge travel clamps and keeps tracking; 0.35 s tracking-loss
  cancel; release requires 3 confirmed open frames, peak power ≥ 0.20 (0.48 m
  draw, above the browser's 0.45 m `minDraw`), and a 0.25 s post-release
  cooldown. Partial/unknown/tracking loss can never release.
- **Live preview** (`preview.py`, `InputModePanel`, `main.css`): loopback MJPEG
  server on 8766 showing the exact mirrored frame with landmarks, hand box,
  gesture/confidence/fingers, normalised x/y, depth, aim arrow, power bar, and
  interaction state; the panel shows the gesture/state badge, coordinates, and
  depth, with explicit "no camera" / "no hand" / "no service preview" states.
  Frames are only encoded while a browser is watching.
- **Launch arc**: pitch −8…+32° with a 16° neutral (`CVAimConfig`), yaw ±22°,
  matched to the wider input travel; the explicit gesture velocity path is
  unchanged.
- **Shutdown bug fixed**: `VisionWorker._stop` shadowed
  `threading.Thread._stop()`, so `join()` could raise
  `TypeError: 'Event' object is not callable` at teardown. Renamed to
  `_stop_event`; the end-to-end smoke run now stops cleanly.

### Tests

| Check | Result |
|---|---|
| Python `unittest` | 100/100 (was 61) |
| TypeScript Vitest | 50/50 (was 46) |
| `npm run build` | Pass (95 modules, chunk-size advisory only) |
| Live webcam/human run | **Not performed** |

New coverage: inverse lateral/vertical signs (including all four diagonals),
full-range travel, resolution independence, monotonic depth→power and
saturation point, fist-anywhere engage, edge travel without cancel, partial
hand with a confident open label, geometry
classification and fusion, One Euro behaviour, preview hub/server/overlay, and
protocol loopback `previewUrl` validation.

### Remaining acceptance (needs a camera and a person)

1. Close a fist at each frame corner and confirm the ball engages in all four.
2. Sweep the fist across the frame and confirm the yaw bar reaches both ends
   without losing tracking, and that pulling left aims right (+Z).
3. Push from the calibrated near point to the far point and confirm power rises
   monotonically to 100 % without saturating halfway.
4. Confirm a half-open hand never fires and that a fully open hand fires once.
5. Run **Calibrate 3-axis** and confirm the saved profile is applied on restart.
6. Measure camera/recognition FPS and end-to-end latency from the panel/lab.

## CV-3b addendum — inverse aim on both axes (2026-12-05)

Status: **IMPLEMENTED, AUTOMATED-VERIFIED; LIVE WEBCAM STILL NOT TESTED.**

A follow-up audit of the actual world-space launch exposed a sign regression in
CV-3. The vertical axis was direct (hand down → aim down, hand up → higher arc),
which contradicts slingshot mechanics. The horizontal axis had been changed to
"direct" by comparing against the isometric preview; that preview looks at the
lane from the far corner, where world +Z (the player's right) projects to
screen-left. From the POV camera behind the slingshot, the original CV-2 inverse
sign is the physically correct one.

Corrected behaviour, measured in world coordinates (forward +X, up +Y, player
right +Z):

| Pull (mirrored image) | Aim / initial projectile velocity |
|---|---|
| left | +Z (right), yaw positive |
| right | -Z (left), yaw negative |
| down | higher +Y elevation, pitch increases |
| up | pitch decreases below the horizon (floor −8°) |
| left + down | +Z and higher +Y |
| right + down | -Z and higher +Y |
| left + up | +Z and lower +Y |
| right + up | -Z and lower +Y |

Implementation is one negation per axis in `GestureProcessor._update_pull`, using
the same calibrated, asymmetric frame-fraction spans. `mapGestureToAim` is
unchanged, so the pouch offset, trajectory preview, browser telemetry, and the
Rapier launch remain one vector. The live overlay now prints the raw pull
`dX/dY` plus the mapped aim and draws a green aim arrow opposite the magenta
pull line.

New automated tests:

- Python: pull-right aims left / pull-left aims right; pull-down raises the arc /
  pull-up lowers it; all four diagonal combinations; a release event carries the
  inverse aim; frame-edge clamp stays inverse; calibration ranges still drive
  the inverse mapping.
- TypeScript: `mapGestureToAim` returns a world-space velocity opposite the pull
  in all four diagonals, with the pouch offset opposite the shot.

Checks: Python 101/101, TypeScript 51/51, `npm run build` pass (95 modules,
chunk-size advisory only).

Verified: mapping → `SlingshotController.updateGestureDraw` → `computeVelocity`
→ `new DynamicProjectile` (`RigidBodyDesc.setLinvel`) copies the tested vector
unchanged. Actual in-game trajectory with a real webcam was not observed in this
automated environment and is recorded as outstanding.

## CV-2b addendum — calibrated three-axis control (2026-12-05)

Status: **PARTIALLY COMPLETE**. Calibrated depth→power, vertical→pitch,
lateral→yaw, guided calibration with local persistence, exact 3D launch and
preview, protocol diagnostics, and extended tests are implemented and
automated-verified. A live human three-axis interaction and a real-person
calibration profile were **not** performed because this environment has no
usable webcam; they are not claimed as verified.

Implemented since CV-1:

- **Python** — `calibration.py` (dimensionless profile, atomic save/load, timed
  `NEUTRAL → DEPTH → VERTICAL → LATERAL` session, per-axis fallback), robust
  median palm scale from multiple chords, calibrated power/pitch/yaw math with
  engage-baseline normalisation, the `calibrate` command, profile load/save in
  the service, and optional `calibrating/calibrationStep/depthRatio/elevation/
  lateral/fps/processingMs` state fields.
- **Browser** — `mapGestureToAim` builds
  `direction = (cos p cos y, sin p, cos p sin y)`, takes speed only from power,
  and offsets the pouch opposite that direction. `SlingshotController` fires
  the explicit velocity through the existing `fire()` path and previews the
  same vector. Limits: pitch 0–30°, yaw ±18°, world forward +X, up +Y, shooter
  right +Z.
- **Calibration sign convention** — mirrored image `+dx` is the player's right;
  the Python conversion runs once: hand **left** → `steeringX +1` → aim **right**
  (+Z), hand **right** → aim left. Pitch (after CV-3b): pull down = high arc,
  pull up = flat.
- **UI** — pitch meter, calibration step/prompt, **Calibrate 3-axis**, and a
  `?cvDebug=1` raw diagnostics block; the lab (`gesture_test.py`) gains `C`
  calibration, depth/pitch/yaw readouts, and local profile save.
- **Safety** — calibration completion and aborts emit `CANCEL`, never
  `RELEASE`; release remains exactly-once through the adapter/controller gates;
  the CANCEL path is unchanged.

Automated evidence:

| Check | Result |
|---|---|
| `npm test` | 46/46 tests, 6 files |
| Python `unittest` (or `gesture_test.py --selftest`) | 61/61 tests |
| `npm run build` | Pass; 95 modules; chunk-size advisory only |
| Live webcam/human 3-axis run | **Not performed** |

This addendum supersedes earlier statements in this report that described only
two axes, disabled vertical aim, the old `mapGestureToOffset` mapping, a
reset-only browser command, or 39 Python / 41 TypeScript tests. Current
semantics and protocol details are in `docs/COMPUTER_VISION_DESIGN.md`.

Remaining acceptance (requires a real camera and person):

1. Run **Calibrate 3-axis** and confirm a profile is saved to the gitignored
   `tools/gesture_control/calibration.json` and applied after restart.
2. Move the fist away and confirm power rises monotonically to 100 % at the
   calibrated maximum; confirm it does not rise when moving closer.
3. Raise/lower the hand and confirm the arc changes and the Rapier projectile
   and preview agree.
4. Move the hand left/right and confirm left→aim-right, right→aim-left, and a
   centred neutral shot.
5. Combine all axes; confirm no cross-talk (depth does not change aim, aim does
   not change speed).
6. Confirm cancel/tracking-loss/disconnect never launches and never spends
   ammo, and that one pull still fires exactly once.

## 1. Executive summary

The complete Monkey Sling game (M1–M5) now lives in a separate repository with
an optional computer-vision input mode. A local Python 3.12 service reads a
webcam with MediaPipe, runs a deterministic gesture state machine, and streams
small numeric messages over a versioned loopback WebSocket. A typed browser
client validates every frame; an adapter turns validated releases into the
existing `SlingshotController` draw/launch path. Pointer input remains the
default and is unchanged.

Implemented and verified:

- Full game build and existing M1–M5 behavior (pointer drag, four cameras,
  levels, scoring, lifecycle).
- Python service, recognizer core, protocol, model downloader, and live lab.
- Versioned protocol v1 with origin checks, size limits, sequence ordering,
  handshake, reconnect, single-client policy, and reset.
- Browser client/adapter/manager/panel and slingshot external-input API.
- 39 Python tests, 41 TypeScript tests, production build, 11/11 scripted
  browser checks, and 7/7 checks against the real camera service.

Outstanding acceptance item: a human has not yet performed the fist/pull/
release gesture in front of the real service in this automated session.
Recognition, camera stream, protocol, UI, and the deterministic launch/cancel
pipeline are separately verified. See Section 14.

## 2. Requirements and acceptance criteria

| Requirement | Status | Evidence |
|---|---|---|
| Separate repository containing the whole game | Complete | `D:\Projects\monkey-sling-cv`, main branch, full M1–M5 tree |
| Python OpenCV/MediaPipe gesture service | Complete | `tools/gesture_control/`, camera opened during validation |
| Versioned localhost WebSocket protocol | Complete | Protocol v1 in `protocol.py` / `gestureProtocol.ts` |
| TypeScript input client/adapter driving `SlingshotController` | Complete | `src/input/`, controller external API, tests |
| CV UI controls and status | Complete | `InputModePanel`, screenshots in `docs/screenshots/cv/` |
| Tests and setup/download scripts | Complete | 39 Python + 41 TS tests; `download_model.py` |
| Documentation | Complete | README, design, setup, debugging, this report |
| Build passes | Complete | `npm run build`, 94 modules, one chunk-size advisory |
| Original repository untouched | Complete for tracked source | HEAD `aa1da55`, tracked tree clean; see Section 3 |
| `D:\gesture_test` untouched | Complete | Hashes/timestamps in Section 4 |
| No push / no GitHub creation | Honored | No network Git operations |
| No global package installs | Honored | Local venv and local `node_modules` |
| No runtime dependency on `D:\gesture_test` | Complete | No path references; identical standalone model |

## 3. Repository procedure and isolation

- The new repository was created by cloning the original locally
  (`git clone --no-hardlinks`), then renaming the branch to `main`. It contains
  the full game history through M5 (`aa1da55`).
- A remote entry named `origin` exists in Git config, but it was not contacted:
  no fetch, no push, no upstream tracking, no GitHub repository created.
- All installs, builds, tests, and Git writes happened in
  `D:\Projects\monkey-sling-cv`:
  - `npm install` created a local `node_modules`.
  - Python packages live only in `tools/gesture_control/.venv`.
  - No global npm/pip installs were performed.
- No `robocopy /MIR`, no mirroring, and no destructive copy was used against
  the original.
- Original repository check:
  - Branch: `master`; HEAD: `aa1da55`.
  - `git status --porcelain` shows no tracked modifications.
  - The only untracked entry is `.qoder/settings.local.json`, IDE/tool
    metadata created by the development environment during the session. It is
    not game source and was left in place because the task forbids deleting
    files in the original repository. No trackable game file changed.
  - The original still builds/runs from its own checkout; nothing in the CV
    edition imports or writes to it.
- Documentation and screenshots added here are new files; no existing game
  documentation was rewritten except additive sections in `README.md`,
  `docs/ARCHITECTURE.md`, and `docs/MILESTONES.md`.

## 4. Dedicated audit of `D:\gesture_test`

This section records the required read-only audit. Every operation on this
directory was a read; nothing was renamed, moved, deleted, or reformatted.

### 4.1 Directory structure (source only)

```text
D:\gesture_test\
├── gesture_test.py              # single-file webcam lab (~1 file app)
├── requirements.txt             # mediapipe, opencv-contrib-python, numpy
├── README.md                    # interaction design, tuning, manual checklist
├── models\
│   └── gesture_recognizer.task  # MediaPipe float16 model, 8,373,440 bytes
└── .venv\                       # local Python 3.12 environment
```

The project is not a Git repository. There is no game code, no WebSocket, and
no browser component.

### 4.2 Reused components

| Component | Decision | Reason |
|---|---|---|
| `models/gesture_recognizer.task` | Reused as an asset (identical SHA-256) | Official pretrained MediaPipe gesture model; no training needed. Stored/gitignored in the new repo. |
| MediaPipe Tasks Gesture Recognizer, VIDEO mode | Reused | Proven in the lab; gives per-hand landmarks and gesture categories. |
| Confidence defaults (0.6/0.6/0.6, score 0.65) | Reused | Sensible starting values; unchanged unless calibrated. |
| Temporal filtering (5-frame history, 4 stable, EMA 0.25, 0.2 s loss, 3 % edge) | Reused | Stable behavior already documented and tested. |
| Palm-span shrink as power proxy | Reused | No depth sensor; span is the available appearance signal. |
| Inverse lateral steering concept | Reused | Slingshot-style left/right aiming. |
| State names `WAIT_FOR_OPEN_PALM/IDLE/PULLING/RELEASE` | Reused | Clear and already modelled in the lab. |
| Safety idea (loss/edge cancel, fresh palm after cancel, one release per pull) | Reused and strengthened | Prevents unintended shots. |
| Python 3.12 constraint | Reused | MediaPipe 1.1.1 has no 3.13/3.14 wheels. |

### 4.3 Modified components

| Component | Change | Reason |
|---|---|---|
| Single-file application | Split into `config.py`, `gesture_core.py`, `vision.py`, `protocol.py`, `gesture_service.py`, `download_model.py` | Testability, separation of pure logic from I/O, maintainable service. |
| State machine | Extracted into a pure `GestureProcessor`; added snapshots, events, calibration guards, display timers | Deterministic tests without a camera. |
| Aim center | Uses palm landmarks `(0,5,9,13,17)` instead of all 21 | The full-landmark mean jumps when fingers open for release. |
| Release values | Tracks peak power and latest steering separately | Opening the hand changed the current aim and could erase power in the original one-variable flow. |
| Steering mapping | Neutral at the anchor, normalized to `[-1,1]`, deadzone 0.12, full scale 0.9 | The game needs a centred aim; the lab defaulted to rightward. |
| Release threshold | Added `min_release_power = 0.20` | 0.20 maps to 0.48 m, clearing the game's 0.45 m `minDraw`; the lab's raw shrink threshold could produce a release the game would reject. |
| Baseline calibration | Reject spans outside 40–500 px; reset smoothing at engage; report messages | Prevents division by impossible spans and explains failures. |
| Camera lifecycle | Worker owns camera/recognizer, bounded read failures, reset on last disconnect, cleanup on stop | The lab could leave resources running or pull a stale frame. |
| Lab script | Rewritten on top of the shared core/vision; kept mirrored preview, help/debug, `R` reset, `--selftest` | One behavior source for lab and game; no duplicated state machine. |
| Dependencies | Added `websockets==15.0.1`; kept the three lab pins | Required for the localhost service. |

### 4.4 Replaced components

| Original | Replacement | Reason |
|---|---|---|
| Terminal JSON event log (`RELEASE`/`CANCEL` with wall-clock timestamps, `aim_x/aim_y`, default rightward aim) | Protocol v1 `state/release/cancel/status` over WebSocket with monotonic `seq`, normalized power/steering, no wall-clock dependency | Game integration needs ordered, validated, reconnect-safe messages; the old format was a sample for a future consumer. |
| “Future Pygame controller” consumer | `GestureInputClient` → `GestureInputAdapter` → `SlingshotController` | The game is TypeScript/Three.js, not Pygame. |
| Pygame-specific terminology/readme | New design/setup/debug docs | Keep accurate project documentation. |
| Ad-hoc manual-only verification | Pure unit tests + fake-WebSocket browser tests + scripted protocol run | Repeatable regression coverage. |

### 4.5 Excluded components

| Excluded | Reason |
|---|---|
| `.venv/` | Machine-specific, large; recreated locally with Python 3.12. |
| Lab README text as-is | Describes a standalone lab/Pygame plan; superseded by current docs. |
| Other MediaPipe gesture categories | Only `Open_Palm` and `Closed_Fist` are used by design. |
| Multi-hand, depth, custom training, Pygame | Explicitly out of scope. |
| Wall-clock timestamps | Not needed for a live local stream; ordering uses `seq`. |

### 4.6 Bugs found in the reused logic and fixes

| Bug | Impact | Fix |
|---|---|---|
| Release used the current (post-open) hand position for aim | Aim could snap on release | Peak power + latest steering captured during the pull |
| Aim center averaged all landmarks | Fingers opening changed the aim | Palm-only landmarks |
| Release could be weaker than the game's minimum draw | Recognized release but no launch | Minimum release power 0.20 (0.48 m > 0.45 m) |
| Recognizer created before camera; cleanup not guaranteed | Camera/model leak on error | Single owner + `finally` cleanup |
| Unbounded camera read failures | Worker could spin | Consecutive-failure bound and fatal error |
| Camera kept its last pull after browser close | Stale state on reconnect | Last-disconnect reset request |
| No protocol/sequence/limits | Any page could inject arbitrary data | Version, shape, range, size, origin, sequence checks |
| Client could stay attached to a fatally broken socket | Manual recovery impossible | Detach/null the socket on fatal error; mode toggle retries |

### 4.7 Audit tests and unchanged confirmation

- The reference lab's own `--selftest` was not modified; the new suite is a
  separate implementation.
- Reference file hashes (read-only evidence):

```text
f7b8922c77988076eb8bc2d20269473a7396ab0d2b9c53c0b6aa0a8ebf6191d2  gesture_test.py
9d93f7f61497f261d5f08434873dac294c92f4b37eece207cb26d1850cb3f03b  requirements.txt
8d363c1809dbbdb4ec820fb238bccb1a219b5a052819f6a62a0ab56a0e3ec5cd  README.md
97952348cf6a6a4915c2ea1496b4b37ebabc50cbbf80571435643c455f2b0482  models/gesture_recognizer.task
```

- New model hash is identical:
  `97952348cf6a6a4915c2ea1496b4b37ebabc50cbbf80571435643c455f2b0482`.
- The newest source file timestamp in `D:\gesture_test` is
  `2026-10-27 09:10` (`gesture_test.py`); `requirements.txt` is
  `2026-10-26 20:55`; `README.md` is `2026-10-26 20:56`. No file has a
  timestamp from this work session.
- `D:\gesture_test` is not a Git repository, so hash + timestamp inspection is
  the available proof. It remains byte-identical by SHA-256 and was only read.
- No code in the new repository references `D:\gesture_test`; a search for the
  path/name outside the new, independent `tools/gesture_control/gesture_test.py`
  lab returns nothing.

## 5. Original game audit and integration points

The M1–M5 architecture was preserved:

- Rendering (`Renderer`, `GameLoop`), camera (`CameraController`), physics
  (`PhysicsWorld`, `PhysicsSync`), world/levels, gameplay, and UI remain
  separate.
- Gesture input is a sibling of pointer input inside the existing gameplay
  layer; it does not read or write physics directly.
- `SlingshotController` gained an explicit external-input API:
  `setExternalInputEnabled`, `beginGestureAim`, `updateGestureDraw`,
  `releaseGestureAim`, `cancelGestureAim`, plus read-only `isGestureAiming`.
  Gesture release calls the same `endAim(true)` path as pointer release, which
  checks ammo/status/draw and fires through the existing `fire()`.
- Pointer input is ignored while external input is enabled, and a pointer aim
  clears the gesture flag; the two modes cannot own a draw simultaneously.
- `GameApp` owns the client/adapter/panel/manager and cancels gesture draws at
  every lifecycle boundary. Camera changes never move physics or gameplay state.
- No gameplay tuning, level data, scoring, or physics constants were changed for
  CV. `SLINGSHOT_TUNING` is imported, not modified.

## 6. Python service implementation

| Module | Summary |
|---|---|
| `config.py` | Frozen defaults: 640×480 camera 0, confidences 0.6, score 0.65, 5/4/3 history, EMA 0.25, 0.2 s loss, 3 % edge, 15 % center, shrink 0.04–0.25, min release 0.20, steering deadzone 0.12 / scale 0.9, vertical off, 40–500 px baseline, 127.0.0.1:8765, 20 Hz, 4096-byte inbound, Vite origin allowlist, env override. |
| `gesture_core.py` | Pure `GestureProcessor` with palm-only center, EMA, stability, peak-power/latest-steering release, calibration guards, cancel/reset semantics, snapshots/events, legacy log. |
| `vision.py` | Lazy imports; recognizer builder, camera open, mirrored frames, VIDEO timestamps, detection extraction, typed errors. |
| `protocol.py` | v1 builders/encoder, sanitised finite values, inbound `reset`-only parser, `ProtocolError`. |
| `gesture_service.py` | `VisionWorker` thread (camera/recognizer ownership, reset, failure bound), `GestureService` (single client, hello, 20 Hz state, events first, origin/size checks, 1008/1013), loopback-only CLI with graceful stop. |
| `download_model.py` | Atomic download, length check, SHA-256 print/verify, `--force`, existing-file reuse. |
| `gesture_test.py` | Diagnostic lab on the shared core; mirrored preview, landmarks, span/shrink, anchor/aim, power, history, help/debug, `--selftest`. |

Validation details:

- Camera opened successfully in this environment (`VideoCapture(0).isOpened()`
  true) and the real service ran with MediaPipe 1.1.1.
- The worker publishes a snapshot before events, so the browser sees the pull
  state that produced a release.
- The service drops queued data when no client is connected and resets the
  worker when the last browser disconnects.
- Read failures are bounded; fatal camera/model errors surface as service
  errors instead of a busy loop.

## 7. Protocol v1

- Transport: single WebSocket `ws://127.0.0.1:8765`, JSON text, no compression.
- Handshake: `hello` immediately after accept; browser is “connected” only after
  a valid hello with service `monkey-sling-gesture`.
- State: 20 Hz with fields `seq/phase/handPresent/gesture/confidence/power/
  steeringX/steeringY/calibrated/baselineSpan/centered/calibrationMessage`.
- Events: `release(power, steeringX, steeringY)`, `cancel(reason)`,
  `status(info|error, message)`, all with monotonic `seq` starting at 1.
- Inbound: only `{"version":1,"type":"reset"}`. Oversize/invalid
  UTF-8/JSON/version/command → close 1008. A new client replaces the old one
  with 1013.
- Limits: 4096-byte inbound; 16,384-character outbound parser cap.
- Origin: loopback Vite dev/preview defaults; `MONKEY_SLING_CV_ORIGINS`
  replaces them; disallowed origin → 1008.
- Browser: 4 s handshake timeout, 2 s reconnect delay, stale/duplicate `seq`
  ignored non-fatally, malformed/version/service/binary errors fatal, sequence
  reset on every hello.

The exact schema and rationale are in `docs/COMPUTER_VISION_DESIGN.md`.

## 8. Browser input architecture

```text
GameApp
 ├─ InputModeManager ('pointer' | 'gesture')
 ├─ InputModePanel (mode, connection, telemetry, reset, errors)
 ├─ GestureInputClient (WebSocket, validation, reconnect)
 └─ GestureInputAdapter (owns one draw; release gating)
      └─ SlingshotController (existing draw/launch)
```

- `gestureProtocol.ts` rejects wrong versions, unknown types/phases/gestures,
  out-of-range numbers, invalid sequences, empty/long strings, binary/oversize
  frames, and non-object JSON. It never trusts a field.
- `GestureInputClient` never applies gameplay state. It only reports status,
  messages, and errors, and owns reset/connect/disconnect.
- `GestureInputAdapter` begins a draw only from `PULLING` while unsuppressed;
  updates from state; forwards a release only while it owns an active draw;
  treats PULLING→non-PULLING without a release as a cancel; latches suppression
  after cancel until non-PULLING; exposes `cancelActive()` for lifecycle.
- `gestureMapping.ts` is pure and clamped; non-finite values become neutral.
- `InputModePanel` uses static markup and `textContent` for server text; no
  server string is interpreted as HTML.

## 9. Gameplay mapping and safety

Mapping (world units, +X fires):

```text
back = power * 2.4
x    = -back
z    = steeringX * 0.5
y    = steeringY >= 0 ? -steeringY * 0.95 : -steeringY * 0.70
```

The controller clamps to the existing volume/cone and derives `drawRatio`,
speed 10–40 m/s, preview, ammo, reload, and physics exactly as pointer input.

Three independent launch gates:

1. Python: confirmation + peak power ≥ 0.20 + once per pull.
2. Adapter: release only while owning an active, unsuppressed draw.
3. Controller: external mode + `canAim` + ammo + draw ≥ 0.45 m + level/camera
   state; launch goes through the normal fire path.

Cancellation (hand loss, edge, reset) cannot launch and cannot spend ammo. State
frames alone never launch. A release delayed until after a cancel is ignored.

## 10. Lifecycle, camera, and level integration

| Event | Result |
|---|---|
| Switch pointer↔gesture | Cancel draw; client connect/disconnect; external input toggled; stale pointer draw ended |
| Camera button | `cancelAim()` + adapter cancel + service reset; camera transition refuses new gesture draws |
| Level load / replay / next | Adapter cancel + reset; old slingshot disposed; new controller starts in the current mode |
| Victory / defeat / resolving | Cancel + reset; `canAim` already refuses |
| Recalibrate | Cancel + reset; fresh open palm required |
| Window blur / tab hidden | Cancel + reset |
| Connection lost / protocol error | Adapter cancel; new draws refused until connected and non-PULLING |
| Last browser disconnect | Python worker reset requested |
| `GameApp.stop()` | Timers/listeners/panel/client/adapter disposed; external input disabled |

No gesture path modifies camera transforms, physics, levels, or score.

## 11. UI

The Input panel shows:

- Mouse/Touch vs Hand Gesture, with active state and ARIA pressed.
- Connection dot + label (Off, Connecting, Connected, Not running, error,
  protocol error), upgraded to `Camera N · live` after hello.
- Phase (Waiting/Ready/Pulling/Released, “(paused)” when suppressed), hand and
  confidence, power meter, steering bar (Left/Centre/Right), calibration hint.
- Recalibrate (gesture + connected only) and an error line.

Pointer mode collapses the panel to mode + status. CSS matches the existing
glass HUD and includes responsive rules; server strings are text, not HTML.

Screenshots:

- `docs/screenshots/cv/01-scripted-gesture-mode.png` — scripted stream,
  Connected, one shot spent, isometric.
- `docs/screenshots/cv/02-pointer-mode.png` — pointer mode, telemetry hidden,
  disconnected.
- `docs/screenshots/cv/03-real-camera-service.png` — real service, camera 0
  live, Waiting/No hand, zero shots.

## 12. Model and dependency management

Python (`tools/gesture_control/requirements.txt`):

```text
mediapipe==1.1.1
opencv-contrib-python==5.0.0.93
numpy==2.5.4
websockets==15.0.1
```

- Python 3.12 is required (MediaPipe wheels); the venv lives only under
  `tools/gesture_control/.venv`.
- Model: official MediaPipe Gesture Recognizer float16, 8,373,440 bytes,
  SHA-256 `97952348...2b0482`. It is gitignored, so no large binary is
  committed; `download_model.py` can fetch it and verify.
- Existing-model path tested: the downloader reports “Model already present”
  with size/hash and does not replace it.

Node:

- Existing runtime deps unchanged (`three`, `@dimforge/rapier3d`).
- Added dev-only `vitest ^5.1.2` (local) for the CV tests.
- Added scripts `test`, `test:watch`, `test:python`.
- No other dependency was added; the browser tests use an injected fake
  WebSocket and require no browser automation package.

`.gitignore` now excludes `__pycache__/`, `.pyc`, `.venv/`,
`tools/gesture_control/.venv/`, `tools/gesture_control/models/*.task|*.part`,
and `tools/gesture_control/logs/`.

## 13. Verification evidence

Commands run in `D:\Projects\monkey-sling-cv`:

| Command | Result |
|---|---|
| `npm run build` | Pass; 94 modules; JS 700.82 kB, CSS 15.70 kB; only the existing chunk-size advisory |
| `npm test` | 41/41 tests in 6 files |
| `python -m unittest discover -s tests -t .` (venv, tools/gesture_control) | 39/39 in ~1.3 s |
| `python gesture_test.py --selftest` | 39/39, no camera |
| `python download_model.py` | Reuses model, prints size + SHA-256 |
| `pip list` | mediapipe 1.1.1, numpy 2.5.4, opencv-contrib-python 5.0.0.93, websockets 15.0.1 |

TypeScript test coverage (Vitest):

- `gestureProtocol` 8: valid messages, extra fields, wrong version/service,
  sequence/phase/gesture/range checks, booleans/strings, malformed/oversize,
  reset serialisation.
- `GestureInputClient` 9: handshake, fatal malformed, manual retry, state before
  hello/binary/duplicate hello, stale sequence, reset gating, handshake
  timeout+retry, unexpected-close reconnect/sequence reset, explicit disconnect.
- `GestureInputAdapter` 10: begin once/stream, never launch from state, final
  draw before one release, ignored release, cancel suppression until
  non-PULLING, missing-release cancel, refused begin, `cancelActive`, idle
  frames, telemetry zeroing.
- `gestureMapping` 5: power/steering/vertical signs, clamps, non-finite.
- `InputModeManager` 4: default, notifications, no-op same mode, unsubscribe.
- `gestureIntegration` 5: scripted release = exactly 1 launch;
  pull→cancel→release = 0; pull→IDLE→release = 0; app cancel blocks release;
  stale sequences.

Python test coverage (39): state machine engage/release, weak pull, cancel/reset,
steering direction/clamp/deadzone, vertical flag, peak-power/latest-aim
regression, finger-spread aim stability, tracking loss exactly once, edge
cancel, invalid baseline; protocol outbound fields/sanitisation, inbound reset,
malformed/oversize/version; service hello/state/sequence, bad origin 1008,
reset forwarding, malformed 1008, replacement 1013, last-disconnect reset.

Real browser validation (headless Chrome via CDP, local Vite):

Scripted v1 server (no camera) — **11/11**:

1. App boots pointer/side, 0 shots.
2. Real pointer drag fires exactly 1 shot (draw ratio 0.846).
3. Isometric switch settles; 4. Side switch settles.
5. Gesture client connects and handshakes.
6. Scripted fist pull + release = exactly 1 launch.
7. Cancel scenario + camera switch mid-pull = no additional shots.
8. Gesture mode stays connected, external input on, no error.
9. Adapter idle after cancel/idle frames.
10. Pointer mode disconnects and hides telemetry.
11. No uncaught page exceptions/console errors.

Real Python service + camera — **7/7**:

- Handshake accepted, service/camera fields correct, `Camera 0 · live`.
- Live state stream reaches the panel (seq 4 → 15, Waiting/No hand).
- No ammo spent by an unattended stream.
- Pointer mode disconnects cleanly.
- No page errors.
- Actual fist/pull/release by a human was not performed (see Section 14).

Screenshots are committed under `docs/screenshots/cv/`.

## 14. Limitations, completion status, and remaining work

Completion matrix:

| Area | Status |
|---|---|
| Game preserved (M1–M5) and buildable | **Complete** |
| Python service + recognizer core + protocol | **Complete** |
| Browser client/adapter/UI/lifecycle | **Complete** |
| Calibrated 3-axis math, calibration profile, 3D launch | **Complete (automated)** |
| Automated tests + build (CV-2 counts) | **Complete** |
| Real camera service handshake/state stream | **Complete (CV-1)** |
| Human three-axis gesture → calibrated launch | **Partial — not performed** |
| Real-person profile calibration | **Partial — not performed** |
| macOS/Linux, Firefox/Safari, long sessions | **Not tested** |
| Physical latency/comfort across users/lighting | **Not tested** |

Remaining manual acceptance (CV-2; requires a camera and a person): see the six
steps in Section 0. The CV-1 acceptance list below is retained as history and
is superseded by those three-axis checks.

Known limitations:

- Relative palm-size depth is a proxy; orientation, lighting, camera distance,
  and hand shape affect the calibrated profile.
- Smoothing adds a short lag to rapid depth/aim changes by design.
- Single hand, single browser client, no identity/anti-spoofing.
- Guided calibration validates ranges but not user technique or consistency.
- The service is a loopback developer tool; no TLS/auth because it binds
  loopback and accepts only `reset`/`calibrate`.
- Cross-platform and non-Chrome behavior are unverified.
- The original repository contains untracked IDE metadata (`.qoder/`) that this
  work did not create intentionally and did not delete. No tracked game file
  changed.

No known code-level blockers remain. The CV-2 implementation is complete in
code and automated tests; live human three-axis acceptance and real-profile
calibration are not claimed, so the overall status is **PARTIALLY COMPLETE**.

## CV-4 addendum — whole-system audit (2026-12-05)

Status: **AUTOMATED CHECKS PASS; LIVE WEBCAM/HARDWARE STILL NOT TESTED.**

Scope: every CV module plus the browser input/gameplay/rendering path, with the
CV-3b inverse behaviour treated as the baseline. No rendering, physics, level,
or scoring tuning was changed.

### Findings and fixes

1. **Vertical inverse contract was incomplete (gameplay correctness).** Pulling
   up only flattened the arc to 0°, so the brief's "pull up launches down" could
   not happen. The pitch map is now piecewise around a fixed 16° neutral:
   steeringY 0 → 16°, +1 → 32°, −1 → −8°. Positive (down-pull) aim is byte-for-byte
   the old mapping, so no previously tuned shot changed; the missing half of the
   inverse relationship was added and is asserted in world velocity.
2. **Preview could busy-loop during shutdown (reliability).** After
   `PreviewHub.stop()`, a connected MJPEG handler kept re-sending the last JPEG
   as fast as the socket accepted it, because `wait()` returned the cached frame
   instead of signalling the stop. `wait()` now returns `(version, None)` once
   stopped and the handler ends the stream. Covered by
   `test_stop_ends_an_active_stream`.
3. **One native recognition error killed the whole service (reliability).** The
   capture loop had no guard around MediaPipe, so a single transient exception
   terminated the worker and the browser saw "Not running" until a manual
   restart. Failed frames are now skipped without being fed to the state machine
   (a phantom "no hand" would cancel a live pull), and only
   `recognition_error_limit` (30) consecutive failures stop the service with an
   actionable error. Covered by two `VisionWorker` tests.
4. **Preview stayed dead after a service restart (reliability).** A restarted
   service announces the same `previewUrl`, so the panel's `<img>` never
   re-requested the stream. `setHello()` now clears the stream before re-arming
   it, so reconnect always produces a fresh MJPEG request.
5. **Per-contact allocation in production (performance).** `GameApp` recorded
   every collision start/end into the debug ring on every platform. The log is
   now DEV-only; hit feedback and gameplay are unchanged.
6. **Dead code with a double-free footgun (maintainability).** `Monkey.dispose()`
   was never called and would have removed a body that `GameApp.teardownLevel()`
   already owns. Removed with a comment naming the real teardown owner.
7. **Duplicated pitch math (maintainability).** The panel recomputed the pitch
   angle from the config with its own formula. Both the panel and
   `mapGestureToAim` now call `pitchDegForSteering()`, so the displayed angle
   cannot drift from the shot.
8. **Python degree config was partly dead/duplicated.** `CV_CONTROL_CONFIG`
   pitch limits are documented as mirroring `CVAimConfig.ts` (the lab overlay
   reads them); the neutral angle was added so the three values stay meaningful.
9. **One Euro filter skipped smoothing on its second sample (correctness).**
   `OneEuroFilter` never stored the timestamp of its first sample, so the next
   sample was integrated with a dt of the whole monotonic clock (~10^5 s).
   That made the adaptive cutoff ineffective and passed the second frame through
   99.8 % unfiltered — exactly the frame right after every tracking
   re-acquisition, when MediaPipe is most likely to jump. The frame clock is now
   initialised with the first sample, and
   `test_second_sample_is_smoothed_at_the_real_frame_interval` pins it.

### Measured CPU cost (this machine, CPU-only)

`python benchmark.py --frames 300` at 1280x720 (no camera, no MediaPipe):

| Stage | Mean | Median | p95 |
|---|---|---|---|
| `classify_shape` | 0.013 ms | 0.013 ms | 0.014 ms |
| `GestureProcessor.update` | 0.022 ms | 0.021 ms | 0.024 ms |
| frame copy | 0.470 ms | 0.461 ms | 0.569 ms |
| mirror (`cv2.flip`) | 0.700 ms | 0.670 ms | 0.827 ms |
| `annotate_frame` | 2.191 ms | 2.148 ms | 2.703 ms |
| `encode_jpeg` | 1.506 ms | 1.432 ms | 1.946 ms |

The pure control path is ~0.04 ms per frame, i.e. irrelevant next to inference.
Preview annotation + encoding costs ~3.7 ms and runs at 15 Hz (≈5.5 % of a
30 fps budget on average), so it was **not** moved off the capture thread: the
offload would add a frame copy and cross-thread handoff to save ~1.8 ms/frame
average. Camera capture, MediaPipe inference, and GPU frame time could not be
measured without hardware and are not claimed.

### Verification

| Check | Result |
|---|---|
| Python `unittest` | 105/105 |
| TypeScript Vitest | 51/51 |
| `npm run build` | Pass (95 modules, chunk-size advisory only) |
| `benchmark.py` | Pass |
| Simulated interaction probe (corners, four axes, depth, 5 throws, partial, tracking loss) | Pass |
| Browser end-to-end (headless Chrome, scripted gesture, real Rapier) | Pass — see below |
| Live webcam / human interaction / GPU profiling | **Not performed** |

Browser end-to-end: the dev build booted with no page exceptions, then a scripted
80 % power pull **left and up** (steeringX +0.8, steeringY −0.9) was applied
through `SlingshotController.beginGestureAim/updateGestureDraw/releaseGestureAim`.
Result: aim pitch −5.6°, yaw +17.6°; the actual Rapier rigid body's `linvel`
was `(32.254, −3.318, +10.232)`, identical to `mapGestureToAim().velocity`;
exactly one shot was spent (HUD `1 / 5`), state `reloading`, status `playing`,
26 bodies, and no console errors. This closes the previous "actual projectile
direction" gap for the browser path (but still uses synthetic gesture input, not
a camera).

The interaction probe drives the real `GestureProcessor` with synthetic 21-point
hands: fist engages at all four frame corners; left/right and up/down pulls
produce inverse steering; power rises monotonically 0.00 → 0.22 → 0.50 → 0.78 →
1.00 as the palm shrinks; five consecutive grab/pull/open cycles each emit
exactly one RELEASE; a PARTIAL hand during a pull never releases; short tracking
loss (< 0.35 s) keeps the pull and long loss emits CANCEL; an open hand with no
push returns to IDLE without a shot.
