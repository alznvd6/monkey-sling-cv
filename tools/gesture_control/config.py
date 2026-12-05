"""Shared tuning for the Monkey Sling gesture lab and WebSocket service.

The control model is three independent axes:

- depth (apparent palm scale) -> power        [0, 1]
- vertical hand height        -> pitch        steeringY [-1, 1] (-1 flat, +1 max)
- lateral hand position       -> yaw          steeringX [-1, 1] (-1 left, +1 right)

`CV_CONTROL_CONFIG` is the single source of truth for the normalised tuning.
Camera-space degree limits live in `src/gameplay/CVAimConfig.ts` because they
are applied when the browser builds the 3D launch direction.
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

# The palm survives finger extension; the mean of all 21 landmarks does not.
# Using these five points prevents the aim from jumping when the hand opens to
# release a shot.
PALM_LANDMARKS = (0, 5, 9, 13, 17)

# Several palm measurements instead of a single projected distance. A hand
# rotated about the view axis foreshortens individual pairs differently; the
# median of these palm-chord lengths changes far less than the 5-17 span alone.
# All lengths scale linearly with apparent hand size (and therefore with
# distance), so the median is a robust relative-depth proxy.
PALM_SCALE_PAIRS = ((5, 17), (0, 9), (0, 5), (0, 17), (5, 9), (9, 13), (13, 17))

# Calibration defaults, expressed in hand-relative units (see calibration.py).
DEFAULT_DEPTH_MIN_RATIO = 0.74
DEFAULT_VERTICAL_LOW = -0.35
DEFAULT_VERTICAL_HIGH = 0.65
DEFAULT_LATERAL_LEFT = -0.55
DEFAULT_LATERAL_RIGHT = 0.55

CV_CONTROL_CONFIG = {
    "power": {
        "min": 0.0,
        "max": 1.0,
        "deadzone": 0.04,
        "smoothing": 0.25,
    },
    "pitch": {
        "min_degrees": 0.0,
        "max_degrees": 30.0,
        "deadzone": 0.05,
        "smoothing": 0.20,
    },
    "yaw": {
        "min_degrees": -18.0,
        "max_degrees": 18.0,
        "deadzone": 0.08,
        "smoothing": 0.20,
    },
}

DEFAULT_ORIGINS = (
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
)


@dataclass(frozen=True)
class GestureConfig:
    camera_index: int = 0
    frame_width: int = 640
    frame_height: int = 480

    min_hand_detection_confidence: float = 0.6
    min_hand_presence_confidence: float = 0.6
    min_tracking_confidence: float = 0.6
    gesture_score_threshold: float = 0.65

    gesture_history_size: int = 5
    gesture_stable_count: int = 4
    release_confirm_frames: int = 3
    ema_alpha: float = 0.25

    tracking_loss_seconds: float = 0.20
    edge_margin_ratio: float = 0.03
    centered_margin_ratio: float = 0.15
    release_display_seconds: float = 1.0
    cancel_display_seconds: float = 1.2

    # Axis 1: apparent palm scale shrink relative to the fist-engage baseline.
    power_deadzone: float = CV_CONTROL_CONFIG["power"]["deadzone"]
    power_smoothing: float = CV_CONTROL_CONFIG["power"]["smoothing"]
    min_shrink: float = 0.04
    max_shrink: float = 0.25
    # 0.20 maps to a 0.48 m draw, which clears the game's 0.45 m minimum.
    min_release_power: float = 0.20

    # Axis 2: vertical hand height -> pitch. Deadzone is in hand-relative units
    # around the fist anchor; smoothing is a per-frame EMA weight.
    enable_vertical_aim: bool = True
    pitch_deadzone: float = CV_CONTROL_CONFIG["pitch"]["deadzone"]
    pitch_smoothing: float = CV_CONTROL_CONFIG["pitch"]["smoothing"]

    # Axis 3: lateral hand position -> yaw (inverse target mapping).
    yaw_deadzone: float = CV_CONTROL_CONFIG["yaw"]["deadzone"]
    yaw_smoothing: float = CV_CONTROL_CONFIG["yaw"]["smoothing"]

    # Guided calibration. Times are per step; the neutral step is shorter.
    calibration_enabled: bool = True
    calibration_path: str = str(DEFAULT_CALIBRATION_PATH)
    calibration_step_seconds: float = 3.0
    calibration_neutral_seconds: float = 1.2

    # Calibration guards: reject impossible palm scales rather than dividing
    # by them, and expose the captured baseline to the UI. These are median
    # palm-chord lengths in pixels, not the raw 5-17 span.
    min_baseline_span_px: float = 25.0
    max_baseline_span_px: float = 420.0

    server_host: str = "127.0.0.1"
    server_port: int = 8765
    state_hz: float = 20.0
    max_client_message_bytes: int = 4096
    allowed_origins: tuple[str, ...] = field(default_factory=lambda: DEFAULT_ORIGINS)

    @property
    def state_interval(self) -> float:
        return 1.0 / self.state_hz


def env_origins() -> tuple[str, ...]:
    """Extra or replacement origins: MONKEY_SLING_CV_ORIGINS=a,b."""
    raw = os.environ.get("MONKEY_SLING_CV_ORIGINS", "").strip()
    if not raw:
        return DEFAULT_ORIGINS
    return tuple(item.strip() for item in raw.split(",") if item.strip())
