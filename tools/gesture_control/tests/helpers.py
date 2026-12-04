from __future__ import annotations

from types import SimpleNamespace

from config import CLOSED_FIST, OPEN_PALM, GestureConfig
from gesture_core import GestureProcessor

FRAME_W = 640
FRAME_H = 480


def hand(
    cx: float = 0.5,
    cy: float = 0.5,
    span_px: float = 160.0,
    frame_w: int = FRAME_W,
    frame_h: int = FRAME_H,
    finger_spread: float = 0.0,
):
    """Synthetic 21-point hand with controllable palm span and centre.

    `finger_spread` shifts every non-palm landmark sideways, emulating fingers
    extending while the palm stays put.
    """
    points = [SimpleNamespace(x=cx, y=cy) for _ in range(21)]
    half = span_px / 2.0 / frame_w
    points[5] = SimpleNamespace(x=cx - half, y=cy)
    points[17] = SimpleNamespace(x=cx + half, y=cy)
    if finger_spread:
        for index in (1, 2, 3, 4, 6, 7, 8, 10, 11, 12, 14, 15, 16, 18, 19, 20):
            points[index] = SimpleNamespace(x=cx + finger_spread, y=cy)
    return points


class Driver:
    """Feeds frames and advances a monotonic clock at 30 fps."""

    def __init__(self, config: GestureConfig | None = None) -> None:
        self.processor = GestureProcessor(config)
        self.now = 100.0

    def frame(
        self,
        gesture: str | None,
        landmarks,
        score: float = 0.9,
        advance: float = 1 / 30,
    ):
        self.now += advance
        return self.processor.update(
            gesture, score, landmarks, FRAME_W, FRAME_H, self.now
        )

    def repeat(self, gesture: str | None, landmarks, count: int, score: float = 0.9):
        events = []
        for _ in range(count):
            events.extend(self.frame(gesture, landmarks, score))
        return events

    def arm(self, cx: float = 0.5, cy: float = 0.5, span_px: float = 200.0):
        return self.repeat(OPEN_PALM, hand(cx, cy, span_px), 4)

    def begin_pull(
        self, cx: float = 0.5, cy: float = 0.5, span_px: float = 160.0
    ):
        self.arm(cx, cy, span_px * 1.25)
        return self.repeat(CLOSED_FIST, hand(cx, cy, span_px), 4)
