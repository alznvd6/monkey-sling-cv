"""Pure three-axis gesture state machine shared by the lab, service, and tests.

No OpenCV or MediaPipe import is required here: callers pass one MediaPipe
observation per frame (already mirrored) plus a monotonic timestamp.

Control semantics
-----------------
power      [0, 1]  palm-scale shrink -> draw strength. A fist pushed AWAY from
                   the camera appears smaller, so distance maps monotonically
                   to power. This is a relative, calibrated proxy: a single
                   webcam cannot measure metres.
steeringY  [-1, 1] aim elevation; -1 = calibrated lowest pitch, +1 = highest.
                   Inverse slingshot mapping: pulling the fist DOWN raises the
                   arc, pulling it UP flattens it. Neutral (the engage point)
                   is the middle of the configured launch arc.
steeringX  [-1, 1] aim yaw; +1 = the player's right (world +Z), -1 = the
                   player's left. Inverse slingshot mapping: the image is
                   mirrored, so pulling the fist LEFT aims right and pulling
                   it RIGHT aims left, exactly like pulling a real pouch.

Every axis is measured in normalised frame fractions from the fist-engage
anchor, not in pixels and not in hand widths. Hand-width units made full yaw
reachable after ~50 px (~8% of a 640 px frame), which is why the original
controls felt like they had almost no travel.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import asdict, dataclass
from typing import Deque, Iterable, Protocol, Sequence

from calibration import CalibrationProfile, CalibrationSession
from config import (
    CLOSED_FIST,
    IDLE,
    INTERACTION_GRABBED,
    INTERACTION_IDLE,
    INTERACTION_RELEASE,
    OPEN_PALM,
    PALM_LANDMARKS,
    PALM_SCALE_PAIRS,
    PARTIAL_HAND,
    PULLING,
    RELEASE,
    WAIT_FOR_OPEN_PALM,
    GestureConfig,
)
from filtering import OneEuroFilter, ema
from hand_shape import ShapeObservation, classify_shape, fuse_with_model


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
    # Diagnostics for the panel, the preview overlay, and the debug view.
    # Defaults keep older constructors (tests, tools) source-compatible.
    calibrating: bool = False
    calibration_step: str = ""
    depth_ratio: float = 1.0
    elevation: float = 0.0
    lateral: float = 0.0
    fps: float = 0.0
    processing_ms: float = 0.0
    hand_x: float = 0.5
    hand_y: float = 0.5
    finger_extended: int = 0
    shape_confidence: float = 0.0
    interaction: str = INTERACTION_IDLE

    def to_dict(self) -> dict:
        return asdict(self)


def clip(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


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


def _axis_magnitude(
    delta: float, positive_range: float, negative_range: float, deadzone: float
) -> float:
    """Signed 0..1 axis value over asymmetric calibrated half-ranges."""
    if not math.isfinite(delta):
        return 0.0
    dz = max(0.0, deadzone)
    if delta > dz:
        span = max(positive_range - dz, 1e-3)
        return min(1.0, (delta - dz) / span)
    if delta < -dz:
        span = max(negative_range - dz, 1e-3)
        return -min(1.0, (-delta - dz) / span)
    return 0.0


class GestureProcessor:
    """One hand, one grab at a time, with explicit release/cancel events."""

    def __init__(
        self,
        config: GestureConfig | None = None,
        profile: CalibrationProfile | None = None,
    ) -> None:
        self.config = config or GestureConfig()
        self._profile = profile or CalibrationProfile.defaults()
        cfg = self.config
        self._history: Deque[str | None] = deque(maxlen=cfg.gesture_history_size)
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until: float | None = None
        self._hand_present = False
        self._gesture: str | None = None
        self._confidence = 0.0
        self._landmarks: Sequence[LandmarkLike] | None = None
        self._shape = ShapeObservation(None, 0.0, 0)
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
        self._last_release_at = float("-inf")
        self._release_count = 0
        self._cancel_count = 0
        self._message = "Close a fist to grab the coconut"

        self._center_filters = (
            OneEuroFilter(
                cfg.center_min_cutoff, cfg.center_beta, cfg.center_derivative_cutoff
            ),
            OneEuroFilter(
                cfg.center_min_cutoff, cfg.center_beta, cfg.center_derivative_cutoff
            ),
        )
        self._scale_filter = OneEuroFilter(
            cfg.scale_min_cutoff, cfg.scale_beta, cfg.scale_derivative_cutoff
        )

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
        """Recalibrate: cancel an active pull. A fist can grab again at once."""
        del now  # Kept for API symmetry; timestamps are not stored here.
        events: list[GestureEvent] = []
        was_calibrating = (
            self._calibration is not None or self._calibration_requested
        )
        events.extend(self._cancel_if_pulling("reset"))
        self._clear_pull()
        self._calibration = None
        self._calibration_requested = False
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until = None
        self._history.clear()
        self._open_streak = 0
        self._last_seen = None
        self._last_release_at = float("-inf")
        self._message = (
            "Calibration cancelled - close a fist to grab"
            if was_calibrating
            else "Recalibrated - close a fist to grab"
        )
        return events

    def start_calibration(self, now: float) -> list[GestureEvent]:
        """Enter guided calibration; the next fist pull captures the ranges."""
        del now
        events: list[GestureEvent] = []
        if not self.config.calibration_enabled:
            self._message = "Guided calibration is disabled"
            return events
        events.extend(self._cancel_if_pulling("calibration started"))
        self._clear_pull()
        self._calibration = None
        self._calibration_requested = True
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until = None
        self._history.clear()
        self._open_streak = 0
        self._last_seen = None
        self._message = "Calibration: close a fist, then follow the prompts"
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
        """Advance one frame. `gesture` is the thresholded MediaPipe label."""
        events: list[GestureEvent] = []
        self._landmarks = landmarks

        if self._phase == RELEASE:
            if self._phase_until is not None and now >= self._phase_until:
                self._phase = IDLE
                self._phase_until = None
                self._open_streak = 0
                self._message = "Close a fist to grab the coconut"
            return events

        if landmarks is None:
            self._hand_present = False
            self._gesture = None
            self._centered = False
            self._open_streak = 0
            self._history.append(None)
            self._reset_filters()
            if (
                self._phase == PULLING
                and self._last_seen is not None
                and now - self._last_seen > self.config.tracking_loss_seconds
            ):
                self._cancel("tracking lost", events)
            return events

        self._hand_present = True
        self._last_seen = now

        # Fusion of landmark geometry with the model label. Geometry never
        # treats a partial hand as open, so a half-open hand cannot throw.
        self._shape = classify_shape(
            landmarks, frame_width, frame_height, self.config
        )
        gesture, confidence = fuse_with_model(
            gesture, confidence, self._shape, self.config
        )
        valid_gesture = gesture if gesture in (OPEN_PALM, CLOSED_FIST) else None
        self._gesture = gesture
        score = confidence if confidence is not None else 0.0
        self._confidence = max(0.0, min(1.0, score))

        raw_cx, raw_cy = palm_center(landmarks)
        raw_scale = palm_scale_px(landmarks, frame_width, frame_height)
        smooth_x, smooth_y, smooth_scale = self._smooth(
            raw_cx, raw_cy, raw_scale, now
        )

        margin = self.config.centered_margin_ratio
        self._centered = (
            margin <= smooth_x <= 1.0 - margin
            and margin <= smooth_y <= 1.0 - margin
        )

        if self._phase == PULLING:
            if self._calibration is not None:
                self._advance_calibration(valid_gesture, now, events)
                if self._phase != PULLING:
                    return events
            elif valid_gesture == CLOSED_FIST:
                # Only a closed fist keeps updating the aim: opening the hand
                # collapses the palm scale and must not move the shot.
                self._update_pull(smooth_x, smooth_y, smooth_scale)
            if self._phase == PULLING:
                self._message = self._pull_message(gesture)

        self._history.append(valid_gesture)
        if valid_gesture == OPEN_PALM:
            self._open_streak += 1
        else:
            self._open_streak = 0

        if self._phase == PULLING and self._calibration is None:
            if self._open_streak >= self.config.release_confirm_frames:
                self._release(now, events)
        elif self._phase in (WAIT_FOR_OPEN_PALM, IDLE):
            if self._stable(CLOSED_FIST):
                self._begin_pull(
                    smooth_scale,
                    now,
                    min(frame_width, frame_height),
                )
            elif self._phase == WAIT_FOR_OPEN_PALM and self._stable(OPEN_PALM):
                self._phase = IDLE
                self._message = (
                    "Calibration ready - close a fist to begin"
                    if self._calibration_requested
                    else "Ready - close a fist to grab"
                )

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
        hand_x, hand_y = self._center if self._center is not None else (0.5, 0.5)
        if pulling:
            if self._power >= self.config.min_release_power:
                interaction = INTERACTION_RELEASE
            else:
                interaction = INTERACTION_GRABBED
        else:
            interaction = INTERACTION_IDLE
        return GestureSnapshot(
            phase=self._phase,
            hand_present=self._hand_present,
            gesture=self._gesture,
            confidence=self._confidence,
            power=self._power if pulling else 0.0,
            steering_x=self._latest_steering[0] if pulling else 0.0,
            steering_y=self._latest_steering[1] if pulling else 0.0,
            calibrated=self._baseline_scale is not None and pulling,
            baseline_span=self._baseline_scale if pulling else None,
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
            hand_x=hand_x if self._hand_present else 0.5,
            hand_y=hand_y if self._hand_present else 0.5,
            finger_extended=self._shape.extended,
            shape_confidence=self._shape.confidence,
            interaction=interaction,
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
    def landmarks(self) -> Sequence[LandmarkLike] | None:
        return self._landmarks

    @property
    def shape(self) -> ShapeObservation:
        return self._shape

    @property
    def history_text(self) -> str:
        return "".join(
            "O" if item == OPEN_PALM else "C" if item == CLOSED_FIST else "?"
            for item in self._history
        )

    # ---------------------------------------------------------------- internals
    def _smooth(
        self, cx: float, cy: float, scale: float, now: float
    ) -> tuple[float, float, float]:
        """One Euro smoothing; filters reset across a tracking gap."""
        if self._center is None or not self._center_filters[0].initialised:
            self._center_filters[0].reset()
            self._center_filters[1].reset()
            self._scale_filter.reset()
            first_x = self._center_filters[0](cx, now)
            first_y = self._center_filters[1](cy, now)
            first_scale = self._scale_filter(scale, now)
            self._center = (first_x, first_y)
            self._span = max(first_scale, 1e-3)
            return self._center[0], self._center[1], self._span

        smooth_x = self._center_filters[0](cx, now)
        smooth_y = self._center_filters[1](cy, now)
        smooth_scale = self._scale_filter(scale, now)
        self._center = (smooth_x, smooth_y)
        self._span = max(smooth_scale, 1e-3)
        return smooth_x, smooth_y, self._span

    def _reset_filters(self) -> None:
        for item in self._center_filters:
            item.reset()
        self._scale_filter.reset()

    def _pull_message(self, gesture: str | None) -> str:
        if gesture == PARTIAL_HAND:
            return "Fingers partly open - close the fist fully to keep aiming"
        if self._power >= self.config.min_release_power:
            return "Move away for power, pull down/left to aim - open hand to THROW"
        return "Fist grabbed - push AWAY from the camera to build power"

    def _stable(self, name: str) -> bool:
        if len(self._history) < self.config.gesture_stable_count:
            return False
        recent = self._history
        needed = self.config.gesture_stable_count
        return sum(1 for item in recent if item == name) >= needed

    def _cancel_if_pulling(self, reason: str) -> list[GestureEvent]:
        if self._phase != PULLING:
            return []
        return [self._event("CANCEL", reason)]

    def _begin_pull(self, raw_scale: float, now: float, frame_min: int) -> None:
        if now - self._last_release_at < self.config.release_cooldown_seconds:
            return
        low = self.config.min_baseline_ratio * frame_min
        high = self.config.max_baseline_ratio * frame_min
        if not (low <= raw_scale <= high) or self._center is None:
            self._message = (
                "Hand scale out of range - use a normal working distance"
            )
            return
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
        self._elevation = 0.5
        self._lateral = 0.0
        self._phase = PULLING
        if self._calibration_requested and self.config.calibration_enabled:
            self._calibration = CalibrationSession(step_started=now)
            self._message = self._calibration.prompt
        else:
            self._calibration = None
            self._message = "Fist grabbed - push AWAY from the camera to build power"

    def _update_pull(
        self,
        center_x: float,
        center_y: float,
        smooth_scale: float,
    ) -> None:
        if self._anchor is None or self._baseline_scale is None:
            return
        baseline = max(self._baseline_scale, 1e-3)
        ratio = smooth_scale / baseline
        self._raw_depth_ratio = ratio

        # Depth -> power. Farther hand => smaller apparent palm => more shrink
        # => more power. Calibrated so the full range is reachable by pushing
        # the hand away, without saturating after a few centimetres.
        max_shrink = max(1.0 - self._profile.depth_min_ratio, 1e-3)
        deadzone = self.config.power_deadzone
        shrink = 1.0 - ratio
        if shrink <= deadzone:
            power_raw = 0.0
        else:
            power_raw = clip(
                (shrink - deadzone) / max(max_shrink - deadzone, 1e-3), 0.0, 1.0
            )
        self._power = ema(self._power, power_raw, self.config.power_smoothing)
        # Peak power and latest aim are deliberately independent: opening the
        # hand to release collapses the scale, but the shot keeps the power
        # reached with the fist and the most recent aim.
        self._peak_power = max(self._peak_power, self._power)

        # Normalised frame-fraction displacement from the engage anchor.
        # `dx` is pull-right positive and `dy_up` is pull-up positive in the
        # mirrored image; the aim below is the inverse of both, so the pouch
        # moves with the hand while the projectile leaves the opposite way.
        dx = center_x - self._anchor[0]
        dy_up = self._anchor[1] - center_y
        self._raw_dx = dx
        self._raw_dy = dy_up

        if self.config.enable_vertical_aim:
            # Pull DOWN => higher elevation; pull UP => flatter shot. The
            # calibrated spans are swapped accordingly: the down span (a
            # negative vertical_low) drives the up-aim side of the arc.
            pull_down_span = max(-self._profile.vertical_low, 1e-3)
            pull_up_span = max(self._profile.vertical_high, 1e-3)
            steering_y_raw = _axis_magnitude(
                -dy_up,
                pull_down_span,
                pull_up_span,
                self.config.pitch_deadzone,
            )
            self._elevation = 0.5 + 0.5 * steering_y_raw
        else:
            steering_y_raw = 0.0
            self._elevation = 0.5

        # Pull LEFT => +yaw (world +Z, the player's right). The mirrored image
        # already reconciles the camera, so inverting here is the only mirror:
        # inverting again in the browser or the preview double-flips the aim.
        steering_x_raw = _axis_magnitude(
            -dx,
            max(-self._profile.lateral_left, 1e-3),  # reach when pulling left
            max(self._profile.lateral_right, 1e-3),  # reach when pulling right
            self.config.yaw_deadzone,
        )
        self._lateral = steering_x_raw

        self._steering_x = ema(
            self._steering_x, steering_x_raw, self.config.yaw_smoothing
        )
        self._steering_y = ema(
            self._steering_y, steering_y_raw, self.config.pitch_smoothing
        )
        self._latest_steering = (self._steering_x, self._steering_y)

    def _advance_calibration(
        self, valid_gesture: str | None, now: float, events: list[GestureEvent]
    ) -> None:
        session = self._calibration
        if session is None:
            return
        if valid_gesture == CLOSED_FIST:
            self._update_pull(*self._center_snapshot(), self._span or 1.0)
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
            events.append(self._event("CANCEL", "calibration complete"))
            self._clear_pull()
            self._calibration = None
            self._calibration_requested = False
            self._phase = WAIT_FOR_OPEN_PALM
            self._phase_until = None
            self._open_streak = 0
            self._history.clear()
            self._message = "Calibration saved - close a fist to grab"
            return
        self._message = session.prompt
        if self._open_streak >= self.config.release_confirm_frames:
            self._abort_calibration("calibration interrupted", events)
        return

    def _center_snapshot(self) -> tuple[float, float]:
        return self._center if self._center is not None else (0.5, 0.5)

    def _release(self, now: float, events: list[GestureEvent]) -> None:
        if self._peak_power >= self.config.min_release_power:
            events.append(
                GestureEvent(
                    "RELEASE",
                    power=self._peak_power,
                    steering_x=self._latest_steering[0],
                    steering_y=self._latest_steering[1],
                    reason="open hand",
                )
            )
            self._release_count += 1
            self._last_release_at = now
            self._phase = RELEASE
            self._phase_until = now + self.config.release_display_seconds
            self._message = f"Released at power {self._peak_power:.2f}"
            self._clear_pull(keep_message=True)
            return
        # A grab with little or no push is not a throw: return to ready without
        # spending ammo and without a release event.
        self._message = "Push the fist AWAY before opening your hand"
        self._phase = IDLE
        self._clear_pull(keep_message=True)
        self._history.clear()
        self._open_streak = 0

    def _abort_calibration(
        self, reason: str, events: list[GestureEvent]
    ) -> None:
        events.append(self._event("CANCEL", reason))
        self._calibration = None
        self._calibration_requested = False
        self._clear_pull()
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until = None
        self._open_streak = 0
        self._history.clear()
        self._message = f"Calibration cancelled - {reason}"

    def _cancel(self, reason: str, events: list[GestureEvent]) -> None:
        events.append(self._event("CANCEL", reason))
        self._calibration = None
        self._calibration_requested = False
        self._clear_pull()
        self._phase = WAIT_FOR_OPEN_PALM
        self._phase_until = None
        self._open_streak = 0
        self._history.clear()
        self._message = f"Pull cancelled - {reason}"

    def _event(self, kind: str, reason: str) -> GestureEvent:
        if kind == "CANCEL":
            self._cancel_count += 1
        return GestureEvent(
            kind,
            power=self._power,
            steering_x=self._steering_x,
            steering_y=self._steering_y,
            reason=reason,
        )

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
            self._message = "Close a fist to grab the coconut"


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
