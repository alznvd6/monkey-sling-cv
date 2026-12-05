# Development Milestones

## M1 - 3D foundation (complete)
- [x] Three.js scene, renderer, resize handling, and lighting
- [x] Stylized tropical test environment
- [x] Side, isometric, and orbit camera modes
- [x] First-person POV camera mode

**Implemented**
- `core/Renderer.ts` configures antialiasing, color management, ACES tone mapping, pixel-ratio clamping, PCF shadows, and `ResizeObserver`-driven resizing.
- `core/GameLoop.ts` runs a fixed 1/60 s update with variable-rate rendering, clamps long frames, and guarantees a single animation loop. Frame deltas are clamped to a positive window so a backwards or stalled `requestAnimationFrame` timestamp cannot drain the accumulator and silently stop the fixed-step update.
- `camera/CameraController.ts` owns preset switching, smooth 0.9 s transitions, and damped `OrbitControls` for orbit mode only. Camera state never feeds back into world state.
- `camera/cameraPresets.ts` defines the four presets: side, isometric, orbit, and a POV eye behind the slingshot aimed down the play lane at the target fort.
- `world/createEnvironment.ts` builds the procedural island, gradient sky dome, animated ocean, palms, rocks, bushes, grass, flowers, clouds, distant islands, and lighting.
- `world/createLevel.ts` builds the slingshot, coconut projectile, stone-and-wood fort, crates, banner, and clearings from the data-driven `LEVEL_1_1` config.
- `ui/HUD.ts` and `ui/CameraSelector.ts` overlay the canvas with the title, level, shots, score, and active camera state.
- Static shadows are rendered once and reused; M2 should refresh them when dynamic bodies move.

**POV notes**
- The POV eye sits 5.6 units behind and slightly to the right of the slingshot
  (`-18.6, 5, 2` looking at `11, 3.9, 0`), so the fork, stretched band, and loaded
  coconut hold the left foreground while the fort stays centred. A raycast sweep over
  the fort's camera-facing face found no slingshot occlusion. Orbit is never enabled in
  POV, so the framing is stable.
- Procedural forearms and hands were prototyped and removed: at the depth needed to keep the fort visible the grips sit behind the coconut or the fork base, and in the air they read as floating props. The milestone only asked for them where practical.

**Verification**
- `npm run build` passes (TypeScript + Vite; one chunk-size advisory for the Three.js/Rapier bundle).
- Headless Chrome (CDP) run at 1920x1080, 1600x900, 1366x768, 1280x720, and 820x1000:
  every mode activates exactly one button and settles on its preset, the slingshot and
  fort stay inside the frame at desktop sizes, and there are no page exceptions or
  console errors.
- All 12 camera transitions settle exactly on the target preset without changing the
  canvas, scene graph, or level entities; OrbitControls is enabled only in orbit mode.
- Orbit drag and wheel zoom were exercised with real input events; resize while POV is
  active re-applies adaptive framing.
- `game.stop()` removes all canvas/UI nodes and stops the loop; reload starts cleanly.
- Isometric elevation is 32.9 degrees; side, isometric, and orbit are perspective
  cameras (orthographic side view was preferred but not required for M1).
- Reference screenshots: `docs/screenshots/m1/`.
- M1 uses procedural primitives only. No physics is simulated yet.

## M2 - Physics foundation (complete)
- [x] Initialize Rapier 3D
- [x] Add ground, projectile, and test rigid bodies
- [x] Synchronize physics transforms to Three.js

**Implemented**
- Rapier 3D `0.21.0`, one lazily-initialised WASM module and one guarded `World` per page.
  Gravity `(0, -9.81, 0)`, fixed `1/60 s` timestep, solver iterations `8`.
- `core/GameLoop.ts` integrates physics inside its existing fixed-step update (accumulator,
  bounded substeps, clamped frame delta); rendering stays variable-rate in a single loop.
- `physics/PhysicsWorld.ts` owns the world, event queue, fixed ground cuboid (top at
  `GROUND_Y = 1.4`) and collision dispatch; `physics/PhysicsConfig.ts` centralises gravity,
  timestep, solver, ground and material values.
