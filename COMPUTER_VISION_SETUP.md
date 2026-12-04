# Computer Vision Setup

Everything runs locally: a Python webcam service, the Vite game, and a
loopback WebSocket between them. This guide matches the tested configuration
(Windows 11, Python 3.12, Node 24, Chrome).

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
`Camera 0 · live`.

## 7. Gesture sequence

1. **Open palm** near the centre until the phase reads **Ready**.
2. **Close a fist** to engage (phase **Pulling**).
3. **Pull the fist toward you** to add power (power meter fills). Pulling at
   least 20 % of the calibrated range is required to launch.
4. **Move the fist left/right** of the anchor to aim. The anchor is the palm
   position at fist engage; centre is neutral.
5. **Open the palm** to release. Exactly one shot is fired.

Cancellation rules: hide the hand for > 0.2 s, move it into the outer 3 % of the
frame, switch camera/mode/level, blur the window, hide the tab, or press
**Recalibrate** while pulling. A cancelled pull never fires and never spends
ammo. After a cancel, show a stable open palm before trying again.

Pointer mode remains fully functional. The mode buttons switch both input and
the WebSocket connection.

## 8. Tests

Game and TypeScript CV tests:

```bash
npm test          # 41 tests, 6 files (Vitest)
npm run build     # tsc + vite build; 94 modules, chunk-size advisory only
```

Python tests (with the venv active):

```bash
cd tools/gesture_control
python -m unittest discover -s tests -t .
# or: python gesture_test.py --selftest
# or from repo root: npm run test:python  (uses the active python)
```

Expected: 39 tests, all passing. They do not open the camera.

Optional live lab (diagnostics, not the game):

```bash
python gesture_test.py
```

Keys: `Q`/`Esc` quit, `R` reset/recalibrate, `H` help, `D` numeric debug.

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
| Phase stuck **Waiting** | No open palm detected: improve lighting, centre the hand, keep the palm face-on. |
| Pull always fails at release | Pull farther or recalibrate; the peak power must reach 0.20. |
| Stale pull after switching modes/levels | Expected: draws are cancelled and the service resets. Show an open palm again. |
| Windows Python 3.13/3.14 | MediaPipe wheels are unavailable; use `py -3.12`. |

## 10. Privacy

No camera frame leaves the machine. The browser receives small JSON messages
(phase, power, steering, calibration text) over loopback only. The model and
`.venv` are gitignored.
