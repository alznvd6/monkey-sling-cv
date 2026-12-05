from __future__ import annotations

from types import SimpleNamespace

from config import CLOSED_FIST, OPEN_PALM, GestureConfig
from gesture_core import GestureProcessor, palm_scale_px

FRAME_W = 640
FRAME_H = 480

OPEN = "open"
FIST = "fist"
PARTIAL = "partial"

MODEL_LABEL = {OPEN: OPEN_PALM, FIST: CLOSED_FIST, PARTIAL: None}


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
    """Degenerate synthetic hand with a controllable palm span and centre.

    All non-palm landmarks sit on the palm line, so the landmark classifier
    cannot judge finger curl and must fall back to the model label. This keeps
    protocol/state tests independent of hand geometry.
    """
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


# Landmark layout in palm units, +x = image right, -y = up, origin at the wrist.
_PALM = {
    0: (0.0, 0.0),
    5: (-0.35, -1.00),
    9: (0.0, -1.05),
    13: (0.30, -1.00),
    17: (0.58, -0.90),
}

_OPEN = {
    **{1: (-0.25, -0.25), 2: (-0.45, -0.45)},
    3: (-0.85, -0.70), 4: (-1.15, -0.75),
    6: (-0.38, -1.35), 7: (-0.40, -1.60), 8: (-0.42, -1.85),
    10: (0.0, -1.45), 11: (0.0, -1.72), 12: (0.0, -2.00),
    14: (0.33, -1.36), 15: (0.35, -1.62), 16: (0.36, -1.87),
    18: (0.62, -1.18), 19: (0.64, -1.40), 20: (0.65, -1.60),
}

_FIST = {
    **{1: (-0.25, -0.25), 2: (-0.45, -0.45)},
    3: (-0.35, -0.70), 4: (-0.15, -0.95),
    6: (-0.38, -1.30), 7: (-0.40, -1.12), 8: (-0.25, -1.00),
    10: (0.0, -1.35), 11: (0.0, -1.17), 12: (0.08, -1.04),
    14: (0.33, -1.30), 15: (0.35, -1.10), 16: (0.48, -1.02),
    18: (0.62, -1.20), 19: (0.64, -1.05), 20: (0.75, -0.98),
}

# Index and middle extended, ring and pinky curled: a real PARTIAL hand.
_PARTIAL = {
    **_FIST,
    6: _OPEN[6], 7: _OPEN[7], 8: _OPEN[8],
    10: _OPEN[10], 11: _OPEN[11], 12: _OPEN[12],
}

_POSES = {OPEN: _OPEN, FIST: _FIST, PARTIAL: _PARTIAL}


def real_hand(
    pose: str = FIST,
    cx: float = 0.5,
    cy: float = 0.5,
    palm_px: float = 200.0,
    frame_w: int = FRAME_W,
    frame_h: int = FRAME_H,
):
    """Anatomically plausible 21-point hand with a controllable pose/scale.

    `palm_px` scales the whole hand, so it is also the depth control: moving
    the hand away shrinks it. The palm landmark centroid is exactly (cx, cy).
    """
    layout = dict(_PALM)
    layout.update(_POSES[pose])
    mean_x = sum(layout[i][0] for i in (0, 5, 9, 13, 17)) / 5.0
    mean_y = sum(layout[i][1] for i in (0, 5, 9, 13, 17)) / 5.0
    points = []
    for index in range(21):
        x, y = layout[index]
        points.append(
            SimpleNamespace(
                x=cx + (x - mean_x) * palm_px / frame_w,
                y=cy + (y - mean_y) * palm_px / frame_h,
            )
        )
    return points


class Driver:
    """Feeds frames and advances a monotonic clock at 30 fps."""

    def __init__(
        self,
        config: GestureConfig | None = None,
        profile=None,
        frame_w: int = FRAME_W,
        frame_h: int = FRAME_H,
    ) -> None:
        self.processor = GestureProcessor(config, profile)
        self.frame_w = frame_w
        self.frame_h = frame_h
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
            gesture, score, landmarks, self.frame_w, self.frame_h, self.now
        )

    def repeat(self, gesture: str | None, landmarks, count: int, score: float = 0.9):
        events = []
        for _ in range(count):
            events.extend(self.frame(gesture, landmarks, score))
        return events

    def pose(
        self,
        pose: str = FIST,
        cx: float = 0.5,
        cy: float = 0.5,
        palm_px: float = 200.0,
        count: int = 1,
        label: str | None = "__auto__",
        score: float = 0.9,
    ):
        """Feed `count` frames of a realistic pose (label defaults to the pose)."""
        if label == "__auto__":
            label = MODEL_LABEL[pose]
        points = real_hand(
            pose, cx, cy, palm_px, frame_w=self.frame_w, frame_h=self.frame_h
        )
        return self.repeat(label, points, count, score)

    def grab(self, cx: float = 0.5, cy: float = 0.5, palm_px: float = 200.0):
        """A closed fist anywhere engages the ball after 5 stable frames."""
        return self.pose(FIST, cx, cy, palm_px, count=7)

    def push(
        self,
        palm_px: float,
        cx: float = 0.5,
        cy: float = 0.5,
        count: int = 14,
    ):
        return self.pose(FIST, cx, cy, palm_px, count=count)

    def open_hand(
        self, palm_px: float = 210.0, cx: float = 0.5, cy: float = 0.5, count: int = 3
    ):
        return self.pose(OPEN, cx, cy, palm_px, count=count)

    def arm(self, cx: float = 0.5, cy: float = 0.5, palm_px: float = 200.0):
        return self.pose(OPEN, cx, cy, palm_px, count=5)

    def begin_pull(self, cx: float = 0.5, cy: float = 0.5, palm_px: float = 200.0):
        return self.grab(cx, cy, palm_px)


def expected_scale(landmarks) -> float:
    return palm_scale_px(landmarks, FRAME_W, FRAME_H)