- `physics/CollisionGroups.ts` defines packed membership/filter groups (ground, structure,
  projectile; environment/monkey reserved). Decorative scenery has no physics.
- `entities/DestructibleBlock.ts` builds per-piece cuboid bodies from the visual world
  transform; the stone foundation and front step are fixed, the other 19 pieces dynamic.
- `entities/Projectile.ts` builds a CCD ball coconut (radius `0.42`, mass ≈ `139.65 kg`).
- `physics/PhysicsSync.ts` re-parents dynamic visuals under an identity physics root
  (avoiding double-applied target yaw), copies Rapier poses each step, and supports reset
  and unregister-on-dispose.
- `physics/PhysicsDebug.ts` is a dev-only T/R test launcher; `window.__debug` is dev-only.

**Verification** (`docs/M2_RESUME_REPORT.md`, `tmp/m2-verify-results.json`)
- Structure stable ≥10 s (max displacement 0, all asleep), gravity/ground fall stops and
  sleeps, projectile + CCD impacts register, top crate and plank are knocked off on impact,
  zero sync drift, all four cameras settle on their presets, reset/stop/reload leak no
  bodies, no console errors or exceptions.
- Screenshots: `docs/screenshots/m2/`.
- Deviations: monkey targets are M4 (none exist yet); the loaded pouch coconut is a static
  visual until the M3 launch mechanic.

## M3 - Slingshot mechanics (complete)
- [x] Pointer drag input
- [x] Launch force and release behavior
- [x] Trajectory preview

**Implemented**
- `gameplay/LevelState.ts`: ammo + phase machine (`ready/aiming/launched/reloading/out-of-ammo`).
- `gameplay/SlingshotController.ts`: Pointer Events drag with camera-aware mapping, forgiving
  ray-sphere pick, capture-phase orbit lock, draw constraints, real Rapier launch, reload
  timer, cancel/cleanup paths.
- `gameplay/TrajectoryPreview.ts`: dotted ballistic preview sampling the same velocity vector
  as the launch (`p(t) = p0 + v0 t + 0.5 g t²`); preallocated geometry, disposed on stop.
- `entities/createSlingshot.ts`: exposes measured anchors and `setPouch()`; bands are reusable
  stretched cylinders (no geometry rebuild while dragging).
- `ui/HUD.ts` + CSS: bottom-centre draw/power meter shown only while aiming.
- `camera/CameraController.ts`: `lockInteraction()` so a draw never rotates orbit.
- Same launch vector drives preview and projectile; firing spends a shot and reloads after
  `0.35 s`. Camera switches/blur/pointercancel abort a draw without spending ammo.

**Verification** (`docs/M3_RESUME_REPORT.md`, `docs/screenshots/m3/`)
- Side, isometric, orbit, and POV all grab, draw, show the preview + power meter, launch, and
  reload; ammo counts down `5 → out-of-ammo`.
- Full draw launches at ~`39.9 m/s` matching the drawn direction; a well-aimed shot moves
  several fort bodies (max displacement `5.68 m`) — M2 destruction preserved.
- Orbit input is disabled during a draw (`controls.enabled === false`) and restored on release;
  camera switch mid-aim cancels cleanly; blur cancels with no shot spent.
- `R` resets shots, launched projectiles, and fort; `T` test launcher still works. No console
  errors or exceptions. `npm run build` passes.

## M4 - Gameplay (complete)
- [x] Destructible wooden and stone blocks
- [x] Monkey targets
- [x] Shots, scoring, win/loss, and restart flow

**Implemented**
- `entities/Monkey.ts`: data-driven capsule targets on the `MONKEY` collision layer with
  explicit `ACTIVE/HIT/FALLING/DEFEATED` states. Elimination requires falling `2 m` below
  spawn or `3.4 m` of horizontal displacement; contact alone only shows a hit reaction.
  Defeat is reported exactly once and greys the model.
- `gameplay/TargetManager.ts`: stable target ids, active/defeated counts, at-most-once
  defeat events; independent of rendering and UI.
- `gameplay/Scoring.ts`: documented formula
  `defeated × pointsPerMonkey + unusedShots × unusedShotBonus` (bonus on victory only),
  once-per-monkey awards, finalise-once bonus, and per-level star thresholds.
