"""Pure three-axis gesture state machine shared by the lab, service, and tests.

No OpenCV or MediaPipe import is required here: callers pass one MediaPipe
observation per frame (already mirrored) plus a monotonic timestamp.

Control semantics
-----------------
power      [0, 1]  apparent palm shrink -> draw strength; fist moving AWAY
                   from the camera increases power.
steeringY  [-1, 1] vertical hand height -> pitch; -1 = configured minimum
                   (near-horizontal), +1 = configured maximum elevation.
steeringX  [-1, 1] lateral hand position -> yaw; +1 aims at the shooter's
                   right (world +Z), -1 aims left. Because the image is
                   mirrored, a fist to the player's LEFT produces +1.

Depth is calibrated relative depth from a robust median palm scale, never
fabricated absolute metres.
"""

from __future__ import annotations

import math
import statistics
from collections import deque
from dataclasses import asdict, dataclass
from typing import Deque, Iterable, Protocol, Sequence

from calibration import CalibrationProfile, CalibrationSession
from config import (
    CLOSED_FIST,
    IDLE,
    OPEN_PALM,
    PALM_LANDMARKS,
    PALM_SCALE_PAIRS,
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
    # Diagnostics for the panel and the optional debug view. Defaults keep
    # older constructors (tests, tools) source-compatible.
    calibrating: bool = False
    calibration_step: str = ""
    depth_ratio: float = 1.0
    elevation: float = 0.0
    lateral: float = 0.0
    fps: float = 0.0
    processing_ms: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def clip(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def ema(current: float, target: float, alpha: float) -> float:
    """Exponential moving average with a clamped, finite weight."""
    weight = clip(alpha, 0.0, 1.0)
    return current + weight * (target - current)


def palm_span_px(
    landmarks: Sequence[LandmarkLike], frame_width: int, frame_height: int
) -> float:
    """Legacy single-pair apparent span (landmarks 5 and 17)."""
    index = landmarks[5]
    pinky = landmarks[17]
    return math.hypot(
        (index.x - pinky.x) * frame_width,
        (index.y - pinky.y) * frame_height,
    )


def palm_scale_px(
    landmarks: Sequence[LandmarkLike], frame_width: int, frame_height: int
) -> float:
    """Robust apparent palm scale from several aspect-corrected palm chords.

    A hand rotated about the viewing axis foreshortens some chords but not
    others; the median is far less sensitive to that than the 5-17 span alone.
    The value is a relative-size proxy, not a distance in metres.
    """
    lengths = []
    for first, second in PALM_SCALE_PAIRS:
        a = landmarks[first]
        b = landmarks[second]
        lengths.append(
            math.hypot(
                (a.x - b.x) * frame_width,
                (a.y - b.y) * frame_height,
            )
        )
    lengths.sort()
    return lengths[len(lengths) // 2]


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
    """Map hand-relative image-right dx to the inverse yaw convention.

    Mirrored image: +dx is the player's right. The game wants a right-hand
    move to aim left, so the sign is inverted. +1 aims at world +Z.
    """
    if abs(dx_norm) < deadzone:
        return 0.0
    return clip(-dx_norm, -1.0, 1.0)


class GestureProcessor:
    """One hand, one pull at a time, with explicit release/cancel events."""

    def __init__(
        self,
        config: GestureConfig | None = None,
        profile: CalibrationProfile | None = None,
    ) -> None:
        self.config = config or GestureConfig()
        self._profile = profile or CalibrationProfile.defaults()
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
        self._baseline_scale: float | None = None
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

        # Raw axis readings for calibration and debug (not smoothed).
        self._raw_dy = 0.0
        self._raw_dx = 0.0
        self._raw_depth_ratio = 1.0
        self._elevation = 0.0
        self._lateral = 0.0
        self._fps = 0.0
        self._processing_ms = 0.0

        self._calibration: CalibrationSession | None = None
        self._calibration_requested = False
        self._pending_calibration: CalibrationProfile | None = None

    # ---------------------------------------------------------------- commands
    def reset(self, now: float) -> list[GestureEvent]:
        """Recalibrate: cancel an active pull and require a fresh open palm."""
        del now  # Kept for API symmetry; timestamps are not stored here.
        events: list[GestureEvent] = []
        was_calibrating = (
            self._calibration is not None or self._calibration_requested
        )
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
        self._calibration = None
        self._calibration_requested = False
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until = None
        self._history.clear()
        self._open_streak = 0
        self._last_seen = None
        self._message = (
            "Calibration cancelled - show a centred open palm"
            if was_calibrating
            else "Recalibrated - show a centred open palm"
        )
        return events

    def start_calibration(self, now: float) -> list[GestureEvent]:
        """Enter guided calibration; the next fist pull captures the ranges."""
        del now
        events: list[GestureEvent] = []
        if not self.config.calibration_enabled:
            self._message = "Guided calibration is disabled"
            return events
        if self._phase == PULLING:
            events.append(
                GestureEvent(
                    "CANCEL",
                    power=self._power,
                    steering_x=self._steering_x,
                    steering_y=self._steering_y,
                    reason="calibration started",
                )
            )
            self._cancel_count += 1
        self._clear_pull()
        self._calibration = None
        self._calibration_requested = True
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until = None
        self._history.clear()
        self._open_streak = 0
        self._last_seen = None
        self._message = "Calibration: show a centred open palm, then close a fist"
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
        raw_scale = palm_scale_px(landmarks, frame_width, frame_height)
        alpha = self.config.ema_alpha
        if self._center is None or self._span is None:
            self._center = (cx, cy)
            self._span = raw_scale
        else:
            px, py = self._center
            self._center = (px + alpha * (cx - px), py + alpha * (cy - py))
            self._span += alpha * (raw_scale - self._span)
        smooth_x, smooth_y = self._center
        smooth_scale = max(self._span, 1e-3)

        margin = self.config.centered_margin_ratio
        self._centered = (
            margin <= smooth_x <= 1.0 - margin
            and margin <= smooth_y <= 1.0 - margin
        )

        if self._phase == PULLING:
            # Calibration deliberately asks for extreme vertical/lateral
            # positions, so only normal pulls enforce the safe-area abort.
            if self._calibration is None and self._outside_safe_area(
                smooth_x, smooth_y, landmarks
            ):
                self._cancel("hand left the safe area", now, events)
                return events
            if valid_gesture == CLOSED_FIST:
                self._update_pull(
                    smooth_x, smooth_y, smooth_scale, frame_width, frame_height
                )
            if self._calibration is not None:
                session = self._calibration
                # Only a closed fist feeds the guided capture; opening the hand
                # ends the attempt below and must never complete the session.
                if valid_gesture == CLOSED_FIST:
                    session.observe(
                        now,
                        self._raw_dy,
                        self._raw_dx,
                        self._raw_depth_ratio,
                        self.config.calibration_neutral_seconds,
                        self.config.calibration_step_seconds,
                    )
                if session.done:
                    self._pending_calibration = session.build_profile()
                    events.append(
                        GestureEvent(
                            "CANCEL",
                            power=self._power,
                            steering_x=self._steering_x,
                            steering_y=self._steering_y,
                            reason="calibration complete",
                        )
                    )
                    self._cancel_count += 1
                    self._clear_pull()
                    self._calibration = None
                    self._calibration_requested = False
                    self._phase = WAIT_FOR_OPEN_PALM
                    self._phase_until = None
                    self._open_streak = 0
                    self._message = "Calibration saved - show a centred open palm"
                    return events
                self._message = session.prompt
                if self._open_streak >= self.config.release_confirm_frames:
                    self._abort_calibration("calibration interrupted", events)
                    return events

        self._history.append(valid_gesture)
        if valid_gesture == OPEN_PALM:
            self._open_streak += 1
        else:
            self._open_streak = 0

        if self._phase == WAIT_FOR_OPEN_PALM:
            if self._stable(OPEN_PALM) and self._centered:
                self._clear_pull()
                self._phase = IDLE
                self._message = (
                    "Calibration ready - close a fist to begin"
                    if self._calibration_requested
                    else "Close a fist to start a pull"
                )
        elif self._phase == IDLE:
            if self._stable(CLOSED_FIST):
                self._begin_pull(raw_scale, now)
        elif self._phase == PULLING and self._calibration is None:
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
                    self._message = f"Released at power {self._peak_power:.2f}"
                    self._clear_pull(keep_message=True)
                else:
                    self._message = "Pull farther before opening your hand"
                    self._phase = IDLE
                    self._clear_pull(keep_message=True)

        return events

    def record_performance(self, fps: float, processing_ms: float) -> None:
        """Latest recognition loop timing, surfaced in state/debug UI."""
        self._fps = max(0.0, fps)
        self._processing_ms = max(0.0, processing_ms)

    def consume_calibration_result(self) -> CalibrationProfile | None:
        """Return a freshly measured profile exactly once (service saves it)."""
        result = self._pending_calibration
        self._pending_calibration = None
        return result

    def set_profile(self, profile: CalibrationProfile) -> None:
        """Apply a loaded/measured profile to subsequent pulls."""
        self._profile = profile

    def snapshot(self) -> GestureSnapshot:
        pulling = self._phase == PULLING
        baseline = self._baseline_scale if pulling else None
        return GestureSnapshot(
            phase=self._phase,
            hand_present=self._hand_present,
            gesture=self._gesture,
            confidence=self._confidence,
            power=self._power if pulling else 0.0,
            steering_x=self._latest_steering[0] if pulling else 0.0,
            steering_y=self._latest_steering[1] if pulling else 0.0,
            calibrated=self._baseline_scale is not None and pulling,
            baseline_span=baseline,
            centered=self._centered,
            release_count=self._release_count,
            cancel_count=self._cancel_count,
            calibration_message=self._message,
            calibrating=(
                self._calibration is not None or self._calibration_requested
            ),
            calibration_step=(
                self._calibration.step if self._calibration is not None else ""
            ),
            depth_ratio=self._raw_depth_ratio if pulling else 1.0,
            elevation=self._elevation if pulling else 0.0,
            lateral=self._lateral if pulling else 0.0,
            fps=self._fps,
            processing_ms=self._processing_ms,
        )

    # ----------------------------------------------------------- lab/debug views
    @property
    def anchor(self) -> tuple[float, float] | None:
        return self._anchor

    @property
    def center(self) -> tuple[float, float] | None:
        return self._center

    @property
    def profile(self) -> CalibrationProfile:
        return self._profile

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

    def _begin_pull(self, raw_scale: float, now: float) -> None:
        if not (
            self.config.min_baseline_span_px
            <= raw_scale
            <= self.config.max_baseline_span_px
        ):
            self._message = (
                "Palm scale out of range - move to a normal distance and close a fist"
            )
            return
        if self._center is None:
            return
        # Drop the stale open-palm EMA immediately; otherwise the first pull
        # frames report zero shrink while the smoothed scale catches up.
        self._span = raw_scale
        self._anchor = self._center
        self._baseline_scale = raw_scale
        self._power = 0.0
        self._peak_power = 0.0
        self._steering_x = 0.0
        self._steering_y = 0.0
        self._latest_steering = (0.0, 0.0)
        self._raw_dy = 0.0
        self._raw_dx = 0.0
        self._raw_depth_ratio = 1.0
        self._elevation = 0.0
        self._lateral = 0.0
        self._phase = PULLING
        if self._calibration_requested and self.config.calibration_enabled:
            self._calibration = CalibrationSession(step_started=now)
            self._message = self._calibration.prompt
        else:
            self._calibration = None
            self._message = (
                "Move the fist AWAY from the camera for power; open palm to launch"
            )

    def _update_pull(
        self,
        center_x: float,
        center_y: float,
        smooth_scale: float,
        frame_width: int,
        frame_height: int,
    ) -> None:
        if self._anchor is None or self._baseline_scale is None:
            return
        baseline = max(self._baseline_scale, 1e-3)
        ratio = smooth_scale / baseline
        self._raw_depth_ratio = ratio

        max_shrink = max(1.0 - self._profile.depth_min_ratio, 1e-3)
        range_shrink = max(max_shrink - self.config.power_deadzone, 1e-3)
        power_raw = clip(
            (1.0 - ratio - self.config.power_deadzone) / range_shrink, 0.0, 1.0
        )
        self._power = ema(self._power, power_raw, self.config.power_smoothing)
        # Peak power and latest aim are deliberately independent: opening the
        # hand to release collapses the scale, but the shot keeps the power
        # reached with the fist and the most recent 3D aim.
        self._peak_power = max(self._peak_power, self._power)

        # Normalise both steering axes by the scale measured when the fist
        # engaged, not the live scale. Otherwise moving the hand in depth
        # would silently change the pitch/yaw sensitivity (axis cross-talk).
        dx_anchor = (center_x - self._anchor[0]) * frame_width / baseline
        dy_anchor = (self._anchor[1] - center_y) * frame_height / baseline
        self._raw_dx = dx_anchor
        self._raw_dy = dy_anchor

        if self.config.enable_vertical_aim:
            dy = 0.0 if abs(dy_anchor) < self.config.pitch_deadzone else dy_anchor
            span = max(
                self._profile.vertical_high - self._profile.vertical_low, 1e-3
            )
            elevation = clip(
                (dy - self._profile.vertical_low) / span, 0.0, 1.0
            )
            steering_y_raw = elevation * 2.0 - 1.0
            self._elevation = elevation
        else:
            steering_y_raw = 0.0
            self._elevation = 0.0

        if abs(dx_anchor) < self.config.yaw_deadzone:
            steering_x_raw = 0.0
            self._lateral = 0.0
        elif dx_anchor < 0.0:
            magnitude = clip(
                -dx_anchor / max(-self._profile.lateral_left, 1e-3), 0.0, 1.0
            )
            steering_x_raw = magnitude  # hand left -> aim right (+Z)
            self._lateral = -magnitude
        else:
            magnitude = clip(
                dx_anchor / max(self._profile.lateral_right, 1e-3), 0.0, 1.0
            )
            steering_x_raw = -magnitude  # hand right -> aim left (-Z)
            self._lateral = magnitude

        self._steering_x = ema(
            self._steering_x, steering_x_raw, self.config.yaw_smoothing
        )
        self._steering_y = ema(
            self._steering_y, steering_y_raw, self.config.pitch_smoothing
        )
        self._latest_steering = (self._steering_x, self._steering_y)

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

    def _abort_calibration(
        self, reason: str, events: list[GestureEvent]
    ) -> None:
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
        self._calibration = None
        self._calibration_requested = False
        self._clear_pull()
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until = None
        self._open_streak = 0
        self._history.clear()
        self._message = f"Calibration cancelled - {reason}"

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
        self._calibration = None
        self._calibration_requested = False
        self._clear_pull()
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until = None
        self._open_streak = 0
        self._history.clear()
        self._message = f"Pull cancelled - {reason}"

    def _clear_pull(self, keep_message: bool = False) -> None:
        self._anchor = None
        self._baseline_scale = None
        self._power = 0.0
        self._peak_power = 0.0
        self._steering_x = 0.0
        self._steering_y = 0.0
        self._latest_steering = (0.0, 0.0)
        self._raw_dy = 0.0
        self._raw_dx = 0.0
        self._raw_depth_ratio = 1.0
        self._elevation = 0.0
        self._lateral = 0.0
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
