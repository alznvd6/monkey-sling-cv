from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from calibration import (
    CALIBRATION_VERSION,
    CalibrationProfile,
    CalibrationSession,
    load_profile,
    save_profile,
)
from config import (
    DEFAULT_DEPTH_MIN_RATIO,
    DEFAULT_LATERAL_LEFT,
    DEFAULT_LATERAL_RIGHT,
    DEFAULT_VERTICAL_HIGH,
    DEFAULT_VERTICAL_LOW,
)


class ProfileTests(unittest.TestCase):
    def test_defaults_are_dimensionless_and_unmeasured(self) -> None:
        profile = CalibrationProfile.defaults()
        self.assertFalse(profile.measured)
        self.assertEqual(profile.depth_min_ratio, DEFAULT_DEPTH_MIN_RATIO)
        self.assertEqual(profile.vertical_low, DEFAULT_VERTICAL_LOW)
        self.assertEqual(profile.vertical_high, DEFAULT_VERTICAL_HIGH)
        self.assertEqual(profile.lateral_left, DEFAULT_LATERAL_LEFT)
        self.assertEqual(profile.lateral_right, DEFAULT_LATERAL_RIGHT)

    def test_from_dict_rejects_wrong_versions_and_non_objects(self) -> None:
        self.assertIsNone(CalibrationProfile.from_dict(None))
        self.assertIsNone(CalibrationProfile.from_dict([]))
        self.assertIsNone(
            CalibrationProfile.from_dict({"version": CALIBRATION_VERSION + 1})
        )

    def test_version_1_hand_width_profiles_are_rejected(self) -> None:
        # v1 stored hand-width units whose defaults saturated the aim after a
        # few percent of the frame; they must not be silently reused.
        self.assertIsNone(
            CalibrationProfile.from_dict(
                {
                    "version": 1,
                    "depth_min_ratio": 0.74,
                    "vertical_low": -0.35,
                    "vertical_high": 0.65,
                    "lateral_left": -0.55,
                    "lateral_right": 0.55,
                }
            )
        )

    def test_from_dict_clamps_and_moves_inverted_ranges_to_defaults(self) -> None:
        profile = CalibrationProfile.from_dict(
            {
                "version": CALIBRATION_VERSION,
                "depth_min_ratio": 0.01,
                "vertical_low": 2,
                "vertical_high": -2,
                "lateral_left": 4,
                "lateral_right": -4,
                "measured": 1,
            }
        )
        assert profile is not None
        self.assertAlmostEqual(profile.depth_min_ratio, 0.45)
        self.assertEqual(profile.vertical_low, DEFAULT_VERTICAL_LOW)
        self.assertEqual(profile.vertical_high, DEFAULT_VERTICAL_HIGH)
        self.assertEqual(profile.lateral_left, DEFAULT_LATERAL_LEFT)
        self.assertEqual(profile.lateral_right, DEFAULT_LATERAL_RIGHT)
        self.assertTrue(profile.measured)


class PersistenceTests(unittest.TestCase):
    def test_save_then_load_round_trips_atomically(self) -> None:
        profile = CalibrationProfile(
            depth_min_ratio=0.66,
            vertical_low=-0.22,
            vertical_high=0.19,
            lateral_left=-0.28,
            lateral_right=0.31,
            measured=True,
            saved_at=123.5,
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "calibration.json"
            self.assertTrue(save_profile(path, profile))
            self.assertTrue(path.is_file())
            self.assertEqual(list(path.parent.glob("*.tmp")), [])
            loaded = load_profile(path)
            self.assertEqual(loaded, profile)
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["version"], CALIBRATION_VERSION)
            self.assertNotIn("landmarks", raw)
            self.assertNotIn("image", raw)

    def test_missing_or_corrupt_file_loads_as_none(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "calibration.json"
            self.assertIsNone(load_profile(path))
            path.write_text("{not json", encoding="utf-8")
            self.assertIsNone(load_profile(path))
            path.write_text(json.dumps({"version": 99}), encoding="utf-8")
            self.assertIsNone(load_profile(path))

    def test_save_failure_is_reported_without_raising(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            # A directory cannot be replaced by a file; the helper must report
            # failure instead of crashing the vision thread.
            path = Path(temp) / "occupied"
            path.mkdir()
            self.assertFalse(save_profile(path, CalibrationProfile.defaults()))


class SessionTests(unittest.TestCase):
    def _session(self) -> CalibrationSession:
        return CalibrationSession(step_started=0.0)

    def test_timed_steps_advance_and_complete(self) -> None:
        session = self._session()
        self.assertEqual(session.step, "NEUTRAL")
        session.observe(0.05, 0.0, 0.0, 1.0, 0.1, 0.2)
        self.assertEqual(session.step, "NEUTRAL")
        session.observe(0.11, 0.0, 0.0, 1.0, 0.1, 0.2)
        self.assertEqual(session.step, "DEPTH")
        session.observe(0.20, 0.0, 0.0, 0.7, 0.1, 0.2)
        self.assertEqual(session.step, "DEPTH")
        session.observe(0.32, 0.0, 0.0, 0.9, 0.1, 0.2)
        self.assertEqual(session.step, "VERTICAL")
        session.observe(0.40, -0.5, 0.0, 1.0, 0.1, 0.2)
        session.observe(0.45, 0.5, 0.0, 1.0, 0.1, 0.2)
        session.observe(0.53, 0.0, -0.6, 1.0, 0.1, 0.2)
        self.assertEqual(session.step, "LATERAL")
        session.observe(0.60, 0.0, 0.7, 1.0, 0.1, 0.2)
        session.observe(0.75, 0.0, 0.0, 1.0, 0.1, 0.2)
        self.assertTrue(session.done)
        self.assertEqual(session.step, "DONE")

    def test_valid_ranges_build_a_measured_profile(self) -> None:
        session = self._session()
        session.step_index = 1  # DEPTH
        session.depth_min_ratio = 0.65
        session.step_index = 2
        session.vertical_low = -0.25
        session.vertical_high = 0.28
        session.step_index = 3
        session.lateral_left = -0.30
        session.lateral_right = 0.33
        profile = session.build_profile()
        self.assertTrue(profile.measured)
        self.assertAlmostEqual(profile.depth_min_ratio, 0.65)
        self.assertAlmostEqual(profile.vertical_low, -0.25)
        self.assertAlmostEqual(profile.vertical_high, 0.28)
        self.assertAlmostEqual(profile.lateral_left, -0.30)
        self.assertAlmostEqual(profile.lateral_right, 0.33)
        self.assertGreater(profile.saved_at, 0)

    def test_missing_samples_fall_back_per_axis(self) -> None:
        session = self._session()
        session.depth_min_ratio = 0.97
        session.vertical_low = -0.01
        session.vertical_high = 0.02
        session.lateral_left = -0.02
        session.lateral_right = 0.02
        profile = session.build_profile()
        self.assertFalse(profile.measured)
        self.assertEqual(profile.depth_min_ratio, DEFAULT_DEPTH_MIN_RATIO)
        self.assertEqual(profile.vertical_low, DEFAULT_VERTICAL_LOW)
        self.assertEqual(profile.vertical_high, DEFAULT_VERTICAL_HIGH)
        self.assertEqual(profile.lateral_left, DEFAULT_LATERAL_LEFT)
        self.assertEqual(profile.lateral_right, DEFAULT_LATERAL_RIGHT)


if __name__ == "__main__":
    unittest.main()