- `gameplay/GameSession.ts` + `LevelState` status: `loading/ready/playing/resolving/
  victory/defeat`. Aiming is refused when finished; victory and defeat wait for the last
  projectile and collapsing structure to settle (7 s hard cap).
- `world/levels.ts` + `createLevel(config)`: three data-driven levels (`1-1`, `1-2`, `1-3`)
  with 3/4/5 monkeys, 5/5/6 shots, and authored star thresholds.
- `GameApp`: per-level build/teardown (blocks, monkeys, session, slingshot), camera reset to
  side, session-best preservation, Next/Retry progression, dev-only debug helpers.
- `ui/HUD.ts`: level, shots used/max, targets defeated/total, score, power meter.
- `ui/ResultOverlay.ts` + CSS: single victory/defeat card with stars, score, targets, shots
  left, Replay, and conditional Next Level; buttons guard against double activation.

**Verification** (`docs/M4_RESUME_REPORT.md`, `docs/screenshots/m4/`)
- Finalization run: 54/54 assertions pass, zero console errors, including world-space
  facing, POV full-draw range, scoring, victory/defeat, progression, Retry, and touch input.
- Headless Chrome (CDP), 1280x720: 56 assertions in the original M4 pass.
- All three levels load with visible monkeys, correct counts, and reset state; a single
  ground collider and body counts match level contents, with no duplicates after Retry.
- Real side-view drag shows preview + power, consumes a shot, sets `playing`, and moves the
  fort. POV vs. side mapping still works; camera switch mid-aim cancels without spending ammo.
- Scoring: defeat awards once (duplicate drop leaves score unchanged); victory score equals
  `monkeys × 1000 + unusedShots × 250`; stars match thresholds; defeat has no bonus/stars.
- Progression: Next advances to 1-2, ammo exhaustion resolves to defeat, Retry reloads the
  same level, and the final level shows "All Levels Complete" with Play Again only.
- `npm run build` passes (one chunk-size advisory only).

**Finalization (2026-12-02) — USER-APPROVED WITH ACCEPTED VISUAL LIMITATION**
- **M4 is approved by the user on 2026-12-02 with the documented POV exception below.**
- Monkeys face the shooter in every placement: world forward `(-1, 0, 0)`, dot with the
  direction to the slingshot `1.0000`, visual/body yaw agreement `1.0000` (12/12 monkeys).
- Directional crate fronts face `-X` (`dot 0.9759..0.9968`); symmetric blocks untouched.
- POV eye finalized at `(-22, 6.1, 0)`; a 230 px drag reaches 100% draw and stays inside
  1280x720. Bands, pouch, power meter, preview, and real launch verified.
- One full-draw side shot moved 4 blocks by up to `6.09 m`, defeated all 3 monkeys, and
  logged 29 monkey/structure contacts with zero projectile/monkey contacts — falling
  blocks eliminate targets. Victory `4,000`, defeat `0`, final level `6,500`, Retry clean.
- Level 1-1/1-2/1-3 load, reset, and tear down without duplicate bodies or UI. Touch input
  and all four cameras work. `npm run build` passes.
- Screenshots: `docs/screenshots/m4/final/` (`01–10` required, `11–12` monkey close-ups).
- **User-Accepted Visual Limitation (not a passed check):** the rearmost monkey is
  partially hidden behind the centre crate in the centred POV. The "all monkeys visible
  in POV" criterion did not pass and is not claimed as verified; the user explicitly
  accepted this exception. The monkey is only ~0.35 m behind the crate, so no practical
  first-person camera offset can expose it, and moving a target/crate is out of scope.
  All monkeys are visible in Side/Isometric/Orbit. All other M4 criteria pass with no
  blocking defects; M5 is next.

## M5 - Level Design Expansion & Gameplay Content (complete)
- [x] Expand playable areas and add multiple independent structures
- [x] Add varied obstacles, bridges, mixed wood/stone, elevated platforms
- [x] Distribute 23 monkeys across five levels with fair reachability
- [x] Preserve 1-1/1-2/1-3 and add 1-4 Split Structures and 1-5 Large-Scale Challenge
- [x] Keep levels data-driven with reusable structure definitions
- [x] Validate physics stability, all cameras, scoring, stars, and level lifecycle

