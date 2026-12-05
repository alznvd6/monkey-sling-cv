from __future__ import annotations

import json
import math
import unittest

from config import (
    CLOSED_FIST,
    IDLE,
    PARTIAL_HAND,
    PULLING,
    WAIT_FOR_OPEN_PALM,
)
from gesture_core import GestureSnapshot
from protocol import (
    PROTOCOL_VERSION,
    ProtocolError,
    cancel_message,
    encode,
    hello_message,
    parse_client_message,
    release_message,
    state_message,
    status_message,
)


def snapshot(**overrides) -> GestureSnapshot:
    values = dict(
        phase=PULLING,
        hand_present=True,
        gesture=CLOSED_FIST,
        confidence=0.91,
        power=0.75,
        steering_x=-0.4,
        steering_y=0.0,
        calibrated=True,
        baseline_span=152.4,
        centered=True,
        release_count=0,
        cancel_count=0,
        calibration_message="Pull the fist toward you",
    )
    values.update(overrides)
    return GestureSnapshot(**values)


class OutboundMessageTests(unittest.TestCase):
    def test_hello_identifies_service_and_version(self) -> None:
        message = hello_message(2)
        self.assertEqual(message["version"], PROTOCOL_VERSION)
        self.assertEqual(message["type"], "hello")
        self.assertEqual(message["service"], "monkey-sling-gesture")
        self.assertEqual(message["cameraIndex"], 2)
        self.assertTrue(message["mirrored"])

    def test_state_message_has_all_ui_fields_and_seq(self) -> None:
        message = state_message(7, snapshot())
        expected = {
            "version", "type", "seq", "phase", "handPresent", "gesture",
            "confidence", "power", "steeringX", "steeringY", "calibrated",
            "baselineSpan", "centered", "calibrationMessage",
            "calibrating", "calibrationStep", "depthRatio", "elevation",
            "lateral", "fps", "processingMs", "handX", "handY",
            "fingerExtended", "shapeConfidence", "interaction",
        }
        self.assertEqual(set(message), expected)
        self.assertEqual(message["type"], "state")
        self.assertEqual(message["seq"], 7)
        self.assertEqual(message["phase"], PULLING)
        self.assertEqual(message["gesture"], CLOSED_FIST)
        self.assertAlmostEqual(message["power"], 0.75)
        self.assertAlmostEqual(message["steeringX"], -0.4)
        self.assertFalse(message["calibrating"])
        self.assertEqual(message["calibrationStep"], "")
        self.assertEqual(message["depthRatio"], 1.0)
        self.assertEqual(message["elevation"], 0.0)
        self.assertEqual(message["lateral"], 0.0)
        self.assertEqual(message["fps"], 0.0)
        self.assertEqual(message["processingMs"], 0.0)

    def test_state_message_reports_calibration_and_timing(self) -> None:
        message = state_message(
            8,
            snapshot(
                calibrating=True,
                calibration_step="VERTICAL",
                depth_ratio=0.68,
                elevation=0.72,
                lateral=-0.31,
                fps=29.97,
                processing_ms=11.24,
            ),
        )
        self.assertTrue(message["calibrating"])
        self.assertEqual(message["calibrationStep"], "VERTICAL")
        self.assertAlmostEqual(message["depthRatio"], 0.68)
        self.assertAlmostEqual(message["elevation"], 0.72)
        self.assertAlmostEqual(message["lateral"], -0.31)
        self.assertAlmostEqual(message["fps"], 30.0)
        self.assertAlmostEqual(message["processingMs"], 11.2)

    def test_state_message_sanitizes_invalid_values(self) -> None:
        message = state_message(
            1,
            snapshot(
                phase="garbage",
                gesture="Pointing_Up",
                confidence=float("nan"),
                power=5,
                steering_x=-9,
                steering_y=math.inf,
                baseline_span=0,
                calibration_step="x" * 80,
                depth_ratio=float("inf"),
                elevation=-5,
                lateral=math.nan,
                fps=float("nan"),
                processing_ms=-3,
            ),
        )
        self.assertEqual(message["phase"], WAIT_FOR_OPEN_PALM)
        self.assertIsNone(message["gesture"])
        self.assertEqual(message["confidence"], 0.0)
        self.assertEqual(message["power"], 1.0)
        self.assertEqual(message["steeringX"], -1.0)
        self.assertEqual(message["steeringY"], 0.0)
        self.assertIsNone(message["baselineSpan"])
        self.assertEqual(message["depthRatio"], 1.0)
        self.assertEqual(message["elevation"], 0.0)
        self.assertEqual(message["lateral"], 0.0)
        self.assertEqual(message["fps"], 0.0)
        self.assertEqual(message["processingMs"], 0.0)
        self.assertLessEqual(len(message["calibrationStep"]), 40)

    def test_idle_state_reports_no_live_calibration(self) -> None:
        message = state_message(
            3, snapshot(phase=IDLE, calibrated=False, baseline_span=None)
        )
        self.assertEqual(message["phase"], IDLE)
        self.assertFalse(message["calibrated"])
        self.assertIsNone(message["baselineSpan"])

    def test_state_reports_tracking_and_interaction_details(self) -> None:
        message = state_message(
            4,
            snapshot(hand_x=0.312, hand_y=0.844, finger_extended=2,
                     shape_confidence=0.71, interaction="GRABBED",
                     gesture=PARTIAL_HAND),
        )
        self.assertAlmostEqual(message["handX"], 0.312)
        self.assertAlmostEqual(message["handY"], 0.844)
        self.assertEqual(message["fingerExtended"], 2)
        self.assertAlmostEqual(message["shapeConfidence"], 0.71)
        self.assertEqual(message["interaction"], "GRABBED")
        self.assertEqual(message["gesture"], PARTIAL_HAND)

    def test_unknown_interaction_and_tracking_values_are_sanitized(self) -> None:
        message = state_message(
            5,
            snapshot(interaction="dancing", hand_x=7.0, hand_y=-2.0,
                     finger_extended=99, shape_confidence=float("nan")),
        )
        self.assertEqual(message["interaction"], "IDLE")
        self.assertEqual(message["handX"], 1.0)
        self.assertEqual(message["handY"], 0.0)
        self.assertEqual(message["fingerExtended"], 5)
        self.assertEqual(message["shapeConfidence"], 0.0)

    def test_hello_reports_preview_and_negotiated_camera(self) -> None:
        message = hello_message(
            0,
            preview_url="http://127.0.0.1:8766/preview.mjpg",
            camera=type(
                "Camera", (),
                {"width": 1280, "height": 720, "fps": 29.97},
            )(),
        )
        self.assertEqual(message["previewUrl"], "http://127.0.0.1:8766/preview.mjpg")
        self.assertEqual(message["cameraWidth"], 1280)
        self.assertEqual(message["cameraHeight"], 720)
        self.assertAlmostEqual(message["cameraFps"], 30.0)

        plain = hello_message(1)
        self.assertIsNone(plain["previewUrl"])
        self.assertNotIn("cameraWidth", plain)

    def test_release_and_cancel_messages(self) -> None:
        release = release_message(9, 0.87654, -0.33333, 0.0)
        self.assertEqual(release["type"], "release")
        self.assertEqual(release["seq"], 9)
        self.assertAlmostEqual(release["power"], 0.8765)
        self.assertAlmostEqual(release["steeringX"], -0.3333)

        cancel = cancel_message(10, "tracking lost")
        self.assertEqual(cancel["type"], "cancel")
        self.assertEqual(cancel["reason"], "tracking lost")

    def test_status_message_level_is_bounded(self) -> None:
        message = status_message(2, "catastrophic", "x" * 500)
        self.assertEqual(message["level"], "info")
        self.assertLessEqual(len(message["message"]), 200)

    def test_encoded_json_is_compact_and_finite(self) -> None:
        text = encode(state_message(1, snapshot(confidence=float("inf"))))
        self.assertNotIn("NaN", text)
        self.assertNotIn("Infinity", text)
        self.assertNotIn('": ', text)
        self.assertNotIn(', "', text)


