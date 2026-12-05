#!/usr/bin/env python3
"""Interactive MediaPipe lab for the Monkey Sling gesture control scheme.

Interaction: open palm (arm) -> closed fist (engage) -> move the fist AWAY
from the camera (power), raise/lower it (arc) and slide it sideways (aim) ->
open palm (release). Opening the palm is the only gesture that launches;
tracking loss, leaving the safe area, or a reset cancel the pull without
spending a shot.

This lab mirrors exactly the state machine used by gesture_service.py, but it
shows a local OpenCV window and does not open a WebSocket. The game itself must
never capture the webcam.

Run:       python gesture_test.py [--camera 0]
Self-test: python gesture_test.py --selftest   (no camera, no display needed)
Keys:      Q/Esc quit, R recalibrate, C guided 3-axis calibration, H help,
           D debug.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import unittest
from pathlib import Path

try:
    import cv2
except ImportError:  # pragma: no cover - reported with an actionable message
    cv2 = None

from calibration import load_profile, save_profile
from config import (
    CLOSED_FIST,
    CV_CONTROL_CONFIG,
    DEFAULT_MODEL_PATH,
    IDLE,
    OPEN_PALM,
    PULLING,
    RELEASE,
    WAIT_FOR_OPEN_PALM,
    GestureConfig,
)
from gesture_core import GestureProcessor, GestureSnapshot, events_to_log
from vision import (
    CameraUnavailableError,
    VisionUnavailableError,
    build_recognizer,
    open_camera,
    read_observation,
)

WINDOW_NAME = "Monkey Sling gesture lab (mirrored)"
_LAB_DEFAULTS = GestureConfig()
RELEASE_DISPLAY_SECONDS = _LAB_DEFAULTS.release_display_seconds
CANCEL_DISPLAY_SECONDS = _LAB_DEFAULTS.cancel_display_seconds
PHASE_COLORS = {
    WAIT_FOR_OPEN_PALM: (0, 200, 255),
    IDLE: (0, 200, 0),
    PULLING: (0, 140, 255),
    RELEASE: (255, 0, 255),
}


def _text(frame, text, org, color, scale=0.52, thickness=1):
    cv2.putText(
        frame, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale,
        (0, 0, 0), thickness + 2, cv2.LINE_AA,
    )
    cv2.putText(
        frame, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale,
        color, thickness, cv2.LINE_AA,
    )


def draw_overlay(
    frame,
    snapshot: GestureSnapshot,
    processor: GestureProcessor,
    landmarks,
    fps: float,
    show_help: bool,
    show_debug: bool,
    flash: list | None,
) -> None:
    from config import HAND_CONNECTIONS

    height, width = frame.shape[:2]
    # The whole frame is usable now; this border only marks the detection edge.
    margin = 4
    colour = PHASE_COLORS.get(snapshot.phase, (255, 255, 255))
    cv2.rectangle(
        frame, (margin, margin), (width - margin, height - margin),
        (80, 140, 80) if snapshot.phase == PULLING else (60, 90, 60),
        1, cv2.LINE_AA,
    )

    if landmarks is not None:
        points = [(int(point.x * width), int(point.y * height)) for point in landmarks]
        for start, end in HAND_CONNECTIONS:
            cv2.line(frame, points[start], points[end], (255, 255, 255), 1, cv2.LINE_AA)
        for index, point in enumerate(points):
            cv2.circle(
                frame, point, 3,
                (0, 200, 0) if index in (5, 17) else (230, 200, 200),
                -1, cv2.LINE_AA,
            )
        cv2.line(frame, points[5], points[17], (0, 220, 220), 2, cv2.LINE_AA)

        anchor = processor.anchor
        center = processor.center
        if snapshot.phase == PULLING and anchor is not None and center is not None:
            anchor_px = (int(anchor[0] * width), int(anchor[1] * height))
            center_px = (int(center[0] * width), int(center[1] * height))
            cv2.circle(frame, anchor_px, 6, (255, 0, 255), 2, cv2.LINE_AA)
            cv2.line(frame, anchor_px, center_px, (255, 0, 255), 2, cv2.LINE_AA)
            dx = int(snapshot.steering_x * 90)
            dy = int(-snapshot.steering_y * 50)
            cv2.arrowedLine(
                frame, center_px, (center_px[0] + dx, center_px[1] + dy),
                (0, 255, 0) if snapshot.steering_x >= 0 else (0, 0, 255),
                3, cv2.LINE_AA, tipLength=0.3,
            )

    y = 24
    _text(frame, f"STATE: {snapshot.phase}", (10, y), colour, 0.62)
    y += 19
    if snapshot.hand_present:
        gesture = snapshot.gesture or "(low confidence)"
        _text(
            frame,
            f"GEST: {gesture} ({snapshot.confidence:.2f})  hist[{processor.history_text}]",
            (10, y), (255, 255, 255),
        )
    else:
        _text(frame, "NO HAND DETECTED", (10, y), (0, 220, 220), 0.62)
    y += 19
    _text(
        frame,
        f"FPS: {fps:5.1f}   releases: {snapshot.release_count}   "
        f"cancels: {snapshot.cancel_count}",
        (10, y), (200, 200, 200),
    )

    if show_debug:
        y += 19
        baseline = snapshot.baseline_span
        _text(
            frame,
            f"palm base: {baseline:6.1f}px" if baseline else "palm base: --",
            (10, y), (220, 220, 120),
        )
        y += 19
        _text(
            frame,
            f"power: {snapshot.power:.3f}  depth ratio: {snapshot.depth_ratio:.3f}"
            f"  proc: {snapshot.processing_ms:.1f}ms",
            (10, y), (220, 220, 120),
        )
        y += 19
        pitch_max = CV_CONTROL_CONFIG["pitch"]["max_degrees"]
        yaw_max = CV_CONTROL_CONFIG["yaw"]["max_degrees"]
        side = "RIGHT" if snapshot.steering_x >= 0 else "LEFT"
        _text(
            frame,
            f"pitch: {snapshot.elevation * pitch_max:4.1f}deg  "
            f"yaw: {side} {abs(snapshot.steering_x) * yaw_max:4.1f}deg",
            (10, y),
            (0, 255, 0) if snapshot.steering_x >= 0 else (0, 0, 255),
        )
        y += 19
        _text(
            frame,
            f"elev: {snapshot.elevation:.2f}  lateral: {snapshot.lateral:+.2f}  "
            f"step: {snapshot.calibration_step or '-'}",
            (10, y), (220, 220, 120),
        )

    bar_w, bar_h = 200, 18
    bx, by = width - bar_w - 14, 16
    power = snapshot.power
    _text(frame, "POWER", (bx - 62, by + bar_h - 5), (220, 220, 120))
    cv2.rectangle(frame, (bx, by), (bx + bar_w, by + bar_h), (255, 255, 255), 1, cv2.LINE_AA)
    if power > 0:
        fill = max(1, int(power * (bar_w - 2)))
        if power <= 0.5:
            fill_colour = (0, 255, int(255 * power * 2))
        else:
            fill_colour = (0, int(255 * (2 - power * 2)), 255)
        cv2.rectangle(
            frame, (bx + 1, by + 1), (bx + 1 + fill, by + bar_h - 1),
            fill_colour, -1,
        )
    _text(frame, f"{power:.2f}", (bx + bar_w + 6, by + bar_h - 5), (255, 255, 255))

    hints = {
        WAIT_FOR_OPEN_PALM: "Close a fist anywhere in view to grab",
        IDLE: "Ready - close a fist to engage",
        PULLING: (
            "Move fist AWAY for power - raise for arc - sideways to aim"
            " - open palm to launch"
        ),
        RELEASE: "RELEASED",
    }
    _text(frame, hints.get(snapshot.phase, ""), (10, height - 62), colour, 0.55)
    _text(frame, snapshot.calibration_message, (10, height - 40), (230, 230, 230), 0.5)
    _text(
        frame, "Q/Esc quit | R recalibrate | C calibrate | H help | D debug",
        (10, height - 14), (180, 180, 180), 0.48,
    )

    if show_help:
        help_y = 66
        for line in (
            "Controls",
            "  Q / Esc : quit",
            "  R       : reset (cancel current pull)",
            "  C       : guided three-axis calibration",
            "  H       : toggle help",
            "  D       : toggle numeric debug",
            "Sequence",
            "  fist (grab anywhere) -> move AWAY from camera",
            "  -> pull down/left to aim -> open palm = release",
            "Power : farther fist -> smaller palm -> more power",
            "Arc   : pull DOWN = high arc, pull UP = flat (inverse)",
            "Aim   : pull LEFT -> aim RIGHT, pull RIGHT -> aim LEFT",
        ):
            _text(frame, line, (width - 360, help_y), (230, 230, 230), 0.48)
            help_y += 18

    if flash and time.monotonic() < flash[2]:
        size = cv2.getTextSize(flash[0], cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2)[0]
        _text(frame, flash[0], ((width - size[0]) // 2, height // 2), flash[1], 0.8, 2)


def _flash(events, now: float) -> list | None:
    if not events:
        return None
    event = events[-1]
    if event.event == "RELEASE":
        return [
            f"RELEASED  power={event.power:.2f}  aim=({event.steering_x:+.2f}, "
            f"{event.steering_y:+.2f})",
            (255, 0, 255),
            now + RELEASE_DISPLAY_SECONDS,
        ]
    return [f"CANCELLED - {event.reason}", (0, 120, 255), now + CANCEL_DISPLAY_SECONDS]


def _log_events(events, now: float) -> None:
    for entry in events_to_log(events, now):
        print(json.dumps(entry), flush=True)


def run_webcam(camera_index: int) -> int:
    if cv2 is None:
        print("OpenCV is not installed. Activate the Python 3.12 venv and run "
              "`pip install -r requirements.txt`.", file=sys.stderr)
        return 1
    config = GestureConfig(camera_index=camera_index)
    recognizer = None
    capture = None
    try:
        recognizer = build_recognizer(DEFAULT_MODEL_PATH, config)
        capture = open_camera(config)
        calibration_path = Path(config.calibration_path)
        saved_profile = load_profile(calibration_path)
        processor = GestureProcessor(config, saved_profile)
        print(
            f"Gesture lab running - camera {camera_index} at "
            f"{config.frame_width}x{config.frame_height}. Press Q or Esc to quit.",
            flush=True,
        )
        print(
            f"Three-axis calibration: {calibration_path} "
            f"({'loaded' if calibration_path.exists() else 'defaults'}). "
            "Press C for guided calibration.",
            flush=True,
        )

        fps = 0.0
        previous = time.monotonic()
        last_timestamp = -1
        failures = 0
        show_help = False
        show_debug = True
        flash = None
        last_landmarks = None
        last_snapshot = processor.snapshot()

        while True:
            ok, frame = capture.read()
            if not ok or frame is None or frame.size == 0:
                failures += 1
                if failures >= 30:
                    print("Camera stopped returning frames.", file=sys.stderr)
                    break
                time.sleep(0.05)
                continue
            failures = 0

            now = time.monotonic()
            delta = now - previous
            previous = now
            fps += (1.0 / max(delta, 1e-6) - fps) * 0.1

            frame = cv2.flip(frame, 1)
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            timestamp = max(last_timestamp + 1, int(now * 1000))
            last_timestamp = timestamp
            processing_start = time.monotonic()
            gesture, score, landmarks = read_observation(
                rgb, recognizer, timestamp, config
            )
            events = processor.update(
                gesture, score, landmarks,
                frame.shape[1], frame.shape[0], now,
            )
            processing_ms = (time.monotonic() - processing_start) * 1000.0
            processor.record_performance(fps, processing_ms)
            if events:
                _log_events(events, now)
                flash = _flash(events, now)
            measured = processor.consume_calibration_result()
            if measured is not None:
                save_profile(calibration_path, measured)
                processor.set_profile(measured)
                flash = [
                    "THREE-AXIS CALIBRATION SAVED", (0, 255, 0), now + 2.0,
                ]
            last_landmarks = landmarks
            last_snapshot = processor.snapshot()

            draw_overlay(
                frame, last_snapshot, processor, last_landmarks,
                fps, show_help, show_debug, flash,
            )
            cv2.imshow(WINDOW_NAME, frame)

            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), ord("Q"), 27):
                break
            if key in (ord("r"), ord("R")):
                reset_events = processor.reset(time.monotonic())
                _log_events(reset_events, time.monotonic())
                flash = [ "RECALIBRATED - close a fist to grab", (0, 200, 255), now + 1.2]
            elif key in (ord("c"), ord("C")):
                calibrate_events = processor.start_calibration(time.monotonic())
                _log_events(calibrate_events, time.monotonic())
                flash = [
                    "CALIBRATION - show palm, close fist, follow prompts",
                    (0, 255, 0), now + 2.0,
                ]
            elif key in (ord("h"), ord("H")):
                show_help = not show_help
            elif key in (ord("d"), ord("D")):
                show_debug = not show_debug
    except (CameraUnavailableError, VisionUnavailableError) as exc:
        print(f"Gesture lab could not start: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted - shutting down.")
    finally:
        if recognizer is not None:
            recognizer.close()
        if capture is not None:
            capture.release()
        if cv2 is not None:
            cv2.destroyAllWindows()
        print("Camera released, windows closed. Goodbye.")
    return 0


def run_selftest() -> int:
    """Run the pure state-machine/protocol tests; no camera or display."""
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    suite = unittest.defaultTestLoader.discover(
        str(here / "tests"), top_level_dir=str(here)
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, default=GestureConfig().camera_index)
    parser.add_argument(
        "--selftest", action="store_true",
        help="run state-machine/protocol tests without a camera",
    )
    args = parser.parse_args(argv)
    if args.selftest:
        return run_selftest()
    return run_webcam(args.camera)


if __name__ == "__main__":
    raise SystemExit(main())
