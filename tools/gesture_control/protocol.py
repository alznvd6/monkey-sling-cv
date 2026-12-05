"""Versioned localhost WebSocket protocol (v1).

Server -> browser messages are JSON objects with a protocol version and type.
Only `reset` and `calibrate` are accepted from the browser; neither takes
arguments, so a malicious page cannot inject commands, files, or camera
settings. The added diagnostic fields and the `calibrate` command are
backwards-compatible with the original v1 clients.
"""

from __future__ import annotations

import json
import math
from typing import Any

from config import (
    CLOSED_FIST,
    IDLE,
    OPEN_PALM,
    PULLING,
    RELEASE,
    WAIT_FOR_OPEN_PALM,
)
from gesture_core import GestureSnapshot

PROTOCOL_VERSION = 1
SERVICE_NAME = "monkey-sling-gesture"
MAX_REASON_LENGTH = 200
ALLOWED_PHASES = {WAIT_FOR_OPEN_PALM, IDLE, PULLING, RELEASE}
ALLOWED_GESTURES = {OPEN_PALM, CLOSED_FIST}


class ProtocolError(ValueError):
    """A peer sent something outside protocol v1."""


def _finite(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    number = float(value)
    return number if math.isfinite(number) else default


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def _rounded(value: float) -> float:
    return round(_clamp(value, -1.0, 1.0), 4)


def hello_message(camera_index: int, mirrored: bool = True) -> dict:
    return {
        "version": PROTOCOL_VERSION,
        "type": "hello",
        "service": SERVICE_NAME,
        "cameraIndex": int(camera_index),
        "mirrored": bool(mirrored),
    }


def state_message(seq: int, snapshot: GestureSnapshot) -> dict:
    phase = snapshot.phase if snapshot.phase in ALLOWED_PHASES else WAIT_FOR_OPEN_PALM
    gesture = snapshot.gesture if snapshot.gesture in ALLOWED_GESTURES else None
    baseline = snapshot.baseline_span
    return {
        "version": PROTOCOL_VERSION,
        "type": "state",
        "seq": int(seq),
        "phase": phase,
        "handPresent": bool(snapshot.hand_present),
        "gesture": gesture,
        "confidence": round(_clamp(_finite(snapshot.confidence), 0.0, 1.0), 3),
        "power": round(_clamp(_finite(snapshot.power), 0.0, 1.0), 3),
        "steeringX": _rounded(_finite(snapshot.steering_x)),
        "steeringY": _rounded(_finite(snapshot.steering_y)),
        "calibrated": bool(snapshot.calibrated),
        "baselineSpan": round(_finite(baseline), 1) if baseline else None,
        "centered": bool(snapshot.centered),
        "calibrationMessage": str(snapshot.calibration_message)[:MAX_REASON_LENGTH],
        "calibrating": bool(snapshot.calibrating),
        "calibrationStep": str(snapshot.calibration_step)[:40],
        "depthRatio": round(_finite(snapshot.depth_ratio, 1.0), 3),
        "elevation": round(_clamp(_finite(snapshot.elevation), 0.0, 1.0), 3),
        "lateral": _rounded(_finite(snapshot.lateral)),
        "fps": round(max(0.0, _finite(snapshot.fps)), 1),
        "processingMs": round(max(0.0, _finite(snapshot.processing_ms)), 1),
    }


def release_message(
    seq: int, power: float, steering_x: float, steering_y: float
) -> dict:
    return {
        "version": PROTOCOL_VERSION,
        "type": "release",
        "seq": int(seq),
        "power": round(_clamp(_finite(power), 0.0, 1.0), 4),
        "steeringX": _rounded(_finite(steering_x)),
        "steeringY": _rounded(_finite(steering_y)),
    }


def cancel_message(seq: int, reason: str) -> dict:
    return {
        "version": PROTOCOL_VERSION,
        "type": "cancel",
        "seq": int(seq),
        "reason": str(reason)[:MAX_REASON_LENGTH],
    }


def status_message(seq: int, level: str, message: str) -> dict:
    safe_level = level if level in ("info", "error") else "info"
    return {
        "version": PROTOCOL_VERSION,
        "type": "status",
        "seq": int(seq),
        "level": safe_level,
        "message": str(message)[:MAX_REASON_LENGTH],
    }


def encode(message: dict) -> str:
    return json.dumps(message, separators=(",", ":"), allow_nan=False)


def parse_client_message(raw: str | bytes, max_bytes: int) -> dict:
    """Validate a browser frame and return `{"type": "reset"|"calibrate"}`."""
    if isinstance(raw, bytes):
        if len(raw) > max_bytes:
            raise ProtocolError("message too large")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("message must be UTF-8") from exc
    else:
        if len(raw.encode("utf-8")) > max_bytes:
            raise ProtocolError("message too large")
        text = raw

    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ProtocolError("invalid JSON") from exc
    if not isinstance(payload, dict):
        raise ProtocolError("message must be an object")
    version = payload.get("version")
    if isinstance(version, bool) or version != PROTOCOL_VERSION:
        raise ProtocolError("unsupported protocol version")
    command = payload.get("type")
    if command not in ("reset", "calibrate"):
        raise ProtocolError("unsupported command")
    return {"type": command}
