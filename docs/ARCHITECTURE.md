# Architecture

## Runtime flow

`main.ts` creates `GameApp`. `GameApp` owns the application lifecycle and coordinates the renderer, world, physics, gameplay, camera, and UI modules.

## Module responsibilities

- `core/Renderer.ts`: create/configure the Three.js renderer and handle resizing.
- `core/GameLoop.ts`: run the frame loop and coordinate variable-rate rendering with fixed-step simulation. Frame deltas are clamped into a positive window so clock hiccups cannot stall the accumulator.
- `camera/CameraController.ts`: switch camera modes and handle orbit controls (orbit mode only).
- `camera/cameraPresets.ts`: store the side, isometric, orbit, and POV camera configurations.
- `physics/PhysicsWorld.ts`: initialize and own the Rapier world (one guarded instance per
  page), its event queue, and the fixed ground collider; dispatch collision events.
- `physics/PhysicsConfig.ts`: central gravity, timestep, solver, ground and material
  tuning (re-uses the game loop's timestep constants).
- `physics/CollisionGroups.ts`: packed Rapier interaction groups for ground, structure,
  projectile, and monkey layers (environment reserved).
- `physics/PhysicsSync.ts`: synchronize Three.js objects with Rapier rigid bodies, report
  world quiet, and re-parent visuals for safe disposal.
- `physics/PhysicsDebug.ts`: dev-only T/R test launcher (not shipped).
- `world/createEnvironment.ts`: build reusable island/environment elements.
- `world/createLevel.ts`: construct a level from a `LevelConfig` (pieces, monkeys, scoring),
  compute world bounds, and apply the target pivot/yaw transform.
- `world/levelParts.ts`: reusable world-space builders for plinths, gates, towers,
  crate stacks, walls, bridges, loose blocks, and monkey placement.
- `world/levels.ts`: the data-driven level catalogue (1-1 … 1-5).
- `entities/`: reusable slingshot, projectile, block, and monkey entities.
- `gameplay/`: slingshot input/launch, trajectory preview, level state, target tracking,
  scoring, and outcome session.
- `ui/`: HUD, camera selector, and the victory/defeat result overlay.

## Important design constraints

- Physics owns dynamic object transforms; rendering mirrors them.
- Camera controls are presentation-only and must not change the simulation.
- Level content should be data-driven.
- Use a fixed physics timestep and clean up all allocated resources.

## Physics simulation (M2)

- Each fixed update runs, in order: `physics.step()` → `PhysicsSync.sync()` → presentation
  (environment animation, camera). Rendering happens at variable rate; nothing else steps
  the world, so there is exactly one physics clock.
- Rapier `0.21.0`, gravity `(0, -9.81, 0)`, `dt = 1/60 s`, solver iterations `8`, up to 8
  substeps per frame with a clamped `0.1 s` frame delta.
- The ground is a single fixed cuboid whose top face sits on `GROUND_Y`; the ocean is not a
  collider. Decorative scenery has no collider.
- Dynamic rigid bodies are synced by detaching their visual from the authored parent and
  attaching it under an identity `physics-root`, so Rapier's world-space pose maps directly
  to the visual's local pose and the target group's `-90°` yaw is never applied twice.
- Collision events are drained in `PhysicsWorld.step()` and dispatched to listeners; they
  are kept separate from scoring/progression.
- `window.__debug` and the T/R test launcher exist only in dev builds.

## World coordinates

- X is the horizontal gameplay direction; the projectile travels toward positive X.
- Y is up. The grassy island plateau is `GROUND_Y = 1.4`; level pieces store their Y
  relative to that plane. The sea surface is below 0.
- Z is depth; the play lane is `z = 0`.
- Slingshot at `x = -13`, target fort centred on `x = 11`, level XZ origin roughly `(0, 0)`.

## Camera presentation

One `PerspectiveCamera` serves all four modes. `CameraController` interpolates position,
look-at target, and FOV over 0.9 s with cubic easing, and only enables `OrbitControls`
while orbit is active. Fixed compositions use `adaptive` FOV: below 16:9 the vertical
FOV widens (capped at 74 degrees) so the slingshot and fort keep their horizontal framing
in narrow windows. Since M5, Side, Isometric, and Orbit also adapt their look-at centre
and distance to the current level's world bounds (POV stays fixed).

| Mode | Composition |
|---|---|
| Side | Perpendicular to the lane, both gameplay objects fully framed |
| Isometric | ~48 degrees azimuth, ~33 degrees elevation, whole level visible |
| Orbit | User-controlled rotation and zoom with clamped distance and polar angle, no pan |
| POV | Eye 9 units behind the slingshot looking down the lane at the fort; fork in the foreground, target unobstructed, and the full downward draw stays inside the frame |

## Slingshot gameplay (M3)

- `gameplay/LevelState.ts` holds ammunition and the interaction phase
  (`ready → aiming → launched → reloading → ready | out-of-ammo`). It is pure state; the
  controller drives transitions, and the HUD/controller read from it.
- `gameplay/SlingshotController.ts` owns pointer input, draw constraints, launch, reload,
  and cleanup.
- `gameplay/TrajectoryPreview.ts` renders a dotted ballistic preview that samples the exact
  launch velocity, so preview and shot cannot disagree.
- `gameplay/SlingshotConfig.ts` centralises every draw/launch constant.
- `entities/createSlingshot.ts` exposes measured anchors and `setPouch(local)`. The two bands
  are reusable cylinder meshes re-oriented/scaled to the moving pouch each frame; no
  geometry is rebuilt while dragging.

### Anchors (slingshot-local, group at `(-13, GROUND_Y, 0)`)

| Point | Local | World |
|---|---|---|
| Pouch cup rest | `(-1.18, 2.62, 0)` | `(-14.18, 4.02, 0)` |
| Launch anchor (projectile centre) | `(-1.14, 2.86, 0)` | `(-14.14, 4.26, 0)` |
| Fork tips | `(0, 3.154, ±1.095)` | `(-13, 4.554, ±1.095)` |

### Input and camera-aware mapping

Pointer input uses Pointer Events. A capture-phase `pointerdown` does a forgiving
ray-vs-sphere pick on the loaded coconut (`radius + 0.45`); on a hit it captures the
pointer and disables orbit input before `OrbitControls` sees the event. On release with a
draw at or above `minDraw`, the shot fires; otherwise the pouch returns to rest.

| Camera | Mapping |
|---|---|
| Side / Isometric / stable Orbit | Raycast the pointer onto the lane plane `z = 0`, delta-based from the grab point. Vertical ray parallelism (`|dir.z| < 0.28`) demotes Orbit to virtual. |
| POV / degenerate Orbit | Virtual: vertical screen drag sets draw and a fixed ~10° launch pitch; horizontal drag sets small lateral yaw. Needed because the firing axis points into the screen. |

### Draw constraint and launch

- Raw offset is clamped: back distance `0..2.4`, vertical `-0.95..0.7`, lateral `±0.5`,
  then capped to a `55°` pitch / `18°` yaw cone around `+X`, then to `maxDraw` magnitude.
- `drawRatio = |offset| / maxDraw`; speed `= 10 + ratio · (40 − 10)` m/s.
- Launch velocity is `normalize(rest − current) · speed`. The same vector feeds both the
  preview and the `DynamicProjectile` (CCD ball), so predicted and real paths match.
- Firing spends one shot and starts a `0.35 s` reload before the next coconut loads.

### Edge cases handled

- `pointercancel`, window `blur`, and tab hide abort the draw without spending a shot.
- Switching camera modes cancels any active aim before the transition begins.
- Resize during aim re-maps against the live camera/rect; orbit rotation is locked while
  drawing and restored on release.
- Out-of-ammo state rejects further grabs; `R` (dev) resets shots, launched bodies, and
  the fort.

### Tuning note (projectile mass)

The projectile keeps the M2 gameplay mass (radius `0.42`, density `450` → ≈ `139.65 kg`).
This is a stylised gameplay value chosen so a full-power draw reproduces the verified M2
impact; it is not literal coconut mass. A full draw (40 m/s) matches the M2 test impulse and
still topples the fort.

## Gameplay, targets, and progression (M4)

### Monkey targets

- `entities/Monkey.ts` creates a stylised capsule body on the `MONKEY` collision layer
  (collides with ground, structure, projectiles, and other monkeys). Its visual is a
  procedural cartoon monkey; Rapier owns its transform like every other dynamic body.
- Placement is data-driven: `LevelConfig.monkeys` lists `{ id, position, facing? }`.
  `GameApp` maps the authored point through the level target's world matrix so the feet land
  on the platform top. `Monkey.ts` contains no level-specific coordinates. When level data
  omits `facing`, `GameApp` derives it with `yawToward(feet, slingshotPosition)`; the
  constructor applies that same yaw to the visual and the Rapier body.
- States are explicit: `ACTIVE → HIT → FALLING → DEFEATED` (HIT may recover to ACTIVE).
  A projectile contact calls `markHit()` for feedback only; a light touch never eliminates.
- Defeat requires displacement: the body centre falls `2.0 m` below spawn or moves `3.4 m`
  horizontally. `Monkey.update()` returns `true` exactly once per monkey, on the transition
  to `DEFEATED`, and applies a grey "knocked out" material.

### Objective tracking and scoring

- `gameplay/TargetManager.ts` owns the level's monkeys, counts defeated/remaining, and
  emits at-most-once defeat events keyed by the stable level id. It never reads visual names.
- `gameplay/Scoring.ts` documents and implements:
  `score = defeatedMonkeys × pointsPerMonkey + unusedShots × unusedShotBonus` (bonus on
  victory only). `ScoreKeeper` awards each monkey id once and finalises the bonus once.
- Stars come from per-level score thresholds (`LevelConfig.scoring.stars`), so the rating
  reflects efficiency with ammunition, not merely winning. Thresholds are authored so the
  maximum score (all monkeys + all shots unused) grants three stars.

### Level status and outcome

- `gameplay/LevelState.ts` keeps the M3 interaction phase and adds a level status:
  `loading → ready → playing → resolving → victory | defeat`. `canAim` requires a playable
  status and available ammo, so aiming is refused after the level is over.
- `gameplay/GameSession.ts` polls targets each fixed step and decides the outcome. Victory
  waits for all projectiles to stop being active and for the world to be quiet (with a hard
  `7 s` cap). Defeat is only considered after ammo is exhausted and waits for the same
  settled condition. Neither can fire while the structure is still collapsing.
- Restart/reload constructs a fresh `LevelState`, `TargetManager`, `ScoreKeeper`, and
  `GameSession`; per-level score is reset while the session best score is retained.

### Level catalogue, loading, and teardown

- `world/levels.ts` defines five data-driven levels built through `world/levelParts.ts`
  (see the M5 catalogue below), each with its own structures, monkey placement,
  `playableArea`, ammo, and star thresholds.
- `GameApp.loadLevel(index)` builds the level group, block bodies, monkeys, and gameplay
  systems, resets the camera to the side view, and refreshes the HUD.
- `GameApp.teardownLevel()` disposes the session and slingshot (including launched
  projectiles and the trajectory preview), re-parents synced visuals under the old level
  group, unregisters every level entity from `PhysicsSync`, removes every level body from
  the Rapier world, then disposes the level group. The environment, ground collider, and
  UI survive, so repeated loads do not duplicate or leak bodies. Button handlers are
  disabled while a transition is pending, so Next/Retry cannot reload twice.

### UI

- `ui/HUD.ts` shows level, shots used/max, defeated/total targets, score, and the draw meter.
- `ui/ResultOverlay.ts` is a single reusable card: victory shows stars, score, targets, shots
  left, Replay, and (when another level exists) Next Level; defeat hides stars and offers
  Retry. One overlay exists for the whole session, so overlays never stack. Camera controls
  remain usable because the overlay only covers the canvas area it occupies.

## Level expansion and bounds (M5)

### Authoring model

Levels are authored in world coordinates and converted once through the target
pivot `(11, 0)` and yaw `-PI/2` inside `world/levelParts.ts`. `x` is the firing
direction, `y` is metres above the `GROUND_Y = 1.4` plateau, and `z` is depth.
Builders return ordinary `LevelPiece` data, so `createLevel`, `DestructibleBlock`,
and `PhysicsSync` keep their M2 contracts.

Reusable builders: `plinth` (fixed base), `stoneGate` (tapered pillars, wood
crossbeam, planks), `woodTower` (stacked body with an overhanging platform),
`crateStack`, `crate`, `wall`, `bridge` (plank on equal-height supports),
`block` (single material cuboid), and `monkeyAt` (target on a measured top).

### Final catalogue

| Level | Shots | Monkeys | Pieces | Base bodies/colliders | Structure summary |
|---|---|---|---|---|---|
| 1-1 Expanded Beginner | 5 | 3 | 21 | 25 | Central stone gate + crate, left crate stack, right wooden outpost |
| 1-2 Multi-Structure | 5 | 4 | 27 | 32 | Central gate, left tower pair joined by a bridge, right tower, wall |
| 1-3 Mixed Materials | 6 | 5 | 25 | 31 | Taller gate + crate, side towers, protective wall, crate chain |
| 1-4 Split Structures | 6 | 5 | 29 | 35 | Left 3-segment tower pair + bridge, right gate, central crate outpost |
| 1-5 Large-Scale Challenge | 8 | 6 | 45 | 52 | West tower pair + bridge, central keep + crate, east tower, rear gate |

The five levels hold 23 monkeys in total. Dynamic bodies are never frozen to
pass stability; all structures rest on plinths or exact platform tops and fall
asleep after settling.

### Bounds and cameras

`createLevel` computes `level.bounds` from piece AABBs, the slingshot, monkey
headroom, and the optional `playableArea` corners, then expands by `0.4`.
`GameApp.loadLevel()` calls `cameraController.setLevelBounds(level.bounds)`.
Side, Isometric, and Orbit derive their centre and distance from those bounds;
Orbit keeps its user rotation/zoom and enables `OrbitControls` only in orbit
mode. POV keeps the fixed `(-22, 6.1, 0)` eye, FOV 60, and virtual drag mapping,
so camera framing still cannot affect physics or gameplay.

### Verification

Five levels were cleared with real pointer drags and real Rapier projectiles
(3/3/3/4/6 shots, 3 stars each). The untouched 10 s smoke run reports zero AABB
overlaps, exact body/collider counts, all bodies asleep, and ≤0.025 m settling
drift. Replay, Next Level, mid-flight reset, defeat, and final Play Again were
verified with no duplicate bodies or scene groups. Details, screenshots, and
performance data are in `docs/M5_RESUME_REPORT.md` and
`docs/M5_LEVEL_DESIGN_PLAN.md`.

## Final M4 orientation and camera state

### Facing convention

- The fort group is yawed `-PI / 2`, so authored level-local `+Z` becomes world `-X`
  (from the fort toward the slingshot). The projectile travels toward `+X`.
- The monkey model's decorated front is local `+Z` (face, muzzle, nose, eyes, belly).
  `yawToward()` turns that front to the slingshot, giving every monkey a world forward
  `(-1, 0, 0)` and `dot(forward, normalize(slingshot - monkey)) = 1.0000` in all 12
  monkey placements across 1-1/1-2/1-3. Rapier bodies are created with the same yaw, and
  `PhysicsSync` mirrors them, so visual and physical facing stay identical.
- Directional crates carry their X-brace front on local `+Z`; the target yaw puts it at
  world `-X`. Measured `dot(crateForward, (-1, 0, 0))` ranges `0.9759..0.9968` across the
  eight crates in the three M4 levels. Stone and wood pieces are symmetric and are not
  re-oriented. The eleven monkeys added in M5 use the same `yawToward()` path, so visual
  and body facing stay identical without level-specific code.

### POV camera and drag range (final)

- POV eye `(-22, 6.1, 0)`, look-at `(11, 5, 0)`, FOV `60` with adaptive widening capped at
  `74`. This is 9 units behind the slingshot, on the lane centreline, so the fork stays
  symmetric around the aim.
- At 1280x720 the loaded coconut rests at screen `y = 484`. A 230 px downward drag reaches
  `drawRatio = 1.0` and ends at `y = 714` (viewport `720`); the full-draw coconut is at
  `y = 592` with its lower edge at `639`. Both elastic bands stretch to `scale.y = 3.829`,
  the pouch tracks the projectile exactly, and the power meter and trajectory preview are
  visible. Release launches a real Rapier body at `~39.3 m/s` down `+X` with upward pitch.
- Side `(0.5, 7.2, 34)`, Isometric `(27.6, 29.5, 29.6)`, and Orbit `(26, 16, 36)` are
  unchanged.
- Known limitation: because all monkeys are authored on the firing centreline, the rearmost
  monkey in 1-1/1-2/1-3 sits directly behind the top crate and is occluded in the centred
  POV view. The monkey is only ~0.35 m behind the crate, so exposing it would need tens of
  metres of camera translation (or moving a target/crate, which is forbidden) and would
  break the first-person fork framing. This is the one unmet M4 POV visibility criterion;
  Side, Isometric, and Orbit views show every monkey.

## Computer vision input (CV edition)

An optional gesture mode sits beside pointer input without changing rendering,
physics, gameplay tuning, camera presets, or level data.

```text
webcam → VisionWorker (Python thread) → GestureProcessor → GestureService
       → ws://127.0.0.1:8765 (protocol v1) → GestureInputClient
       → GestureInputAdapter → SlingshotController external-input API
```

- `tools/gesture_control/` owns the camera, MediaPipe recognizer, pure state
  machine, guided three-axis calibration, protocol, and tests. It never imports
  game code.
- `src/input/gestureProtocol.ts` validates every server frame; `GestureInputClient`
  owns the socket, handshake, sequence, and reconnect; `GestureInputAdapter`
  owns at most one draw and forwards a release only while that draw is active;
  `gestureMapping.ts` maps power/pitch/yaw into an exact 3D launch direction
  (forward +X, up +Y, shooter right +Z) and pouch offset;
  `InputModeManager` selects `pointer` or `gesture`.
- `SlingshotController` keeps its pointer path intact and adds
  `setExternalInputEnabled`, `beginGestureAim`, `updateGestureDraw`,
  `releaseGestureAim`, and `cancelGestureAim`. Gesture release reuses
  `endAim(true)` → `fire()`, launching the explicit aim velocity, so ammo,
  reload, HUD, preview, and physics are shared.
- `GameApp` cancels gesture draws and requests a Python reset on mode, camera,
  level, outcome, blur, and visibility changes; **Calibrate 3-axis** sends the
  `calibrate` command. `InputModePanel` shows mode, connection, phase,
  hand/power/pitch/yaw, calibration step, and errors.
- Python sends `hello/state/release/cancel/status`; the browser may send
  `reset` or `calibrate`. The service binds loopback, checks origins, limits
  frames, allows one client, and persists a gitignored dimensionless
  calibration profile.

Design and protocol: `docs/COMPUTER_VISION_DESIGN.md`. Setup:
`COMPUTER_VISION_SETUP.md`. Evidence and limitations:
`CV_INTEGRATION_REPORT.md`.
