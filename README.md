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
close a fist, pull back at least 20 %, steer by moving the fist sideways, then
open the palm to fire. Tracking loss, frame-edge exit, camera/level/mode
switches, blur, tab hide, and Recalibrate cancel a pull without spending ammo.

Safety and privacy:

- The service binds `127.0.0.1` only, checks browser origins, accepts only a
  `reset` command, and caps message size.
- Only derived numbers (phase, power, steering, calibration text) cross the
  socket; camera frames never do.
- A release is forwarded only while the browser owns an active pull; cancels
  and disconnects can never fire.

Tests:

```bash
npm test                    # 41 TypeScript tests
npm run build               # production build
# with the Python venv active, from tools/gesture_control:
python -m unittest discover -s tests -t .
```

Documentation:

- `docs/COMPUTER_VISION_DESIGN.md` — architecture, protocol v1, mapping, safety
- `COMPUTER_VISION_SETUP.md` — install, model, run, troubleshooting
- `COMPUTER_VISION_DEBUGGING.md` — status meanings, diagnostics, invariants
- `CV_INTEGRATION_REPORT.md` — audit, evidence, limitations, acceptance status

The full pipeline is automated-tested, including a real camera/service
handshake and live state stream. A human fist/pull/release acceptance run is
still listed as outstanding in the integration report; it is not claimed as
verified by automation.
