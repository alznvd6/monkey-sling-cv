"""Shared tuning for the Monkey Sling gesture lab and WebSocket service.

The defaults were preserved from the supplied lab script where they still made
sense. Steering is now neutral at the fist anchor, normalised to [-1, 1], and
the release threshold is high enough that a release can clear the game's own
minimum draw (0.45 / 2.4 = 0.1875). Values are read once at process start.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_MODEL_PATH = BASE_DIR / "models" / "gesture_recognizer.task"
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

    min_shrink: float = 0.04
    max_shrink: float = 0.25
    # 0.20 maps to a 0.48 m draw, which clears the game's 0.45 m minimum.
    min_release_power: float = 0.20

    # Steering is (palm movement / baseline palm span). A full-screen-width
    # movement is far beyond 0.9 spans, so this caps comfortably.
    steering_full_scale: float = 0.9
    steering_deadzone: float = 0.12

    enable_vertical_aim: bool = False
    vertical_aim_scale: float = 0.6

    # Calibration guards: reject impossible palm spans rather than dividing by
    # them, and expose the captured baseline to the UI.
    min_baseline_span_px: float = 40.0
    max_baseline_span_px: float = 500.0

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
