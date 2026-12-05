from __future__ import annotations

import unittest
from dataclasses import replace

from calibration import CalibrationProfile
from config import (
    CLOSED_FIST,
    IDLE,
    PULLING,
    RELEASE,
    WAIT_FOR_OPEN_PALM,
    GestureConfig,
)
from gesture_core import GestureProcessor, normalize_steering

from tests.helpers import Driver, hand, palm_scale, shift

SYMMETRIC = CalibrationProfile(
    depth_min_ratio=0.74,
    vertical_low=-0.5,
    vertical_high=0.5,
    lateral_left=-0.5,
    lateral_right=0.5,
    measured=True,
)


def driver_with(**overrides) -> Driver:
    return Driver(replace(GestureConfig(), **overrides))


class StateMachineTests(unittest.TestCase):
    def test_open_palm_arms_then_fist_starts_pull(self) -> None:
        driver = Driver()
        driver.arm()
        self.assertEqual(driver.processor.snapshot().phase, IDLE)

        events = driver.repeat(CLOSED_FIST, hand(span_px=160), 4)
        self.assertEqual(events, [])
        snapshot = driver.processor.snapshot()
        self.assertEqual(snapshot.phase, PULLING)
        self.assertTrue(snapshot.calibrated)
        self.assertAlmostEqual(snapshot.baseline_span, palm_scale(160))
        self.assertAlmostEqual(snapshot.power, 0.0)

    def test_fist_without_open_palm_never_arms(self) -> None:
        driver = Driver()
        driver.repeat(CLOSED_FIST, hand(span_px=160), 12)
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)

    def test_off_centre_open_palm_does_not_arm(self) -> None:
        driver = Driver()
        driver.repeat("Open_Palm", hand(cx=0.05, span_px=160), 6)
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)

    def test_pull_and_open_palm_releases_once(self) -> None:
        driver = Driver()
        driver.begin_pull()
        driver.repeat(CLOSED_FIST, hand(span_px=120), 14)

        events = driver.repeat("Open_Palm", hand(span_px=210), 3)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event, "RELEASE")
        self.assertGreater(events[0].power, 0.8)
        self.assertEqual(driver.processor.snapshot().phase, RELEASE)
        self.assertEqual(driver.processor.snapshot().release_count, 1)

        self.assertEqual(driver.repeat("Open_Palm", hand(span_px=210), 5), [])
        self.assertEqual(driver.processor.snapshot().release_count, 1)

    def test_open_palm_must_be_stable_for_three_frames(self) -> None:
        driver = Driver()
        driver.begin_pull()
        driver.repeat(CLOSED_FIST, hand(span_px=120), 10)
        self.assertEqual(driver.repeat("Open_Palm", hand(span_px=210), 2), [])
        events = driver.repeat("Open_Palm", hand(span_px=210), 1)
        self.assertEqual([event.event for event in events], ["RELEASE"])

    def test_weak_pull_does_not_launch(self) -> None:
        driver = Driver()
        driver.begin_pull()
        driver.repeat(CLOSED_FIST, hand(span_px=150), 14)
        events = driver.repeat("Open_Palm", hand(span_px=210), 5)
        self.assertEqual(events, [])
        self.assertEqual(driver.processor.snapshot().release_count, 0)
        self.assertEqual(driver.processor.snapshot().phase, IDLE)
        self.assertIn("Pull farther", driver.processor.snapshot().calibration_message)

    def test_open_without_movement_does_not_launch(self) -> None:
        driver = Driver()
        driver.arm()
        driver.repeat(CLOSED_FIST, hand(span_px=160), 4)
        events = driver.repeat("Open_Palm", hand(span_px=220), 5)
        self.assertEqual(events, [])

    def test_reset_while_pulling_emits_cancel_and_rearms(self) -> None:
        driver = Driver()
        driver.begin_pull()
        driver.repeat(CLOSED_FIST, hand(span_px=130), 5)
        events = driver.processor.reset(driver.now)
        self.assertEqual([event.event for event in events], ["CANCEL"])
        self.assertEqual(events[0].reason, "reset")
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)
        self.assertEqual(driver.processor.snapshot().cancel_count, 1)
        self.assertEqual(driver.repeat("Open_Palm", hand(span_px=210), 5), [])
        self.assertEqual(driver.processor.snapshot().phase, IDLE)

    def test_reset_when_idle_emits_nothing(self) -> None:
        driver = Driver()
        driver.arm()
        self.assertEqual(driver.processor.reset(driver.now), [])
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)


