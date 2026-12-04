"""Pure gesture state machine shared by the lab, service, and unit tests.

No OpenCV or MediaPipe import is required here: callers pass one MediaPipe
observation per frame (already mirrored) plus a monotonic timestamp.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Deque, Iterable, Protocol, Sequence

from config import (
    CLOSED_FIST,
    IDLE,
    OPEN_PALM,
    PALM_LANDMARKS,
    PULLING,
    RELEASE,
    WAIT_FOR_OPEN_PALM,
    GestureConfig,
)


class LandmarkLike(Protocol):
    x: float
    y: float


@dataclass(frozen=True)
class GestureEvent:
    """A discrete action for the browser. State frames are not events."""

    event: str  # "RELEASE" or "CANCEL"
    power: float = 0.0
    steering_x: float = 0.0
    steering_y: float = 0.0
    reason: str = ""


@dataclass(frozen=True)
class GestureSnapshot:
    phase: str
    hand_present: bool
    gesture: str | None
    confidence: float
    power: float
    steering_x: float
    steering_y: float
    calibrated: bool
    baseline_span: float | None
    centered: bool
    release_count: int
    cancel_count: int
    calibration_message: str

    def to_dict(self) -> dict:
        return asdict(self)


def clip(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def palm_span_px(
    landmarks: Sequence[LandmarkLike], frame_width: int, frame_height: int
) -> float:
    """Apparent palm span (landmarks 5 and 17) as a depth proxy."""
    index = landmarks[5]
    pinky = landmarks[17]
    return math.hypot(
        (index.x - pinky.x) * frame_width,
        (index.y - pinky.y) * frame_height,
    )


def palm_center(landmarks: Sequence[LandmarkLike]) -> tuple[float, float]:
    """Mean of the palm landmarks, stable while fingers open and close."""
    points = [landmarks[index] for index in PALM_LANDMARKS]
    return (
        sum(point.x for point in points) / len(points),
        sum(point.y for point in points) / len(points),
    )


def hand_bbox(landmarks: Sequence[LandmarkLike]) -> tuple[float, float, float, float]:
    xs = [point.x for point in landmarks]
    ys = [point.y for point in landmarks]
    return min(xs), min(ys), max(xs), max(ys)


def normalize_steering(dx_norm: float, deadzone: float) -> float:
    """Map the mirrored-image displacement to neutral 0, left -, right +.

    MediaPipe runs on a mirrored frame, so the raw coordinate moves opposite to
    the physical hand. We keep the original inverse feel: a fist to the
    player's left produces a negative value, which the browser maps to a
    negative world Z offset.
    """
    value = -dx_norm
    if abs(value) < deadzone:
        return 0.0
    return clip(value, -1.0, 1.0)


class GestureProcessor:
    """One hand, one pull at a time, with explicit release/cancel events."""

    def __init__(self, config: GestureConfig | None = None) -> None:
        self.config = config or GestureConfig()
        self._history: Deque[str | None] = deque(maxlen=self.config.gesture_history_size)
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until: float | None = None
        self._hand_present = False
        self._gesture: str | None = None
        self._confidence = 0.0
        self._landmarks: Sequence[LandmarkLike] | None = None
        self._center: tuple[float, float] | None = None
        self._span: float | None = None
        self._anchor: tuple[float, float] | None = None
        self._baseline_span: float | None = None
        self._power = 0.0
        self._peak_power = 0.0
        self._steering_x = 0.0
        self._steering_y = 0.0
        self._latest_steering = (0.0, 0.0)
        self._centered = False
        self._open_streak = 0
        self._last_seen: float | None = None
        self._release_count = 0
        self._cancel_count = 0
        self._message = "Show an open palm near the centre"

    # ---------------------------------------------------------------- commands
    def reset(self, now: float) -> list[GestureEvent]:
        """Recalibrate: cancel an active pull and require a fresh open palm."""
        events: list[GestureEvent] = []
        if self._phase == PULLING:
            events.append(
                GestureEvent(
                    "CANCEL",
                    power=self._power,
                    steering_x=self._steering_x,
                    steering_y=self._steering_y,
                    reason="reset",
                )
            )
            self._cancel_count += 1
        self._clear_pull()
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until = None
        self._history.clear()
        self._open_streak = 0
        self._last_seen = None
        self._message = "Recalibrated - show a centred open palm"
        return events

    # ------------------------------------------------------------------- input
    def update(
        self,
        gesture: str | None,
        confidence: float | None,
        landmarks: Sequence[LandmarkLike] | None,
        frame_width: int,
        frame_height: int,
        now: float,
    ) -> list[GestureEvent]:
        """Advance one frame. `gesture` must already be thresholded."""
        events: list[GestureEvent] = []
        self._hand_present = landmarks is not None
        self._landmarks = landmarks
        self._gesture = gesture

        if self._phase == RELEASE:
            if self._phase_until is not None and now >= self._phase_until:
                self._phase = IDLE
                self._phase_until = None
                self._message = "Close a fist to start a pull"
            return events

        if landmarks is None:
            self._history.append(None)
            self._open_streak = 0
            if (
                self._phase == PULLING
                and self._last_seen is not None
                and now - self._last_seen > self.config.tracking_loss_seconds
            ):
                self._cancel("tracking lost", now, events)
            return events

        valid_gesture = gesture if gesture in (OPEN_PALM, CLOSED_FIST) else None
        score = confidence if confidence is not None else 0.0
        self._confidence = max(0.0, min(1.0, score))
        self._last_seen = now

        cx, cy = palm_center(landmarks)
        raw_span = palm_span_px(landmarks, frame_width, frame_height)
        alpha = self.config.ema_alpha
        if self._center is None or self._span is None:
            self._center = (cx, cy)
            self._span = raw_span
        else:
            px, py = self._center
            self._center = (px + alpha * (cx - px), py + alpha * (cy - py))
            self._span += alpha * (raw_span - self._span)
        smooth_x, smooth_y = self._center
        smooth_span = self._span

        margin = self.config.centered_margin_ratio
        self._centered = margin <= smooth_x <= 1.0 - margin and margin <= smooth_y <= 1.0 - margin

        if self._phase == PULLING:
            if self._outside_safe_area(smooth_x, smooth_y, landmarks):
                self._cancel("hand left the safe area", now, events)
                return events
            self._update_pull(smooth_x, smooth_y, smooth_span, frame_width, frame_height)

        self._history.append(valid_gesture)
        if valid_gesture == OPEN_PALM:
            self._open_streak += 1
        else:
            self._open_streak = 0

        if self._phase == WAIT_FOR_OPEN_PALM:
            if self._stable(OPEN_PALM) and self._centered:
                self._clear_pull()
                self._phase = IDLE
                self._message = "Close a fist to start a pull"
        elif self._phase == IDLE:
            if self._stable(CLOSED_FIST):
                self._begin_pull(raw_span)
        elif self._phase == PULLING:
            if self._open_streak >= self.config.release_confirm_frames:
                if self._peak_power >= self.config.min_release_power:
                    events.append(
                        GestureEvent(
                            "RELEASE",
                            power=self._peak_power,
                            steering_x=self._latest_steering[0],
                            steering_y=self._latest_steering[1],
                            reason="open palm",
                        )
                    )
                    self._release_count += 1
                    self._phase = RELEASE
                    self._phase_until = now + self.config.release_display_seconds
                    self._message = (
                        f"Released at power {self._peak_power:.2f}"
                    )
                    self._clear_pull(keep_message=True)
                else:
                    self._message = "Pull farther before opening your hand"
                    self._phase = IDLE
                    self._clear_pull(keep_message=True)

        return events

    def snapshot(self) -> GestureSnapshot:
        baseline = self._baseline_span if self._phase == PULLING else None
        return GestureSnapshot(
            phase=self._phase,
            hand_present=self._hand_present,
            gesture=self._gesture,
            confidence=self._confidence,
            power=self._power if self._phase == PULLING else 0.0,
            steering_x=self._latest_steering[0] if self._phase == PULLING else 0.0,
            steering_y=self._latest_steering[1] if self._phase == PULLING else 0.0,
            calibrated=self._baseline_span is not None and self._phase == PULLING,
            baseline_span=baseline,
            centered=self._centered,
            release_count=self._release_count,
            cancel_count=self._cancel_count,
            calibration_message=self._message,
        )

    # ----------------------------------------------------------- lab/debug views
    @property
    def anchor(self) -> tuple[float, float] | None:
        return self._anchor

    @property
    def center(self) -> tuple[float, float] | None:
        return self._center

    @property
    def history_text(self) -> str:
        return "".join(
            "O" if item == OPEN_PALM else "C" if item == CLOSED_FIST else "?"
            for item in self._history
        )

    # ---------------------------------------------------------------- internals
    def _stable(self, name: str) -> bool:
        if len(self._history) < self.config.gesture_stable_count:
            return False
        recent = list(self._history)
        return sum(1 for item in recent if item == name) >= self.config.gesture_stable_count

    def _begin_pull(self, raw_span: float) -> None:
        if not (
            self.config.min_baseline_span_px
            <= raw_span
            <= self.config.max_baseline_span_px
        ):
            self._message = (
                "Palm span out of range - move to a normal distance and close a fist"
            )
            return
        if self._center is None:
            return
        # Drop the stale open-palm EMA immediately; otherwise the first pull
        # frames report zero shrink while the smoothed span catches up.
        self._span = raw_span
        self._anchor = self._center
        self._baseline_span = raw_span
        self._power = 0.0
        self._peak_power = 0.0
        self._steering_x = 0.0
        self._steering_y = 0.0
        self._latest_steering = (0.0, 0.0)
        self._phase = PULLING
        self._message = "Pull the fist toward you; open your palm to release"

    def _update_pull(
        self,
        center_x: float,
        center_y: float,
        smooth_span: float,
        frame_width: int,
        frame_height: int,
    ) -> None:
        if self._anchor is None or self._baseline_span is None:
            return
        baseline = self._baseline_span
        shrink = clip(1.0 - smooth_span / baseline, -1.0, 1.0)
        power = clip(
            (shrink - self.config.min_shrink)
            / (self.config.max_shrink - self.config.min_shrink),
            0.0,
            1.0,
        )
        self._power = power
        # Peak power and latest aim are deliberately independent: opening the
        # hand to release collapses the span, but the shot must keep the power
        # reached with the fist and the most recent lateral position.
        self._peak_power = max(self._peak_power, power)

        dx_norm = (center_x - self._anchor[0]) * frame_width / baseline
        steering_x = normalize_steering(dx_norm, self.config.steering_deadzone)
        if self.config.enable_vertical_aim:
            dy_norm = (self._anchor[1] - center_y) * frame_height / baseline
            steering_y = clip(
                dy_norm * self.config.vertical_aim_scale, -1.0, 1.0
            )
        else:
            steering_y = 0.0
        self._steering_x = steering_x
        self._steering_y = steering_y
        self._latest_steering = (steering_x, steering_y)

    def _outside_safe_area(
        self,
        center_x: float,
        center_y: float,
        landmarks: Sequence[LandmarkLike],
    ) -> bool:
        margin = self.config.edge_margin_ratio
        if (
            center_x < margin
            or center_x > 1.0 - margin
            or center_y < margin
            or center_y > 1.0 - margin
        ):
            return True
        x0, y0, x1, y1 = hand_bbox(landmarks)
        return x0 < margin or x1 > 1.0 - margin or y0 < margin or y1 > 1.0 - margin

    def _cancel(self, reason: str, now: float, events: list[GestureEvent]) -> None:
        del now  # Timestamp kept for symmetry with update(); the event has no time.
        events.append(
            GestureEvent(
                "CANCEL",
                power=self._power,
                steering_x=self._steering_x,
                steering_y=self._steering_y,
                reason=reason,
            )
        )
        self._cancel_count += 1
        self._clear_pull()
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until = None
        self._open_streak = 0
        self._history.clear()
        self._message = f"Pull cancelled - {reason}"

    def _clear_pull(self, keep_message: bool = False) -> None:
        self._anchor = None
        self._baseline_span = None
        self._power = 0.0
        self._peak_power = 0.0
        self._steering_x = 0.0
        self._steering_y = 0.0
        self._latest_steering = (0.0, 0.0)
        if not keep_message:
            self._message = "Show an open palm near the centre"


def events_to_log(events: Iterable[GestureEvent], now: float) -> list[dict]:
    """Legacy lab log shape, retained for backwards-compatible debugging."""
    return [
        {
            "event": event.event,
            "power": round(event.power, 4),
            "steeringX": round(event.steering_x, 4),
            "steeringY": round(event.steering_y, 4),
            "reason": event.reason,
            "timestamp": round(now, 2),
        }
        for event in events
    ]
