"""Landmark-based hand-shape classification.

MediaPipe's canned gesture label is a useful prior but a single classifier
output is not enough to drive a release: it can report "Open_Palm" for a
half-open hand and it drops out entirely below the score threshold. This module
classifies the same landmarks geometrically:

- each finger's *straightness* = |tip - mcp| / (|mcp-pip| + |pip-dip| + |dip-tip|)
  which is scale-free, orientation-tolerant and close to 1.0 for an extended
  finger and 0.3-0.6 for a curled one;
- the joint angle at the PIP for a second, independent signal;
- thumb straightness plus thumb-tip separation from the index base, because a
  thumb folded across a fist reads very differently from a spread thumb.

The result is OPEN / CLOSED / PARTIAL / UNKNOWN with a confidence. The processor
fuses it with the MediaPipe label: geometry wins when it is confident, the model
label is used when the geometry is ambiguous (e.g. a hand pointing at the
camera, where 2D foreshortening hides the finger joints).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from config import (
    CLOSED_FIST,
    FINGER_CHAINS,
    OPEN_PALM,
    PALM_LANDMARKS,
    PARTIAL_HAND,
    THUMB_CHAIN,
    GestureConfig,
)


@dataclass(frozen=True)
class ShapeObservation:
    """One frame of landmark geometry. `shape` is None when ambiguous."""

    shape: str | None
    confidence: float
    extended: int
    scores: tuple[float, ...] = ()
    reason: str = ""

    @property
    def is_confident(self) -> bool:
        return self.shape is not None and self.confidence > 0.0


def _point(landmark, width: float, height: float) -> tuple[float, float]:
    return float(landmark.x) * width, float(landmark.y) * height


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _angle_deg(
    a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]
) -> float:
    """Angle at b between ba and bc, in degrees (180 = straight)."""
    ba = (a[0] - b[0], a[1] - b[1])
    bc = (c[0] - b[0], c[1] - b[1])
    na = math.hypot(*ba)
    nc = math.hypot(*bc)
    if na < 1e-6 or nc < 1e-6:
        return 180.0
    cosine = (ba[0] * bc[0] + ba[1] * bc[1]) / (na * nc)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def _finger_score(
    points: Sequence[tuple[float, float]],
    chain: tuple[int, int, int, int],
) -> float:
    """0 = fully curled, 1 = fully extended, from straightness and PIP angle."""
    mcp, pip, dip, tip = chain
    chain_length = (
        _distance(points[mcp], points[pip])
        + _distance(points[pip], points[dip])
        + _distance(points[dip], points[tip])
    )
    if chain_length < 1e-6:
        return 0.0
    straightness = min(1.0, _distance(points[mcp], points[tip]) / chain_length)
    # Straightness alone is bimodal but a fully straight finger can still be
    # reported as 1.0 while pointing at the camera; the PIP angle corroborates.
    angle = _angle_deg(points[mcp], points[pip], points[tip])
    angle_score = min(1.0, max(0.0, (angle - 60.0) / 110.0))
    return 0.7 * straightness + 0.3 * angle_score


def _thumb_score(
    points: Sequence[tuple[float, float]], palm_size: float
) -> float:
    """0 = tucked across the palm, 1 = extended away from the fingers."""
    base, joint, tip = THUMB_CHAIN
    chain_length = _distance(points[base], points[joint]) + _distance(
        points[joint], points[tip]
    )
    if chain_length < 1e-6:
        return 0.0
    straightness = min(1.0, _distance(points[base], points[tip]) / chain_length)
    # Distance from the thumb tip to the *index* base: a spread thumb points
    # away from it, a folded thumb lies across the palm beside it.
    separation = _distance(points[tip], points[5]) / max(palm_size, 1e-6)
    return 0.4 * straightness + 0.6 * min(1.0, separation)


def palm_size_px(landmarks, width: float, height: float) -> float:
    """Wrist to middle-finger base: the natural scale of a hand."""
    points = [_point(landmarks[index], width, height) for index in PALM_LANDMARKS]
    return max(_distance(points[0], points[2]), 1.0)


def classify_shape(
    landmarks,
    frame_width: int,
    frame_height: int,
    config: GestureConfig | None = None,
) -> ShapeObservation:
    """Classify one MediaPipe hand into OPEN / CLOSED / PARTIAL / UNKNOWN."""
    cfg = config or GestureConfig()
    if landmarks is None or len(landmarks) < 21:
        return ShapeObservation(None, 0.0, 0, reason="no landmarks")

    width = max(float(frame_width), 1.0)
    height = max(float(frame_height), 1.0)
    points = [_point(landmark, width, height) for landmark in landmarks]
    palm_size = palm_size_px(landmarks, width, height)
    if palm_size < 8.0:
        # No usable scale: fall back to the model label rather than declaring
        # a fist from collapsed geometry.
        return ShapeObservation(None, 0.0, 0, reason="palm too small")

    # A finger is only informative when its joints are actually distinct.
    # MediaPipe occasionally collapses two joints onto one point; treating the
    # resulting zero-length segment as a straight finger would read an open
    # palm from no data at all.
    min_segment = max(0.04 * palm_size, 2.0)
    usable = 0
    chain_lengths = []
    for mcp, pip, dip, tip in FINGER_CHAINS:
        segments = (
            _distance(points[mcp], points[pip]),
            _distance(points[pip], points[dip]),
            _distance(points[dip], points[tip]),
        )
        chain_lengths.append(sum(segments))
        if sum(1 for segment in segments if segment >= min_segment) >= 2:
            usable += 1
    if usable < 2:
        # No finger information: fall back to the model label instead of
        # inventing a gesture (and especially instead of an open palm).
        return ShapeObservation(None, 0.0, 0, reason="no finger geometry")

    finger_scores = tuple(_finger_score(points, chain) for chain in FINGER_CHAINS)
    thumb = _thumb_score(points, palm_size)

    extended = sum(
        1 for score in finger_scores if score >= cfg.finger_extended_score
    )
    curled = sum(1 for score in finger_scores if score <= cfg.finger_curled_score)
    thumb_open = thumb >= cfg.thumb_open_score

    # A fist is defined by the four fingers; the thumb only adds certainty
    # (plenty of people rest it beside an otherwise closed hand).
    if curled >= 4:
        certainty = min(finger_scores) if finger_scores else 0.0
        confidence = min(1.0, 0.72 + 0.28 * (1.0 - max(certainty, 0.0)))
        if not thumb_open:
            confidence = min(1.0, confidence + 0.08)
        return ShapeObservation(
            CLOSED_FIST,
            confidence,
            extended=0,
            scores=finger_scores + (thumb,),
            reason="all fingers curled",
        )

    # An open palm needs the four fingers extended; the thumb adds confidence
    # because many players do not fully abduct it.
    if extended >= 4:
        certainty = sum(finger_scores) / len(finger_scores)
        confidence = 0.62 + 0.25 * max(0.0, certainty - 0.6) + (
            0.13 if thumb_open else 0.0
        )
        return ShapeObservation(
            OPEN_PALM,
            min(1.0, confidence),
            extended=extended,
            scores=finger_scores + (thumb,),
            reason="four fingers extended",
        )

    # Anything in between is deliberately PARTIAL: it can never release a shot.
    if extended >= 2 or (extended >= 1 and curled <= 2):
        spread = (extended + (1 if thumb_open else 0)) / 5.0
        return ShapeObservation(
            PARTIAL_HAND,
            0.55 + 0.3 * spread,
            extended=extended,
            scores=finger_scores + (thumb,),
            reason="fingers partly extended",
        )

    return ShapeObservation(
        None,
        0.0,
        extended=extended,
        scores=finger_scores + (thumb,),
        reason="ambiguous",
    )


def _curve(value: float) -> float:
    return max(0.0, min(1.0, value))


def fuse_with_model(
    model_gesture: str | None,
    model_score: float | None,
    shape: ShapeObservation,
    config: GestureConfig | None = None,
) -> tuple[str | None, float]:
    """Combine landmark geometry with the MediaPipe label.

    Geometry is primary when confident. The model label is kept when the
    geometry is ambiguous, and a very confident model label can veto an
    only-moderately-confident geometric reading (e.g. a hand aimed at the lens).
    """
    cfg = config or GestureConfig()
    score = 0.0 if model_score is None else max(0.0, min(1.0, float(model_score)))
    model = model_gesture if model_gesture in (OPEN_PALM, CLOSED_FIST) else None

    if shape.shape is None or shape.confidence < cfg.geometry_min_confidence:
        return model, score

    # A PARTIAL hand must never become OPEN just because the model label is
    # confident: that is precisely the accidental-release case this classifier
    # exists to prevent.
    if shape.shape == PARTIAL_HAND and shape.confidence >= cfg.geometry_min_confidence:
        return PARTIAL_HAND, shape.confidence

    if model is None:
        return shape.shape, shape.confidence

    if model == shape.shape:
        return shape.shape, max(score, shape.confidence)

    if (
        score >= cfg.model_trust_confidence
        and shape.confidence < cfg.geometry_override_confidence
    ):
        return model, score

    return shape.shape, shape.confidence
