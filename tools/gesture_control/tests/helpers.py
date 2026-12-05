from __future__ import annotations

from types import SimpleNamespace

from config import CLOSED_FIST, OPEN_PALM, GestureConfig
from gesture_core import GestureProcessor, palm_scale_px

FRAME_W = 640
FRAME_H = 480


def palm_scale(span_px: float) -> float:
    """Expected median palm scale for a synthetic hand of `span_px`."""
    # The synthetic palm puts landmarks 0, 5, 9, 13, 17 on one horizontal
    # line, so the upper median chord is exactly half of the 5-17 span.
    return span_px / 2.0


def hand(
    cx: float = 0.5,
    cy: float = 0.5,
    span_px: float = 160.0,
    frame_w: int = FRAME_W,
    frame_h: int = FRAME_H,
    finger_spread: float = 0.0,
):
    """Synthetic 21-point hand with a controllable palm span and centre.

    Palm landmarks sit on a horizontal line around the centre so the median
    palm chord is `span_px / 2` (see `palm_scale`). `finger_spread` shifts the
    non-palm landmarks sideways, emulating extending fingers while the palm
    stays put.
    """
    # Mean of the five palm x positions is zero, so the palm centre is exactly
    # (cx, cy) even though the wrist is offset from the MCP row.
    offsets_px = {0: -0.4, 5: -0.5, 9: 0.1, 13: 0.3, 17: 0.5}
    points = [SimpleNamespace(x=cx, y=cy) for _ in range(21)]
    for index, offset in offsets_px.items():
        points[index] = SimpleNamespace(x=cx + offset * span_px / frame_w, y=cy)
    if finger_spread:
        for index in (1, 2, 3, 4, 6, 7, 8, 10, 11, 12, 14, 15, 16, 18, 19, 20):
            points[index] = SimpleNamespace(x=cx + finger_spread, y=cy)
    return points


def shift(span_px: float = 160.0, dx_px: float = 0.0, dy_px: float = 0.0):
    """Hand offset by image pixels (down-positive) from a centred neutral."""
    return hand(0.5 + dx_px / FRAME_W, 0.5 + dy_px / FRAME_H, span_px)


class Driver:
    """Feeds frames and advances a monotonic clock at 30 fps."""

    def __init__(
        self,
        config: GestureConfig | None = None,
        profile=None,
    ) -> None:
        self.processor = GestureProcessor(config, profile)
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


def expected_scale(landmarks) -> float:
    return palm_scale_px(landmarks, FRAME_W, FRAME_H)