class AimAndPowerTests(unittest.TestCase):
    def test_neutral_hand_has_zero_steering(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.begin_pull(cx=0.5, span_px=160)
        driver.repeat(CLOSED_FIST, hand(cx=0.5, span_px=130), 20)
        snapshot = driver.processor.snapshot()
        self.assertAlmostEqual(snapshot.steering_x, 0.0, places=6)
        self.assertAlmostEqual(snapshot.steering_y, 0.0, places=6)

    def test_steering_direction_and_clamp(self) -> None:
        driver = Driver()
        driver.begin_pull(cx=0.5, span_px=160)
        driver.repeat(CLOSED_FIST, hand(cx=0.62, span_px=140), 12)
        self.assertLess(driver.processor.snapshot().steering_x, -0.2)

        driver.repeat(CLOSED_FIST, hand(cx=0.80, span_px=140), 20)
        self.assertAlmostEqual(driver.processor.snapshot().steering_x, -1.0, places=2)

        driver.repeat(CLOSED_FIST, hand(cx=0.20, span_px=140), 30)
        self.assertAlmostEqual(driver.processor.snapshot().steering_x, 1.0, places=2)

    def test_yaw_deadzone_snaps_small_motion_to_neutral(self) -> None:
        driver = driver_with(yaw_deadzone=0.12)
        driver.begin_pull(cx=0.5, span_px=160)
        # 5 px at a 70 px palm scale is 0.071 hand units, inside the deadzone.
        driver.repeat(CLOSED_FIST, shift(span_px=140, dx_px=5), 12)
        self.assertEqual(driver.processor.snapshot().steering_x, 0.0)

    def test_normalize_steering_is_bounded(self) -> None:
        self.assertEqual(normalize_steering(0.05, 0.12), 0.0)
        self.assertAlmostEqual(normalize_steering(3.0, 0.12), -1.0)
        self.assertAlmostEqual(normalize_steering(-3.0, 0.12), 1.0)

    def test_lower_hand_lowers_pitch_and_raises_with_height(self) -> None:
        low = Driver()
        low.begin_pull(cy=0.5, span_px=160)
        low.repeat(CLOSED_FIST, shift(span_px=160, dy_px=20), 16)
        self.assertLess(low.processor.snapshot().steering_y, -0.5)
        self.assertGreater(low.processor.snapshot().elevation, 0.0)

        high = Driver()
        high.begin_pull(cy=0.5, span_px=160)
        high.repeat(CLOSED_FIST, shift(span_px=160, dy_px=-28), 16)
        self.assertGreater(high.processor.snapshot().steering_y, 0.2)

    def test_vertical_aim_can_still_be_disabled(self) -> None:
        driver = driver_with(enable_vertical_aim=False)
        driver.begin_pull(cx=0.5, cy=0.5, span_px=160)
        driver.repeat(CLOSED_FIST, shift(span_px=160, dy_px=-40), 12)
        self.assertEqual(driver.processor.snapshot().steering_y, 0.0)
        self.assertEqual(driver.processor.snapshot().elevation, 0.0)

    def test_profile_ranges_control_pitch_and_yaw_sensitivity(self) -> None:
        wide = CalibrationProfile(
            vertical_low=-0.8,
            vertical_high=0.8,
            lateral_left=-0.9,
            lateral_right=0.9,
            measured=True,
        )
        driver = Driver(profile=wide)
        driver.begin_pull(span_px=160)
        driver.repeat(CLOSED_FIST, shift(span_px=160, dx_px=40, dy_px=-30), 20)
        # The same hand motion is weaker with the wider calibrated ranges.
        self.assertGreater(driver.processor.snapshot().steering_y, 0.1)
        self.assertLess(driver.processor.snapshot().steering_y, 0.5)
        self.assertLess(driver.processor.snapshot().steering_x, 0.0)
        self.assertGreater(driver.processor.snapshot().steering_x, -0.6)

    def test_release_uses_peak_power_and_latest_aim(self) -> None:
        """Regression: aim must not be frozen at the frame peak power arrived."""
        driver = Driver()
        driver.begin_pull(cx=0.5, span_px=160)

        driver.repeat(CLOSED_FIST, hand(cx=0.68, span_px=120), 20)
        self.assertGreater(driver.processor.snapshot().power, 0.9)
        self.assertLess(driver.processor.snapshot().steering_x, -0.5)

        # Return the fist to the middle without changing depth.
        driver.repeat(CLOSED_FIST, hand(cx=0.5, span_px=120), 30)
        self.assertLess(abs(driver.processor.snapshot().steering_x), 0.05)
        peak_power = driver.processor.snapshot().power

        events = driver.repeat("Open_Palm", hand(cx=0.5, span_px=220), 3)
        self.assertEqual(len(events), 1)
        self.assertAlmostEqual(events[0].power, peak_power, places=2)
        self.assertLess(abs(events[0].steering_x), 0.05)

    def test_open_hand_finger_spread_does_not_shift_aim(self) -> None:
        """Palm-only centre keeps aim stable while fingers extend."""
        driver = Driver()
        driver.begin_pull(cx=0.5, span_px=160)
        driver.repeat(CLOSED_FIST, hand(cx=0.55, span_px=130), 30)
        before = driver.processor.snapshot().steering_x
        events = driver.repeat(
            "Open_Palm", hand(cx=0.55, span_px=220, finger_spread=0.04), 3
        )
        self.assertEqual(len(events), 1)
        self.assertAlmostEqual(events[0].steering_x, before, places=2)


class AxisIndependenceTests(unittest.TestCase):
    def test_depth_changes_only_power(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.begin_pull(span_px=160)
        driver.repeat(CLOSED_FIST, hand(span_px=120), 20)
        snapshot = driver.processor.snapshot()
        self.assertGreater(snapshot.power, 0.8)
        self.assertAlmostEqual(snapshot.steering_x, 0.0, places=6)
        self.assertAlmostEqual(snapshot.steering_y, 0.0, places=6)

    def test_vertical_changes_only_pitch(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.begin_pull(span_px=160)
        driver.repeat(CLOSED_FIST, shift(span_px=160, dy_px=-30), 20)
        snapshot = driver.processor.snapshot()
        self.assertGreater(snapshot.steering_y, 0.2)
        self.assertAlmostEqual(snapshot.steering_x, 0.0, places=6)
        self.assertAlmostEqual(snapshot.power, 0.0, places=6)

    def test_lateral_changes_only_yaw(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.begin_pull(span_px=160)
        driver.repeat(CLOSED_FIST, shift(span_px=160, dx_px=30), 20)
        snapshot = driver.processor.snapshot()
        self.assertLess(snapshot.steering_x, -0.2)
        self.assertAlmostEqual(snapshot.steering_y, 0.0, places=6)
        self.assertAlmostEqual(snapshot.power, 0.0, places=6)

    def test_combined_motion_keeps_each_axis_independent(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.begin_pull(span_px=160)
        driver.repeat(
            CLOSED_FIST, shift(span_px=120, dx_px=-40, dy_px=-30), 24
        )
        snapshot = driver.processor.snapshot()
        self.assertGreater(snapshot.power, 0.8)
        self.assertGreater(snapshot.steering_x, 0.2)  # hand LEFT -> aim RIGHT
        self.assertGreater(snapshot.steering_y, 0.2)  # hand UP -> higher arc


class CalibrationTests(unittest.TestCase):
    def _fast_config(self) -> GestureConfig:
        return replace(
            GestureConfig(),
            calibration_neutral_seconds=0.1,
            calibration_step_seconds=0.8,
        )

    def test_guided_calibration_completes_with_cancel_and_measures_ranges(self) -> None:
        driver = Driver(self._fast_config())
        driver.processor.start_calibration(driver.now)
        self.assertTrue(driver.processor.snapshot().calibrating)

        driver.arm(span_px=160)
        driver.repeat(CLOSED_FIST, hand(span_px=160), 4)
        self.assertEqual(driver.processor.snapshot().phase, PULLING)

        events = []
        step = None
        step_frame = 0
        for _ in range(400):
            current = driver.processor.snapshot().calibration_step
            if current != step:
                step = current
                step_frame = 0
            if step == "DEPTH":
                landmarks = hand(span_px=100)
            elif step == "VERTICAL":
                landmarks = hand(cy=0.5 + (-0.06 if (step_frame // 12) % 2 else 0.06))
            elif step == "LATERAL":
                landmarks = hand(cx=0.5 + (-0.07 if (step_frame // 12) % 2 else 0.07))
            else:
                landmarks = hand(span_px=160)
            step_frame += 1
            events.extend(driver.frame(CLOSED_FIST, landmarks))
            if any(
                event.event == "CANCEL" and event.reason == "calibration complete"
                for event in events
            ):
                break

        self.assertEqual(
            [event.event for event in events if event.event == "CANCEL"],
            ["CANCEL"],
        )
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)
        self.assertFalse(driver.processor.snapshot().calibrating)
        self.assertEqual(driver.processor.snapshot().release_count, 0)

        profile = driver.processor.consume_calibration_result()
        self.assertIsNotNone(profile)
        assert profile is not None
        self.assertTrue(profile.measured)
        self.assertGreater(profile.depth_min_ratio, 0.55)
        self.assertLess(profile.depth_min_ratio, 0.70)
        self.assertLess(profile.vertical_low, -0.15)
        self.assertGreater(profile.vertical_high, 0.15)
        self.assertLess(profile.lateral_left, -0.25)
        self.assertGreater(profile.lateral_right, 0.25)
        self.assertIsNone(driver.processor.consume_calibration_result())

    def test_calibration_profile_is_applied_to_later_pulls(self) -> None:
        driver = Driver(
            self._fast_config(),
            profile=CalibrationProfile(
                depth_min_ratio=0.60,
                vertical_low=-0.5,
                vertical_high=0.5,
                lateral_left=-0.5,
                lateral_right=0.5,
                measured=True,
            ),
        )
        driver.begin_pull(span_px=160)
        driver.repeat(CLOSED_FIST, hand(span_px=128), 24)
        # ratio 0.8 with calibrated max shrink 0.40 gives > 0.4 power.
        self.assertGreater(driver.processor.snapshot().power, 0.35)

    def test_start_calibration_during_pull_cancels_never_releases(self) -> None:
        driver = Driver()
        driver.begin_pull()
        driver.repeat(CLOSED_FIST, hand(span_px=120), 12)
        events = driver.processor.start_calibration(driver.now)
        self.assertEqual([event.event for event in events], ["CANCEL"])
        self.assertEqual(events[0].reason, "calibration started")
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)
        self.assertTrue(driver.processor.snapshot().calibrating)
        self.assertIsNone(driver.processor.consume_calibration_result())

    def test_reset_during_calibration_clears_the_session(self) -> None:
        driver = Driver(self._fast_config())
        driver.processor.start_calibration(driver.now)
        driver.arm(span_px=160)
        driver.repeat(CLOSED_FIST, hand(span_px=150), 10)
        self.assertTrue(driver.processor.snapshot().calibrating)

        events = driver.processor.reset(driver.now)
        self.assertIn("CANCEL", [event.event for event in events])
        self.assertFalse(driver.processor.snapshot().calibrating)
        self.assertIsNone(driver.processor.consume_calibration_result())

    def test_open_palm_during_calibration_interrupts_without_shooting(self) -> None:
        driver = Driver(self._fast_config())
        driver.processor.start_calibration(driver.now)
        driver.arm(span_px=160)
        driver.repeat(CLOSED_FIST, hand(span_px=160), 6)

        events = driver.repeat("Open_Palm", hand(span_px=220), 5)
        self.assertEqual([event.event for event in events], ["CANCEL"])
        self.assertEqual(events[0].reason, "calibration interrupted")
        self.assertEqual(driver.processor.snapshot().release_count, 0)
        self.assertFalse(driver.processor.snapshot().calibrating)
        self.assertIsNone(driver.processor.consume_calibration_result())


class SafetyTests(unittest.TestCase):
    def test_tracking_loss_cancels_exactly_once_after_timeout(self) -> None:
        driver = driver_with(tracking_loss_seconds=0.20)
        driver.begin_pull()
        driver.repeat(CLOSED_FIST, hand(span_px=140), 4)

        self.assertEqual(driver.frame(CLOSED_FIST, None, advance=0.05), [])
        self.assertEqual(driver.frame(CLOSED_FIST, None, advance=0.05), [])
        self.assertEqual(driver.frame(CLOSED_FIST, None, advance=0.05), [])
        events = driver.frame(CLOSED_FIST, None, advance=0.07)
        self.assertEqual([event.event for event in events], ["CANCEL"])
        self.assertEqual(events[0].reason, "tracking lost")
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)
        self.assertEqual(driver.frame(CLOSED_FIST, None, advance=1.0), [])
        self.assertEqual(driver.processor.snapshot().cancel_count, 1)

    def test_hand_at_edge_cancels_then_requires_fresh_arm(self) -> None:
        driver = Driver()
        driver.begin_pull()
        driver.repeat(CLOSED_FIST, hand(span_px=140), 4)
        events = driver.frame(CLOSED_FIST, hand(cx=0.02, span_px=140))
        self.assertEqual([event.event for event in events], ["CANCEL"])
        self.assertEqual(events[0].reason, "hand left the safe area")
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)
        self.assertEqual(driver.frame(CLOSED_FIST, hand(cx=0.02, span_px=140)), [])
        self.assertEqual(driver.processor.snapshot().cancel_count, 1)

    def test_cancelled_pull_cannot_emit_release(self) -> None:
        driver = Driver()
        driver.begin_pull()
        driver.repeat(CLOSED_FIST, hand(span_px=120), 10)
        driver.frame(CLOSED_FIST, None, advance=1.0)
        self.assertEqual(driver.processor.snapshot().cancel_count, 1)
        events = driver.repeat("Open_Palm", hand(span_px=220), 8)
        self.assertEqual(events, [])
        self.assertEqual(driver.processor.snapshot().release_count, 0)

    def test_invalid_baseline_is_rejected_until_span_is_sane(self) -> None:
        driver = driver_with(max_baseline_span_px=300.0)
        # This synthetic hand has a 350 px median palm scale.
        driver.arm(span_px=700)
        driver.repeat(CLOSED_FIST, hand(span_px=700), 4)
        snapshot = driver.processor.snapshot()
        self.assertEqual(snapshot.phase, IDLE)
        self.assertIn("out of range", snapshot.calibration_message)

        driver.repeat(CLOSED_FIST, hand(span_px=160), 1)
        self.assertEqual(driver.processor.snapshot().phase, PULLING)
        self.assertTrue(driver.processor.snapshot().calibrated)


if __name__ == "__main__":
    unittest.main()
