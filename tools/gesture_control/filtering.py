"""Small, dependency-free filters for landmark stabilisation.

The One Euro filter (Casiez, Roussel & Vogel, CHI 2012) is used instead of a
fixed-weight EMA because a single alpha cannot be both smooth when the hand is
still and responsive when it moves: a low alpha adds ~150 ms of lag at 30 fps,
a high alpha lets landmark jitter reach the aim. One Euro adapts its cutoff to
the observed speed, so both are possible at once.

Everything here is pure maths over floats and can be tested without OpenCV.
"""

from __future__ import annotations

import math


def _alpha(dt: float, cutoff: float) -> float:
    """Discrete exponential smoothing weight for a cutoff frequency in Hz."""
    if cutoff <= 0.0 or dt <= 0.0:
        return 1.0
    tau = 1.0 / (2.0 * math.pi * cutoff)
    return 1.0 / (1.0 + tau / dt)


class OneEuroFilter:
    """Adaptive low-pass filter for one scalar signal."""

    __slots__ = (
        "min_cutoff",
        "beta",
        "derivative_cutoff",
        "_value",
        "_derivative",
        "_initialised",
        "_last_time",
    )

    def __init__(
        self,
        min_cutoff: float = 1.0,
        beta: float = 0.0,
        derivative_cutoff: float = 1.0,
    ) -> None:
        self.min_cutoff = max(0.0, float(min_cutoff))
        self.beta = max(0.0, float(beta))
        self.derivative_cutoff = max(0.0, float(derivative_cutoff))
        self._value: float | None = None
        self._derivative = 0.0
        self._initialised = False
        self._last_time = 0.0

    def reset(self) -> None:
        self._value = None
        self._derivative = 0.0
        self._initialised = False
        self._last_time = 0.0

    @property
    def value(self) -> float | None:
        return self._value

    @property
    def initialised(self) -> bool:
        return self._initialised

    def __call__(self, value: float, timestamp: float) -> float:
        if not math.isfinite(value):
            return self._value if self._value is not None else 0.0
        if self._value is None or not self._initialised:
            self._value = value
            self._derivative = 0.0
            self._initialised = True
            # Start the frame clock here. Leaving it at 0 would give the next
            # sample a huge dt, which makes the cutoff useless and passes the
            # second frame through unfiltered right after every re-acquisition.
            self._last_time = timestamp
            return value

        dt = max(timestamp - self._last_time, 0.0)
        # The first update after construction has no usable dt; treat it as a
        # single nominal 30 fps frame rather than snapping.
        if dt <= 0.0:
            dt = 1.0 / 30.0

        raw_derivative = (value - self._value) / dt
        derivative_alpha = _alpha(dt, self.derivative_cutoff)
        self._derivative += derivative_alpha * (raw_derivative - self._derivative)

        cutoff = self.min_cutoff + self.beta * abs(self._derivative)
        self._value += _alpha(dt, cutoff) * (value - self._value)
        self._last_time = timestamp
        return self._value


def ema(current: float, target: float, alpha: float) -> float:
    """Exponential moving average with a clamped, finite weight."""
    weight = 0.0 if not math.isfinite(alpha) else min(1.0, max(0.0, alpha))
    return current + weight * (target - current)
