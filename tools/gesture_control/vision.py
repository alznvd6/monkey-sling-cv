"""MediaPipe Tasks wrapper shared by the lab and the service.

MediaPipe is imported lazily so protocol/core tests never need OpenCV, a camera,
or the native runtime.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from config import GestureConfig


class VisionUnavailableError(RuntimeError):
    """MediaPipe/OpenCV are missing or the model cannot be loaded."""


class CameraUnavailableError(RuntimeError):
    """The webcam could not be opened or stopped delivering frames."""


def build_recognizer(model_path: Path, config: GestureConfig):
    if not model_path.is_file():
        raise VisionUnavailableError(
            f"gesture model not found at {model_path}. "
            "Run `python download_model.py` in tools/gesture_control."
        )
    try:
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions
        from mediapipe.tasks.python import vision as mp_vision
    except ImportError as exc:
        raise VisionUnavailableError(
            "MediaPipe is not installed. Use the Python 3.12 venv and "
            "`pip install -r requirements.txt`."
        ) from exc

    options = mp_vision.GestureRecognizerOptions(
        base_options=BaseOptions(model_asset_path=str(model_path)),
        running_mode=mp_vision.RunningMode.VIDEO,
        num_hands=1,
        min_hand_detection_confidence=config.min_hand_detection_confidence,
        min_hand_presence_confidence=config.min_hand_presence_confidence,
        min_tracking_confidence=config.min_tracking_confidence,
    )
    try:
        return mp_vision.GestureRecognizer.create_from_options(options)
    except Exception as exc:  # native runtime errors vary by platform
        raise VisionUnavailableError(f"could not load gesture model: {exc}") from exc


def open_camera(config: GestureConfig):
    try:
        import cv2
    except ImportError as exc:
        raise VisionUnavailableError(
            "OpenCV is not installed. Use the Python 3.12 venv and "
            "`pip install -r requirements.txt`."
        ) from exc

    capture = cv2.VideoCapture(config.camera_index)
    if not capture.isOpened():
        capture.release()
        raise CameraUnavailableError(
            f"could not open camera index {config.camera_index}. "
            "Close other camera apps or choose another index."
        )
    capture.set(cv2.CAP_PROP_FRAME_WIDTH, config.frame_width)
    capture.set(cv2.CAP_PROP_FRAME_HEIGHT, config.frame_height)
    return capture


def make_mp_image(rgb_frame):
    import mediapipe as mp

    return mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)


def read_observation(frame, recognizer, timestamp_ms: int, config: GestureConfig):
    """Return (gesture|None, score|None, landmarks|None) for one RGB frame."""
    image = make_mp_image(frame)
    result = recognizer.recognize_for_video(image, timestamp_ms)
    return extract_detection(result, config.gesture_score_threshold)


def extract_detection(result, score_threshold: float):
    if not result.hand_landmarks:
        return None, None, None
    landmarks: Sequence = result.hand_landmarks[0]
    gesture = None
    score = None
    if result.gestures and result.gestures[0]:
        top = result.gestures[0][0]
        gesture = top.category_name
        score = float(top.score)
        if score < score_threshold:
            gesture = None
    return gesture, score, landmarks
