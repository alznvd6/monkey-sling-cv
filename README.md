# Monkey Sling

Monkey Sling is a stylized 3D slingshot game that runs in the browser. Pull back
the loaded coconut, read the trajectory arc, and knock down monkey-built forts
across a tropical island. Structures collapse with real rigid-body physics, so
every shot can chain into the next.

The game ships with two input modes. **Mouse / touch** is the default. The
optional **Hand Gesture** mode uses a webcam and a local MediaPipe service: close
a fist to grab, pull away from the camera for power, move the hand to aim, and
open the palm to fire. All camera processing stays on your machine.

| Isometric view | POV view |
| --- | --- |
| ![Monkey Sling isometric camera](docs/screenshots/isometric.png) | ![Monkey Sling POV camera](docs/screenshots/pov.png) |

Hand gesture mode in POV, with the live camera preview:

![Monkey Sling hand gesture control](docs/screenshots/hand-gesture.png)

## Quick start

You only need one command from the repository root:

```bash
python run.py
```

`run.py` is the complete launcher. It checks the toolchain, installs what is
missing, starts the optional gesture service and the Vite dev server, waits for
the game, and opens it in your browser. The first run also downloads npm
packages, Python packages, and the MediaPipe model, so it can take a few
minutes; later runs start almost immediately. Press **Ctrl+C** in that terminal
to stop everything.

On Windows, the Python launcher also works:

```powershell
py run.py
```

`run.py` finds Python 3.12 itself for the gesture service, so the Python version
that runs the script does not have to be 3.12.

### Requirements

| Tool | Version | Needed for |
| --- | --- | --- |
| Node.js | 20.19+ or 22.12+ | The game and build |
| Python | 3.12 | Optional hand-gesture service |
| Webcam | Any browser-accessible camera | Optional hand gestures |

If Python 3.12 is not installed, the launcher still starts the game and simply
skips the gesture service.

### Launcher options

| Option | Effect |
| --- | --- |
| `--port 5173` | Preferred Vite port; the next free port is used if taken |
| `--no-gesture` | Skip the Python gesture service |
| `--no-browser` | Do not open a browser window |
| `--no-install` | Never install dependencies or download the model |
| `--reinstall` | Force npm and Python dependency reinstallation |

Examples:

```bash
python run.py --no-gesture
python run.py --port 5180
python run.py --reinstall
```

## How to play

1. Pick a level and a camera view: **Side**, **Isometric**, **Orbit**, or **POV**.
2. Drag the loaded coconut with the pointer. The dotted arc previews the shot.
3. Release to launch. Knock monkeys off the fort before you run out of shots.
4. Use **Orbit** for a closer look, or switch views at any time.

With **Hand Gesture** selected in the Input panel:

- Close a fist anywhere in the camera view to grab the coconut.
- Move the fist away from the camera to build power.
- Raise or lower the hand for the arc; move it sideways to aim.
- Open the palm to fire.
- Run **Calibrate 3-axis** once per person/camera to set comfortable ranges.

Tracking loss, camera changes, level changes, window blur, and hidden tabs cancel
a pull without spending ammo.

## Computer vision edition

The CV edition is local-only by design. A Python 3.12 service owns the webcam,
runs MediaPipe, and broadcasts small numeric state messages over
`ws://127.0.0.1:8765`. Camera frames and landmarks never cross that socket. The
browser converts a validated release into the same slingshot draw and launch path
used by pointer input, so ammo, reload, trajectory preview, scoring, and physics
are shared.

The Input panel also shows a **live camera preview** at
`http://127.0.0.1:8766/preview.mjpg`: the mirrored frame used for detection with
landmarks, hand box, gesture, confidence, normalised coordinates, depth, aim,
power, and interaction state drawn on it. Pass `--preview-port 0` to the service
to disable it.

Safety and privacy:

- The service binds `127.0.0.1` only, validates browser origins, accepts only
  `reset` and `calibrate` commands, and caps message size.
- Only derived numbers (phase, power, pitch/yaw inputs, coordinates, calibration
  text) cross the control socket; camera frames never do. The preview is a
  separate loopback MJPEG stream encoded only while a browser is watching it.
- A release is forwarded only while the browser owns an active pull, so cancels
  and disconnects cannot fire.
- Guided calibration is stored in a gitignored, machine-specific file.

Full details are in `COMPUTER_VISION_SETUP.md`.

## Manual setup

The launcher is the recommended path, but the individual steps still work:

```bash
npm install
npm run dev
```

For gesture control, in a separate Python 3.12 terminal:

```bash
cd tools/gesture_control
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python download_model.py
python gesture_service.py
```

Then open the game and choose **Hand Gesture** in the Input panel.

## Production build

```bash
npm run build
npm run preview
```

## Tests

```bash
npm test                    # TypeScript unit tests
npm run build               # type-check and production build

# Python gesture-service tests via the launcher's virtual environment
# Windows PowerShell:
tools\gesture_control\.venv\Scripts\python -m unittest discover -s tools/gesture_control/tests -t tools/gesture_control
# macOS / Linux:
tools/gesture_control/.venv/bin/python -m unittest discover -s tools/gesture_control/tests -t tools/gesture_control
```

## Project layout

- `src/app/`: application lifecycle and orchestration
- `src/core/`: renderer and game loop
- `src/camera/`: camera controller and presets
- `src/physics/`: Rapier world and visual/physics synchronization
- `src/world/`: environment and level construction
- `src/entities/`: game objects and characters
- `src/gameplay/`: slingshot, trajectory preview, and level state
- `src/input/`: computer-vision client, protocol, adapter, and input mode
- `src/ui/`: HUD, camera controls, and the CV input panel
- `tools/gesture_control/`: Python camera service, recognizer core, tests, and lab
- `tests/cv/`: Vitest coverage for the CV protocol and input path
- `public/assets/`: models, textures, and audio
- `docs/`: architecture, milestones, screenshots, and CV design
- `run.py`: one-command setup and launcher

See `AGENTS.md` for coding conventions and `docs/` for design notes.

## Documentation

- `docs/ARCHITECTURE.md` — module boundaries and runtime flow
- `docs/MILESTONES.md` — feature milestones
- `docs/COMPUTER_VISION_DESIGN.md` — three-axis semantics, gesture geometry,
  One Euro smoothing, calibration, protocol v1, live preview, 3D mapping, safety
- `COMPUTER_VISION_SETUP.md` — install, model, run, calibration, troubleshooting
- `COMPUTER_VISION_DEBUGGING.md` — status meanings, diagnostics, invariants
- `CV_INTEGRATION_REPORT.md` — evidence, limitations, acceptance status

The pipeline is covered by automated tests (TypeScript and Python, plus the
production build). A live human three-axis interaction and a real-profile
calibration are still outstanding in the integration report; that work is status
**PARTIALLY COMPLETE** and is not claimed as verified by automation.