class InboundMessageTests(unittest.TestCase):
    def test_accepts_reset_as_text_and_bytes(self) -> None:
        raw = json.dumps({"version": 1, "type": "reset"})
        self.assertEqual(parse_client_message(raw, 4096), {"type": "reset"})
        self.assertEqual(parse_client_message(raw.encode(), 4096), {"type": "reset"})

    def test_accepts_calibrate(self) -> None:
        raw = json.dumps({"version": 1, "type": "calibrate"})
        self.assertEqual(parse_client_message(raw, 4096), {"type": "calibrate"})
        # Extra arguments are ignored, exactly like reset; the service never
        # accepts paths or tuning from the page.
        raw = json.dumps({"version": 1, "type": "calibrate", "file": "x"})
        self.assertEqual(parse_client_message(raw, 4096), {"type": "calibrate"})

    def test_rejects_wrong_version(self) -> None:
        with self.assertRaises(ProtocolError):
            parse_client_message('{"version":2,"type":"reset"}', 4096)
        with self.assertRaises(ProtocolError):
            parse_client_message('{"version":true,"type":"reset"}', 4096)

    def test_rejects_unknown_or_missing_command(self) -> None:
        for payload in (
            {"version": 1, "type": "launch"},
            {"version": 1},
            {"version": 1, "type": "reset", "file": "C:/secret"},
        ):
            if payload.get("file"):
                # Unknown fields must not turn reset into another command, but
                # reset itself stays valid.
                self.assertEqual(
                    parse_client_message(json.dumps(payload), 4096), {"type": "reset"}
                )
            else:
                with self.assertRaises(ProtocolError):
                    parse_client_message(json.dumps(payload), 4096)

    def test_rejects_malformed_and_non_object_json(self) -> None:
        for raw in ("not json", "[]", "null", '"reset"', "{"):
            with self.assertRaises(ProtocolError):
                parse_client_message(raw, 4096)

    def test_rejects_oversized_and_invalid_utf8(self) -> None:
        with self.assertRaises(ProtocolError):
            parse_client_message(b"x" * 5000, 100)
        with self.assertRaises(ProtocolError):
            parse_client_message(b"\xff\xfe", 4096)


if __name__ == "__main__":
    unittest.main()
