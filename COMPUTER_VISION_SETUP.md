# Computer Vision Setup

Everything runs locally: a Python webcam service, the Vite game, and a
loopback WebSocket between them. This guide matches the tested configuration
(Windows 11, Python 3.12, Node 24+, Chrome).

- Design: `docs/COMPUTER_VISION_DESIGN.md`
- Debugging: `COMPUTER_VISION_DEBUGGING.md`
- Integration report and evidence: `CV_INTEGRATION_REPORT.md`

## 1. Prerequisites

| Requirement | Tested version | Notes |
|---|---|---|
| Python | 3.12 | MediaPipe 1.1.1 has no wheels for 3.13/3.14. Use the `py` launcher on Windows. |
| Node.js | 24.x (20.19+/22.12+ supported by Vite 8) | `npm` included. |
| Webcam | Index 0, 640×480 | Mirrored by the service. |
| Browser | Chrome | Validated headless; any modern browser with WebSocket support should work. |
| Network | Only for initial install/model download | Runtime is loopback only. |

The CV edition does **not** depend on `D:\gesture_test`. That directory is a
read-only reference; no runtime path points to it.

## 2. Install the game

From the repository root:

```bash
npm install
```

## 3. Create the Python environment

Windows PowerShell:

```powershell
cd tools\gesture_control
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Windows Git Bash:

```bash
cd tools/gesture_control
py -3.12 -m venv .venv
source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

macOS/Linux (untested here):

```bash
cd tools/gesture_control
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Verified direct packages: `mediapipe 1.1.1`, `opencv-contrib-python 5.0.0.93`,
`numpy 2.5.4`, `websockets 15.0.1`.

## 4. Model

The service needs the official MediaPipe Gesture Recognizer model at
`tools/gesture_control/models/gesture_recognizer.task`. The file is gitignored
because it is an 8.4 MB binary.

```bash
cd tools/gesture_control
python download_model.py
```

- The downloader writes to a `.part` file, checks `Content-Length`, then renames.
- It prints the SHA-256. Use `--sha256 <hash>` to enforce a known value and
  `--force` to replace an existing file.
- An existing file is reused and its size/hash are reported.
- Tested model: 8,373,440 bytes,
  `97952348cf6a6a4915c2ea1496b4b37ebabc50cbbf80571435643c455f2b0482`
  (identical to the model in `D:\gesture_test`).

## 5. Start the service

```bash
cd tools/gesture_control
source .venv/Scripts/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
python gesture_service.py
```

Expected log:

```text
INFO monkey-sling-gesture: listening on ws://127.0.0.1:8765 (protocol v1)
```

The CLI also prints the calibration path, and the service reports whether it
loaded a saved three-axis profile or defaults. On completion it reports
`Three-axis calibration saved to ...`.

Options:

```text
--camera 0                 camera index
--host 127.0.0.1           loopback only; non-loopback is refused
--port 8765
--origin http://...        replaces the default allowlist; repeatable
--model path/to/model.task
--log-level DEBUG|INFO|WARNING|ERROR   (case-sensitive)
```

Default allowed origins are `http://127.0.0.1:5173`,
`http://localhost:5173`, `http://127.0.0.1:4173`,
`http://localhost:4173`. If Vite uses another port, set
`MONKEY_SLING_CV_ORIGINS` to a comma-separated list before starting the
service:

```powershell
$env:MONKEY_SLING_CV_ORIGINS = "http://127.0.0.1:5174"
python gesture_service.py
```

```bash
export MONKEY_SLING_CV_ORIGINS="http://127.0.0.1:5174"
```

## 6. Start the game

In a second terminal, from the repository root:

```bash
npm run dev
```

Open the printed URL (default `http://127.0.0.1:5173/`). In the **Input**
panel choose **Hand Gesture**. The connection dot should read `Connected` and
`Camera 0 1280×720 @30`.

## 7. Gesture sequence

1. **Close a fist anywhere in the camera view** to grab the coconut (phase
   **Pulling**). An open palm first is optional; this captures the neutral
   anchor and the baseline palm size for the depth axis.
2. **Move the fist away from the camera** to add power (the apparent palm
   shrinks and the power meter fills). At least 20 % power is required to
   launch.
3. **Pull the fist down or up** to set the arc: pulling **down** gives a tall
   ballistic shot, pulling **up** flattens it through horizontal to a slight
   downward angle (−8° to +32°, neutral 16° at the engage point).
4. **Pull the fist left/right** to aim. The preview is mirrored and both axes
   are inverse, so pulling **left** aims **right** and pulling **right** aims
   **left**; the engage point is neutral and full travel is about a quarter of
   the frame per side.
5. **Open the palm fully** to release. Exactly one shot is fired. A half-open
   hand (reported as **Partial**) never releases.

### 7.1 Live camera preview

The Input panel embeds a live MJPEG preview served by the gesture service on
`http://127.0.0.1:8766/preview.mjpg` (`--preview-port`, `0` disables it). It
shows the exact mirrored frame the recognizer processed plus landmarks, the hand
box and grab anchor, gesture/confidence/fingers, normalised x/y, depth ratio,
aim arrow, power, and interaction state. **Full size ↗** opens the annotated
stream on its own. Frames are only encoded while the preview is open. If the
panel says *No live preview*, restart `gesture_service.py` (an older service
predates the preview).

