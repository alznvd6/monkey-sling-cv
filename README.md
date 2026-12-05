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

Open the game, choose **Hand Gesture** in the Input panel, show an open palm,
close a fist, move the fist **away from the camera** to build power, raise or
lower it for the arc, and move it sideways to aim (hand left aims right), then
open the palm to fire. Use **Calibrate 3-axis** once per person/camera to set
the comfortable depth, vertical, and lateral ranges. Tracking loss, frame-edge
exit, camera/level/mode switches, blur, tab hide, and Recalibrate cancel a pull
without spending ammo.

Safety and privacy:

- The service binds `127.0.0.1` only, checks browser origins, accepts only
  `reset` and `calibrate` commands, and caps message size.
- Only derived numbers (phase, power, pitch/yaw inputs, calibration text) cross
  the socket; camera frames never do.
- A release is forwarded only while the browser owns an active pull; cancels
  and disconnects can never fire.
- Guided calibration is stored locally in a gitignored, machine-specific file;
  personal profiles are never committed.

Tests:

```bash
npm test                    # 46 TypeScript tests
npm run build               # production build
# with the Python venv active, from tools/gesture_control:
python -m unittest discover -s tests -t .
```

Documentation:

- `docs/COMPUTER_VISION_DESIGN.md` — three-axis semantics, calibration,
  protocol v1, 3D mapping, safety
- `COMPUTER_VISION_SETUP.md` — install, model, run, calibration, troubleshooting
- `COMPUTER_VISION_DEBUGGING.md` — status meanings, diagnostics, invariants
- `CV_INTEGRATION_REPORT.md` — evidence, limitations, acceptance status

The pipeline is automated-tested (46 TypeScript, 61 Python, production build).
A live human three-axis interaction and real-profile calibration are still
outstanding in the integration report; this is status **PARTIALLY COMPLETE**
and is not claimed as verified by automation.
