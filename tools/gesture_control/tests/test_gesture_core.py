from __future__ import annotations

import unittest
from dataclasses import replace

from config import CLOSED_FIST, IDLE, PULLING, RELEASE, WAIT_FOR_OPEN_PALM, GestureConfig
from gesture_core import GestureProcessor, normalize_steering

from tests.helpers import Driver, hand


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
        self.assertEqual(snapshot.baseline_span, 160.0)
        self.assertEqual(snapshot.power, 0.0)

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
        driver.repeat(CLOSED_FIST, hand(span_px=155), 14)
        events = driver.repeat("Open_Palm", hand(span_px=210), 5)
        self.assertEqual(events, [])
        self.assertEqual(driver.processor.snapshot().release_count, 0)
        self.assertEqual(driver.processor.snapshot().phase, IDLE)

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
        driver = Driver()
        driver.begin_pull(cx=0.5, span_px=160)
        driver.repeat(CLOSED_FIST, hand(cx=0.5, span_px=130), 6)
        snapshot = driver.processor.snapshot()
        self.assertEqual(snapshot.steering_x, 0.0)
        self.assertEqual(snapshot.steering_y, 0.0)

    def test_steering_direction_and_clamp(self) -> None:
        driver = Driver()
        driver.begin_pull(cx=0.5, span_px=160)
        driver.repeat(CLOSED_FIST, hand(cx=0.62, span_px=140), 12)
        self.assertLess(driver.processor.snapshot().steering_x, -0.2)

        driver.repeat(CLOSED_FIST, hand(cx=0.80, span_px=140), 20)
        self.assertAlmostEqual(driver.processor.snapshot().steering_x, -1.0)

        driver.repeat(CLOSED_FIST, hand(cx=0.20, span_px=140), 30)
        self.assertAlmostEqual(driver.processor.snapshot().steering_x, 1.0)

    def test_deadzone_snaps_small_motion_to_neutral(self) -> None:
        driver = Driver(GestureConfig(steering_deadzone=0.12))
        driver.begin_pull(cx=0.5, span_px=160)
        driver.repeat(CLOSED_FIST, hand(cx=0.515, span_px=140), 12)
        self.assertEqual(driver.processor.snapshot().steering_x, 0.0)

    def test_normalize_steering_is_bounded(self) -> None:
        self.assertEqual(normalize_steering(0.05, 0.12), 0.0)
        self.assertAlmostEqual(normalize_steering(3.0, 0.12), -1.0)
        self.assertAlmostEqual(normalize_steering(-3.0, 0.12), 1.0)

    def test_vertical_aim_is_disabled_by_default(self) -> None:
        driver = Driver()
        driver.begin_pull(cx=0.5, cy=0.5, span_px=160)
        driver.repeat(CLOSED_FIST, hand(cx=0.5, cy=0.2, span_px=120), 10)
        self.assertEqual(driver.processor.snapshot().steering_y, 0.0)

    def test_optimal_vertical_aim_can_be_enabled(self) -> None:
        driver = Driver(GestureConfig(enable_vertical_aim=True))
        driver.begin_pull(cx=0.5, cy=0.5, span_px=160)
        driver.repeat(CLOSED_FIST, hand(cx=0.5, cy=0.3, span_px=140), 12)
        self.assertGreater(driver.processor.snapshot().steering_y, 0.2)

    def test_release_uses_peak_power_and_latest_aim(self) -> None:
        """Regression: old code froze aim at the frame peak power was reached."""
        driver = Driver()
        driver.begin_pull(cx=0.5, span_px=160)

        # Reach peak power while the fist is to the frame-right (aim left).
        driver.repeat(CLOSED_FIST, hand(cx=0.68, span_px=120), 12)
        peak_snapshot = driver.processor.snapshot()
        self.assertGreater(peak_snapshot.power, 0.9)
        peak_power = peak_snapshot.power
        self.assertLess(peak_snapshot.steering_x, -0.5)

        # Return the fist to the middle without changing depth.
        driver.repeat(CLOSED_FIST, hand(cx=0.5, span_px=120), 14)
        self.assertEqual(driver.processor.snapshot().steering_x, 0.0)
        peak_power = driver.processor.snapshot().power

        events = driver.repeat("Open_Palm", hand(cx=0.5, span_px=220), 3)
        self.assertEqual(len(events), 1)
        self.assertAlmostEqual(events[0].power, peak_power, places=2)
        self.assertEqual(events[0].steering_x, 0.0)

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


class SafetyTests(unittest.TestCase):
    def test_tracking_loss_cancels_exactly_once_after_timeout(self) -> None:
        driver = Driver(GestureConfig(tracking_loss_seconds=0.20))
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
        driver = Driver(GestureConfig(max_baseline_span_px=500.0))
        driver.arm(span_px=600)
        driver.repeat(CLOSED_FIST, hand(span_px=600), 4)
        snapshot = driver.processor.snapshot()
        self.assertEqual(snapshot.phase, IDLE)
        self.assertIn("out of range", snapshot.calibration_message)

        driver.repeat(CLOSED_FIST, hand(span_px=160), 1)
        self.assertEqual(driver.processor.snapshot().phase, PULLING)
        self.assertTrue(driver.processor.snapshot().calibrated)


if __name__ == "__main__":
    unittest.main()