### 7.2 Guided three-axis calibration

Calibration is recommended once per person and camera position:

1. Select **Hand Gesture**, wait for **Connected**, then press
   **Calibrate 3-axis** (or press `C` in the lab).
2. Close a fist anywhere in view to start (an open palm is optional).
3. Follow the prompts: **NEUTRAL** (hold a comfortable fist), **DEPTH** (move
   the fist away to maximum draw), **VERTICAL** (down low, then up high),
   **LATERAL** (left, then right).
4. Completion emits a cancel — never a shot — saves the profile, and applies it
   immediately.

The profile is dimensionless (ratios and normalised frame fractions), stored at
`tools/gesture_control/calibration.json`, and gitignored. A failed axis falls
back to its default without discarding the other axes. Opening the palm during
calibration aborts it. **Recalibrate** only cancels the current pull and resets
recognition; use **Calibrate 3-axis** to re-measure.

Cancellation rules: hide the hand for > 0.35 s, switch camera/mode/level, blur
the window, hide the tab, or press **Recalibrate** while pulling. Moving to the
frame edge does **not** cancel: the aim clamps and keeps tracking. A cancelled
pull never fires and never spends ammo. After a cancel, close a fist again.

Pointer mode remains fully functional. The mode buttons switch both input and
the WebSocket connection.

## 8. Tests

Game and TypeScript CV tests:

```bash
npm test          # 50 tests, 6 files (Vitest)
npm run build     # tsc + vite build; 95 modules, chunk-size advisory only
```

Python tests (with the venv active):

```bash
cd tools/gesture_control
python -m unittest discover -s tests -t .
# or: python gesture_test.py --selftest
# or from repo root: npm run test:python  (uses the active python)
```

Expected: 61 tests, all passing. They do not open the camera.

Optional live lab (diagnostics, not the game):

```bash
python gesture_test.py
```

Keys: `Q`/`Esc` quit, `R` reset, `C` guided three-axis calibration, `H` help,
`D` numeric debug.

## 9. Troubleshooting

| Symptom | Check |
|---|---|
| `MediaPipe does not support this Python version` | Recreate the venv with Python 3.12. |
| `model file not found` | Run `python download_model.py`; verify the path/size/hash. |
| `camera ... could not be opened` | Close other camera apps; try `--camera 1`. |
| Panel stays **Not running** | Service not started, wrong port, or firewall blocking loopback. |
| Panel shows **Protocol error** | Version/service mismatch or malformed frame. Toggle pointer→gesture to retry after fixing the service. |
| Connection closes immediately (1008) | Browser origin not allowed; start Vite on a default port or set `MONKEY_SLING_CV_ORIGINS`. |
| `address already in use` | Another service owns 8765; stop it or pass `--port` (and configure the browser URL accordingly). |
| Phase stuck **Waiting**, no hand | No hand detected: improve lighting, move the hand fully into view; a fist engages directly, no centre gate. |
| Hand detected but gesture **UNKNOWN** | Show the palm or fist face-on; extreme side angles hide the finger joints. Check the preview's fingers count. |
| Power rises when the hand comes closer | Power comes from moving the fist **away** from the camera; check the debug depth ratio (it must fall below 1.0 as you push away). |
| Power barely rises at full draw | Run **Calibrate 3-axis** so `depth_min_ratio` matches your reach/camera. Default full range is a 0.62 scale ratio (about 60 % farther). |
| Pull always fails at release | Push the fist farther from the camera; peak power must reach 0.20 (0.48 m draw, above the game's 0.45 m minimum). |
| Hand left aims left | The inverse sign is missing or flipped twice | Expected pull-left → aim-right (+steeringX). Check `hello` reports `mirrored: true`, then the Python sign conversion; the browser must not mirror again. |
| Hand down still aims down | The vertical sign is direct instead of inverse | Expected pull-down → aim-up. Update to current code and confirm `enable_vertical_aim` is true. |
| **Calibrate 3-axis** does nothing | Select Hand Gesture and wait for Connected; close a fist to start. Opening the palm aborts calibration. |
| No camera preview in the panel | The preview needs service port 8766; check the log for `camera preview at ...` and open the URL in a browser tab. |
| Preview is 640×480 instead of 720p | The webcam refused the mode; the service reports the negotiated size in `hello` and the log. Try `--camera 1` or close apps holding the device. |
| Calibration reports defaults after saving | The profile failed validation or could not be written; check the service log and the calibration file path. |
| Stale pull after switching modes/levels | Expected: draws are cancelled and the service resets. Close a fist again. |
| Windows Python 3.13/3.14 | MediaPipe wheels are unavailable; use `py -3.12`. |

## 10. Privacy

No camera frame leaves the machine. The browser receives small JSON messages
(phase, power, pitch/yaw inputs, coordinates, calibration text) over loopback
only, and the optional preview is a second loopback stream. The model,
`.venv`, and personal calibration files
(`tools/gesture_control/calibration.json`, `calibration.local.json`) are
gitignored. Calibration data is machine/user specific and must never be
committed.
