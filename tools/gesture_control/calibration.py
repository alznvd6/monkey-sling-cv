"""Per-user three-axis calibration: ranges, guided session, local persistence.

Profile version 2 stores every axis range as a *normalised frame fraction*, the
same units the control mapping consumes:

- ``depth_min_ratio``: apparent palm scale / fist-engage scale at maximum draw.
  Dimensionless, so it survives a different camera or hand size.
- ``vertical_low/high``: up-positive palm displacement as a fraction of frame
  height at the lowest/highest pitch.
- ``lateral_left/right``: frame-width fraction (positive = to the player's
  right, matching the mirrored preview) at full yaw.

Version 1 used hand-width units, which saturated the aim after ~8% of the frame.
Those files are rejected rather than migrated: the old defaults are the very
values this version exists to replace.

No image data or personal identifiers are stored. The JSON file is gitignored.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from config import (
    DEFAULT_DEPTH_MIN_RATIO,
    DEFAULT_LATERAL_LEFT,
    DEFAULT_LATERAL_RIGHT,
    DEFAULT_VERTICAL_HIGH,
    DEFAULT_VERTICAL_LOW,
)

CALIBRATION_VERSION = 2

NEUTRAL = "NEUTRAL"
DEPTH = "DEPTH"
VERTICAL = "VERTICAL"
LATERAL = "LATERAL"
DONE = "DONE"

STEP_ORDER = (NEUTRAL, DEPTH, VERTICAL, LATERAL)

PROMPTS = {
    NEUTRAL: "Hold the fist naturally at your comfortable neutral position",
    DEPTH: "Push the fist AWAY from the camera to your comfortable maximum",
    VERTICAL: "Move the fist DOWN low, then UP high",
    LATERAL: "Move the fist to your LEFT, then to your RIGHT",
    DONE: "Calibration complete - saved",
}


def _finite(value: Any, fallback: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    number = float(value)
    return number if math.isfinite(number) else fallback


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


@dataclass(frozen=True)
class CalibrationProfile:
    version: int = CALIBRATION_VERSION
    depth_min_ratio: float = DEFAULT_DEPTH_MIN_RATIO
    vertical_low: float = DEFAULT_VERTICAL_LOW
    vertical_high: float = DEFAULT_VERTICAL_HIGH
    lateral_left: float = DEFAULT_LATERAL_LEFT
    lateral_right: float = DEFAULT_LATERAL_RIGHT
    measured: bool = False
    saved_at: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def defaults(cls) -> "CalibrationProfile":
        return cls()

    @classmethod
    def from_dict(cls, raw: Any) -> "CalibrationProfile | None":
        if not isinstance(raw, dict):
            return None
        if raw.get("version") != CALIBRATION_VERSION:
            return None

        depth = _clamp(
            _finite(raw.get("depth_min_ratio"), DEFAULT_DEPTH_MIN_RATIO), 0.45, 0.95
        )
        low = _clamp(_finite(raw.get("vertical_low"), DEFAULT_VERTICAL_LOW), -0.45, 0.0)
        high = _clamp(
            _finite(raw.get("vertical_high"), DEFAULT_VERTICAL_HIGH), 0.0, 0.45
        )
        if high - low < 0.10:
            low, high = DEFAULT_VERTICAL_LOW, DEFAULT_VERTICAL_HIGH
        left = _clamp(
            _finite(raw.get("lateral_left"), DEFAULT_LATERAL_LEFT), -0.48, 0.0
        )
        right = _clamp(
            _finite(raw.get("lateral_right"), DEFAULT_LATERAL_RIGHT), 0.0, 0.48
        )
        if right - left < 0.16:
            left, right = DEFAULT_LATERAL_LEFT, DEFAULT_LATERAL_RIGHT
        return cls(
            depth_min_ratio=depth,
            vertical_low=low,
            vertical_high=high,
            lateral_left=left,
            lateral_right=right,
            measured=bool(raw.get("measured", False)),
            saved_at=_finite(raw.get("saved_at"), 0.0),
        )


def load_profile(path: Path) -> CalibrationProfile | None:
    """Read a saved profile, returning None for missing or invalid files."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return CalibrationProfile.from_dict(raw)