**Implemented**
- `world/levelParts.ts`: reusable world-space builders (`plinth`, `stoneGate`,
  `woodTower`, `crateStack`, `crate`, `wall`, `bridge`, `block`, `monkeyAt`) that convert
  authored coordinates through the existing target pivot/yaw. `levels.ts` composes five
  levels from these builders instead of hardcoding piece arrays.
- Final catalogue: 1-1 (5 shots, 3 monkeys, 21 pieces), 1-2 (5, 4, 27), 1-3 (6, 5, 25),
  1-4 (6, 5, 29), 1-5 (8, 6, 45). Base bodies/colliders 25/32/31/35/52.
- `createLevel.ts` computes `level.bounds` from pieces, slingshot, monkey headroom, and
  each level's new `playableArea`. `CameraController` uses those bounds for Side,
  Isometric, and Orbit; POV and all gameplay systems are unchanged.
- New layouts add bridge groups, stone gates, wood towers, crate stacks, walls, and
  raised plinths while preserving all M1–M4 mechanics.

**Verification** (`docs/M5_RESUME_REPORT.md`, `docs/screenshots/m5/`)
- Real-projectile CDP playtest at 1280×720 cleared all five levels with 3 stars:
  1-1 3/5 (3,500), 1-2 3/5 (4,500), 1-3 3/6 (5,750), 1-4 4/6 (5,500),
  1-5 6/8 (6,500). Zero runtime errors.
- 10 s untouched stability per level: zero AABB overlaps, exact body/collider counts,
  all dynamic bodies asleep, max settling drift 0.0248 m. No frozen structures.
- Lifecycle: Replay, Next Level, mid-flight reset, defeat from ammo exhaustion (0 stars),
  and final-level Play Again all verified; 15 consecutive loads showed no duplicate
  bodies, colliders, or level groups.
- All four cameras exercised on all five levels. Side/Isometric/Orbit frame the growing
  bounds; POV keeps its first-person framing. The M4 user-accepted POV occlusion remains
  unchanged and is not claimed as fixed.
- Screenshots: 18 real captures in `docs/screenshots/m5/` (layout + isometric for each
  level, 1-5 orbit overview, POV aiming, 1-4 chain reaction, and five victory panels).
- `npm run build` passes (existing chunk-size advisory only). Peak 1-5 view: 52 bodies,
  594 draw calls, 147,878 triangles; draw-call reduction is left to M6.

## CV-1 - Hand Gesture Input (implemented; control semantics superseded by CV-2)
- [x] Local Python 3.12/MediaPipe service with a pure, tested state machine
- [x] Versioned loopback WebSocket protocol with validation and reset
- [x] TypeScript client/adapter/panel driving the existing slingshot
- [x] Lifecycle safety across mode, camera, level, outcome, blur, and visibility
- [x] Python, TypeScript, build, scripted-browser, and real-camera validation
- [ ] Human open-palm → fist → pull → release acceptance run

**Implemented**
- `tools/gesture_control/`: `config`, pure `gesture_core`, lazy `vision`,
  protocol v1, gesture service, atomic model downloader, diagnostic lab, and
  39 stdlib tests. Loopback-only, origin-checked, one client, 20 Hz state.
- `src/input/`: strict protocol parser, WebSocket client (handshake, sequence,
  reconnect, fatal-error recovery), adapter with cancel suppression, mapping,
  and mode manager. `src/ui/InputModePanel.ts` exposes mode, connection,
  phase, hand, power, steering, calibration, reset, and errors.
- `SlingshotController`: external-input API reusing the pointer launch path;
  `GameApp` wires CV and cancels draws/resets Python at every boundary.
- 41 Vitest tests, including fake-WebSocket one-launch and zero-launch
  scenarios. `npm run build` passes (94 modules; existing chunk advisory).

**Verification** (`CV_INTEGRATION_REPORT.md`, `docs/screenshots/cv/`)
- Python 39/39, TypeScript 41/41, build pass.
- Headless Chrome with a scripted v1 stream: 11/11 checks; pointer drag fired
  one shot, gesture release fired exactly one, cancel/camera-switch added none.
