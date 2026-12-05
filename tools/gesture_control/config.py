"""Shared tuning for the Monkey Sling gesture lab and WebSocket service.

The control model is three independent axes, all measured in *normalised frame
fractions* (0..1 of the captured image), never in pixels and never relative to
the apparent size of the hand:

- depth (apparent palm scale shrink) -> power        [0, 1]
- vertical hand height                -> pitch        steeringY [-1, 1]
- lateral hand position               -> yaw          steeringX [-1, 1]

Hand-size-relative axis ranges were the original design; they saturate after
roughly 8-12% of the frame because a hand is only ~100 px wide, which is the
main reason the interaction felt restricted. Frame fractions give the whole
calibrated travel range the player can actually see in the preview.

Camera-space launch limits (degrees) live in `src/gameplay/CVAimConfig.ts`
because they are applied when the browser builds the 3D launch direction.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_MODEL_PATH = BASE_DIR / "models" / "gesture_recognizer.task"
DEFAULT_CALIBRATION_PATH = BASE_DIR / "calibration.json"
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/gesture_recognizer/"
    "gesture_recognizer/float16/latest/gesture_recognizer.task"
)

OPEN_PALM = "Open_Palm"
CLOSED_FIST = "Closed_Fist"
PARTIAL_HAND = "Partial_Hand"
INTERACTION_IDLE = "IDLE"
INTERACTION_GRABBED = "GRABBED"
INTERACTION_RELEASE = "READY_TO_RELEASE"

WAIT_FOR_OPEN_PALM = "WAIT_FOR_OPEN_PALM"
IDLE = "IDLE"
PULLING = "PULLING"
RELEASE = "RELEASE"

HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
)

PALM_LANDMARKS = (0, 5, 9, 13, 17)

PALM_SCALE_PAIRS = ((5, 17), (0, 9), (0, 5), (0, 17), (5, 9), (9, 13), (13, 17))

FINGER_CHAINS = (
    (5, 6, 7, 8),
    (9, 10, 11, 12),
    (13, 14, 15, 16),
    (17, 18, 19, 20),
)
THUMB_CHAIN = (2, 3, 4)

CV_CONTROL_CONFIG = {
    "power": {"deadzone": 0.02, "smoothing": 0.45},
    "pitch": {
        "min_degrees": -8.0,
        "neutral_degrees": 16.0,
        "max_degrees": 32.0,
        "deadzone": 0.02,
        "smoothing": 0.35,
    },
    "yaw": {
        "min_degrees": -22.0,
        "max_degrees": 22.0,
        "deadzone": 0.02,
        "smoothing": 0.35,
    },
}

DEFAULT_DEPTH_MIN_RATIO = 0.62
DEFAULT_VERTICAL_LOW = -0.20
DEFAULT_VERTICAL_HIGH = 0.22
DEFAULT_LATERAL_LEFT = -0.26
DEFAULT_LATERAL_RIGHT = 0.26

DEFAULT_ORIGINS = (
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
)


@dataclass(frozen=True)
class GestureConfig:
    camera_index: int = 0
    frame_width: int = 1280
    frame_height: int = 720
    camera_fps: int = 30
    camera_fourcc: str = "MJPG"
    camera_buffer_size: int = 1

    min_hand_detection_confidence: float = 0.5
    min_hand_presence_confidence: float = 0.5
    min_tracking_confidence: float = 0.5
    gesture_score_threshold: float = 0.45

    gesture_history_size: int = 7
    gesture_stable_count: int = 5
    release_confirm_frames: int = 3
    recognition_error_limit: int = 30

    center_min_cutoff: float = 2.5
    center_beta: float = 0.02
    center_derivative_cutoff: float = 1.0
    scale_min_cutoff: float = 1.0
    scale_beta: float = 0.10
    scale_derivative_cutoff: float = 1.0
    ema_alpha: float = 0.25

    geometry_min_confidence: float = 0.55
    geometry_override_confidence: float = 0.70
    model_trust_confidence: float = 0.85
    finger_extended_score: float = 0.62
    finger_curled_score: float = 0.38
    thumb_open_score: float = 0.58

    tracking_loss_seconds: float = 0.35
    centered_margin_ratio: float = 0.02
    release_display_seconds: float = 1.0
    cancel_display_seconds: float = 1.2
    release_cooldown_seconds: float = 0.25

    power_deadzone: float = CV_CONTROL_CONFIG["power"]["deadzone"]
    power_smoothing: float = CV_CONTROL_CONFIG["power"]["smoothing"]
    min_release_power: float = 0.20

    enable_vertical_aim: bool = True
    pitch_deadzone: float = CV_CONTROL_CONFIG["pitch"]["deadzone"]
    pitch_smoothing: float = CV_CONTROL_CONFIG["pitch"]["smoothing"]

    yaw_deadzone: float = CV_CONTROL_CONFIG["yaw"]["deadzone"]
    yaw_smoothing: float = CV_CONTROL_CONFIG["yaw"]["smoothing"]

    calibration_enabled: bool = True
    calibration_path: str = str(DEFAULT_CALIBRATION_PATH)
    calibration_step_seconds: float = 3.0
    calibration_neutral_seconds: float = 1.2

    min_baseline_ratio: float = 0.035
    max_baseline_ratio: float = 0.90

    preview_enabled: bool = True
    preview_host: str = "127.0.0.1"
    preview_port: int = 8766
    preview_fps: float = 15.0
    preview_quality: int = 72
    preview_max_width: int = 720

    server_host: str = "127.0.0.1"
    server_port: int = 8765
    state_hz: float = 30.0
    max_client_message_bytes: int = 4096
    allowed_origins: tuple[str, ...] = field(default_factory=lambda: DEFAULT_ORIGINS)

    @property
    def state_interval(self) -> float:
        return 1.0 / self.state_hz

    @property
    def preview_interval(self) -> float:
        return 1.0 / max(self.preview_fps, 1.0)


def env_origins() -> tuple[str, ...]:
    """Extra or replacement origins: MONKEY_SLING_CV_ORIGINS=a,b."""
    raw = os.environ.get("MONKEY_SLING_CV_ORIGINS", "").strip()
    if not raw:
        return DEFAULT_ORIGINS
    return tuple(item.strip() for item in raw.split(",") if item.strip())