def save_profile(path: Path, profile: CalibrationProfile) -> bool:
    """Atomically persist a profile. Never raises on I/O failure."""
    payload = json.dumps(profile.to_dict(), indent=2, sort_keys=True)
    temp_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        return True
    except OSError:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        return False


@dataclass
class CalibrationSession:
    """Timed guided capture. One session lives inside a single PULLING phase."""

    step_started: float
    step_index: int = 0
    depth_min_ratio: float = 1.0
    vertical_low: float = 0.0
    vertical_high: float = 0.0
    lateral_left: float = 0.0
    lateral_right: float = 0.0
    samples: int = 0
    done: bool = False

    @property
    def step(self) -> str:
        if self.done or self.step_index >= len(STEP_ORDER):
            return DONE
        return STEP_ORDER[self.step_index]

    @property
    def prompt(self) -> str:
        return PROMPTS[self.step]

    def duration(self, neutral_seconds: float, step_seconds: float) -> float:
        return neutral_seconds if self.step == NEUTRAL else step_seconds

    def observe(
        self,
        now: float,
        dy: float,
        dx: float,
        depth_ratio: float,
        neutral_seconds: float,
        step_seconds: float,
    ) -> None:
        """Record one frame, advancing timed steps as they expire."""
        if self.done:
            return
        step = self.step
        self.samples += 1
        if step == DEPTH:
            self.depth_min_ratio = min(self.depth_min_ratio, depth_ratio)
        elif step == VERTICAL:
            self.vertical_low = min(self.vertical_low, dy)
            self.vertical_high = max(self.vertical_high, dy)
        elif step == LATERAL:
            self.lateral_left = min(self.lateral_left, dx)
            self.lateral_right = max(self.lateral_right, dx)

        if now - self.step_started >= self.duration(neutral_seconds, step_seconds):
            self.step_index += 1
            self.step_started = now
            if self.step_index >= len(STEP_ORDER):
                self.done = True

    def build_profile(self) -> CalibrationProfile:
        depth_ok = 0.45 <= self.depth_min_ratio <= 0.94
        vertical_range = self.vertical_high - self.vertical_low
        vertical_ok = vertical_range >= 0.10
        lateral_ok = (
            self.lateral_right >= 0.05
            and self.lateral_left <= -0.05
            and (self.lateral_right - self.lateral_left) >= 0.16
        )

        depth = (
            _clamp(self.depth_min_ratio, 0.45, 0.94)
            if depth_ok
            else DEFAULT_DEPTH_MIN_RATIO
        )
        if vertical_ok:
            low = _clamp(self.vertical_low, -0.45, -0.03)
            high = _clamp(self.vertical_high, 0.03, 0.45)
            if high - low < 0.10:
                low, high = DEFAULT_VERTICAL_LOW, DEFAULT_VERTICAL_HIGH
        else:
            low, high = DEFAULT_VERTICAL_LOW, DEFAULT_VERTICAL_HIGH
        if lateral_ok:
            left = _clamp(self.lateral_left, -0.48, -0.03)
            right = _clamp(self.lateral_right, 0.03, 0.48)
            if right - left < 0.10:
                left, right = DEFAULT_LATERAL_LEFT, DEFAULT_LATERAL_RIGHT
        else:
            left, right = DEFAULT_LATERAL_LEFT, DEFAULT_LATERAL_RIGHT

        return CalibrationProfile(
            depth_min_ratio=depth,
            vertical_low=low,
            vertical_high=high,
            lateral_left=left,
            lateral_right=right,
            measured=bool(depth_ok or vertical_ok or lateral_ok),
            saved_at=time.time(),
        )
