# Monkey Sling

A stylized 3D browser slingshot game built with TypeScript, Three.js, Rapier 3D, and Vite.

## Requirements
- Node.js 20.19+ or 22.12+
- npm

## Setup

```bash
npm install
npm run dev
```

## Production build

```bash
npm run build
npm run preview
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
- `docs/`: architecture, milestones, and CV design

See `AGENTS.md` for coding conventions and `docs/` for design notes.

## Computer vision edition

This repository is a standalone edition that adds an optional **hand gesture**
input mode. Pointer input remains the default and is unchanged. A local Python
3.12 service runs MediaPipe on a webcam and streams small numeric state
messages over a loopback WebSocket; no video leaves the machine. The browser
converts a validated release into the existing slingshot draw/launch path, so
ammo, reload, preview, scoring, and physics are shared.

Quick start (full details in `COMPUTER_VISION_SETUP.md`):

```bash
npm install

# Python 3.12 terminal
cd tools/gesture_control
py -3.12 -m venv .venv
source .venv/Scripts/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python download_model.py
python gesture_service.py

# back in the repository root
npm run dev
```

Open the game, choose **Hand Gesture** in the Input panel, and close a fist
**anywhere in the camera view** to grab the coconut. Move the fist **away from
the camera** to build power, raise or lower it for the arc, and move it sideways
to aim (pull left to aim right, pull right to aim left, pull down to aim up,
pull up to aim down); open the palm to fire. Use
**Calibrate 3-axis** once per person/camera to set the comfortable depth,
vertical, and lateral ranges. Tracking loss, camera/level/mode switches, blur,
tab hide, and Recalibrate cancel a pull without spending ammo.

The panel also shows a **live camera preview** (`http://127.0.0.1:8766/preview.mjpg`,
`--preview-port`, `0` disables it): the exact mirrored frame used for detection
with landmarks, hand box, gesture, confidence, normalised coordinates, depth,
aim, power, and interaction state drawn on it.

Safety and privacy:

- The service binds `127.0.0.1` only, checks browser origins, accepts only
  `reset` and `calibrate` commands, and caps message size.
- Only derived numbers (phase, power, pitch/yaw inputs, coordinates, calibration
  text) cross the control socket; camera frames never do. The preview is a
  separate loopback MJPEG stream and is only encoded while a browser watches it.
- A release is forwarded only while the browser owns an active pull; cancels
  and disconnects can never fire.
- Guided calibration is stored locally in a gitignored, machine-specific file;
  personal profiles are never committed.

Tests:

```bash
npm test                    # 51 TypeScript tests
npm run build               # production build
# with the Python venv active, from tools/gesture_control:
python -m unittest discover -s tests -t .
```

Documentation:

- `docs/COMPUTER_VISION_DESIGN.md` — three-axis semantics, gesture geometry,
  One Euro smoothing, calibration, protocol v1, live preview, 3D mapping,
  safety
- `COMPUTER_VISION_SETUP.md` — install, model, run, calibration, troubleshooting
- `COMPUTER_VISION_DEBUGGING.md` — status meanings, diagnostics, invariants
- `CV_INTEGRATION_REPORT.md` — evidence, limitations, acceptance status

The pipeline is automated-tested (51 TypeScript, 105 Python, production build).
A live human three-axis interaction and real-profile calibration are still
outstanding in the integration report; this is status **PARTIALLY COMPLETE**
and is not claimed as verified by automation.