- Real camera/service: 7/7 checks; handshake, live sequence, panel telemetry,
  no unattended shots, clean pointer return.
- Not yet performed: a human fist/pull/release in front of the real service.
  This is recorded as partial, not claimed as verified. Mac/Linux and
  non-Chrome browsers are untested.

## CV-2 - Calibrated Three-Axis Control (implemented; live human validation outstanding)
- [x] Depth → power: fist moving away increases power; relative palm-size proxy, never absolute Z
- [x] Vertical → pitch: low hand flat, high hand 0–30° ballistic arc
- [x] Lateral → yaw: hand left aims right, hand right aims left, once-mirrored sign
- [x] Guided NEUTRAL/DEPTH/VERTICAL/LATERAL calibration with local, gitignored persistence
- [x] Exact 3D direction/velocity reusing the existing Rapier launch and preview path
- [x] Axis independence, deadzones, smoothing, and diagnostic telemetry
- [x] 61 Python tests, 46 TypeScript tests, and a passing production build
- [ ] Live human three-axis interaction and real-profile calibration

**Implemented**
- Python: `calibration.py` (atomic dimensionless profile, timed session,
  per-axis fallback), robust median palm scale, calibrated axis math normalised
  by the engage baseline, `calibrate` command, profile load/save, optional
  `depthRatio/elevation/lateral/calibrating/calibrationStep/fps/processingMs`.
- Browser: `mapGestureToAim` (`direction = (cos p cos y, sin p, cos p sin y)`,
  speed from power only, pouch offset opposite the shot), controller firing the
  explicit velocity through `fire()`, pitch meter, calibration step, Calibrate
  3-axis button, `?cvDebug=1`.
- Lab: `C` calibration, depth/pitch/yaw overlay, strict "fist away" guidance.
- Calibration completes with `CANCEL`, never a shot; release remains
  exactly-once; profiles are gitignored.

**Verification**
- `npm test`: 46/46; Python `unittest`: 61/61; `npm run build`: pass (95
  modules, chunk-size advisory only).
- Not performed: any live webcam/human three-axis run or real profile
  calibration. Recorded as partial, not claimed complete.

## CV-3 - Full-range interaction, geometry classification, live preview (implemented; live human validation outstanding)
- [x] Diagnose the restricted range: hand-width axis units, 15% centre gate, 3% bbox edge abort, 26% depth saturation
- [x] Frame-normalised axis mapping over the whole usable frame, neutral at the engage point
- [x] Closed fist engages anywhere; no ROI, no centre gate, no edge cancel
- [x] Landmark-geometry OPEN/FIST/PARTIAL/UNKNOWN classifier fused with the MediaPipe label
- [x] One Euro stabilisation plus frame-fraction deadzones; partial hands can never release
- [x] Monotonic calibrated depth→power with a usable operating range
- [x] Inverse lateral and vertical aim (pull left/down → aim right/up, pull up → aim down) and a wider −8…+32° / ±22° launch arc
- [x] Live annotated camera preview (loopback MJPEG) in the Input panel
- [x] 720p/MJPG camera request with read-back reporting
- [x] 101 Python tests, 51 TypeScript tests, passing production build
- [ ] Live human webcam run and real-profile calibration

**Implemented**
- `hand_shape.py`, `filtering.py`, `preview.py`; retuned `config.py`, `calibration.py`
  (profile v2), `gesture_core.py`, `vision.py`, `protocol.py`, `gesture_service.py`.
- Browser: `gestureProtocol.ts` (Partial_Hand, preview URL, tracking fields),
  `GestureInputAdapter.ts` telemetry, `InputModePanel.ts` live preview + gesture
  badge + coordinates, `CVAimConfig.ts` wider arc.
- See `CV_INTEGRATION_REPORT.md` (CV-3 addendum) for root causes, changes,
  tests, and the remaining hardware acceptance list.

## M6 - Visual Polish & Asset Production (next)
- [ ] Final stylized models and materials
- [ ] Effects, audio, animations, and HUD polish
- [ ] Performance and production-build checks
