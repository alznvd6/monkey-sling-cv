from __future__ import annotations

import unittest
from dataclasses import replace

from calibration import CalibrationProfile
from config import (
    CLOSED_FIST,
    IDLE,
    OPEN_PALM,
    PULLING,
    RELEASE,
    WAIT_FOR_OPEN_PALM,
    GestureConfig,
)
from gesture_core import GestureProcessor

from tests.helpers import FIST, OPEN, PARTIAL, Driver, hand, real_hand

SYMMETRIC = CalibrationProfile(
    depth_min_ratio=0.62,
    vertical_low=-0.20,
    vertical_high=0.20,
    lateral_left=-0.25,
    lateral_right=0.25,
    measured=True,
)


def driver_with(**overrides) -> Driver:
    return Driver(replace(GestureConfig(), **overrides))


class EngageTests(unittest.TestCase):
    def test_closed_fist_engages_immediately_without_an_open_palm(self) -> None:
        driver = Driver()
        events = driver.grab(cx=0.12, cy=0.22)
        self.assertEqual(events, [])
        snapshot = driver.processor.snapshot()
        self.assertEqual(snapshot.phase, PULLING)
        self.assertTrue(snapshot.calibrated)
        self.assertAlmostEqual(snapshot.baseline_span or 0.0, 186.0, delta=6.0)
        self.assertAlmostEqual(snapshot.power, 0.0)

    def test_closed_fist_engages_near_the_frame_edge(self) -> None:
        driver = Driver()
        driver.grab(cx=0.06, cy=0.9)
        self.assertEqual(driver.processor.snapshot().phase, PULLING)

    def test_geometry_alone_can_engage_when_the_model_label_is_missing(self) -> None:
        driver = Driver()
        driver.pose(FIST, 0.4, 0.4, 200.0, count=7, label=None, score=0.0)
        self.assertEqual(driver.processor.snapshot().phase, PULLING)

    def test_weak_or_missing_gesture_never_engages(self) -> None:
        driver = Driver()
        driver.pose(PARTIAL, count=10)
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)

    def test_open_palm_moves_from_wait_to_ready(self) -> None:
        driver = Driver()
        driver.arm()
        self.assertEqual(driver.processor.snapshot().phase, IDLE)

    def test_fist_remains_engaged_while_closed(self) -> None:
        driver = Driver()
        driver.grab()
        driver.repeat(CLOSED_FIST, real_hand(FIST), 40)
        self.assertEqual(driver.processor.snapshot().phase, PULLING)
        self.assertEqual(driver.processor.snapshot().cancel_count, 0)


class ReleaseTests(unittest.TestCase):
    def _charged_driver(self) -> Driver:
        driver = Driver()
        driver.grab()
        driver.push(120, count=16)
        self.assertGreater(driver.processor.snapshot().power, 0.9)
        return driver

    def test_open_palm_releases_exactly_once(self) -> None:
        driver = self._charged_driver()
        events = driver.open_hand(210, count=3)
        self.assertEqual([event.event for event in events], ["RELEASE"])
        self.assertGreater(events[0].power, 0.9)
        self.assertEqual(driver.processor.snapshot().phase, RELEASE)
        self.assertEqual(driver.processor.snapshot().release_count, 1)

        self.assertEqual(driver.open_hand(210, count=6), [])
        self.assertEqual(driver.processor.snapshot().release_count, 1)

    def test_release_needs_three_confirmed_open_frames(self) -> None:
        driver = self._charged_driver()
        self.assertEqual(driver.open_hand(210, count=2), [])
        # The third consecutive open frame is the one that fires.
        events = driver.open_hand(210, count=1)
        self.assertEqual([event.event for event in events], ["RELEASE"])

    def test_partial_hand_never_releases_even_with_a_confident_open_label(self) -> None:
        driver = self._charged_driver()
        # MediaPipe mistakes a half-open hand for Open_Palm; geometry says no.
        for _ in range(8):
            driver.pose(PARTIAL, label=OPEN_PALM, score=0.97)
        snapshot = driver.processor.snapshot()
        self.assertEqual(snapshot.release_count, 0)
        self.assertEqual(snapshot.phase, PULLING)
        self.assertEqual(snapshot.gesture, "Partial_Hand")

    def test_partial_hand_does_not_spoil_a_later_release(self) -> None:
        driver = self._charged_driver()
        driver.pose(PARTIAL, count=6)
        self.assertEqual(driver.processor.snapshot().release_count, 0)
        events = driver.open_hand(210, count=3)
        self.assertEqual([event.event for event in events], ["RELEASE"])

    def test_weak_pull_returns_to_ready_without_launching(self) -> None:
        driver = Driver()
        driver.grab()
        driver.push(196, count=10)
        events = driver.open_hand(210, count=5)
        self.assertEqual(events, [])
        snapshot = driver.processor.snapshot()
        self.assertEqual(snapshot.release_count, 0)
        self.assertEqual(snapshot.phase, IDLE)
        self.assertIn("AWAY", snapshot.calibration_message)

    def test_one_launch_per_close_open_cycle(self) -> None:
        driver = self._charged_driver()
        driver.open_hand(210, count=3)
        self.assertEqual(driver.processor.snapshot().release_count, 1)

        # Ride out the release display, then a fresh fist starts a new pull.
        driver.open_hand(210, count=32)
        self.assertEqual(driver.processor.snapshot().phase, IDLE)
        driver.grab()
        self.assertEqual(driver.processor.snapshot().phase, PULLING)
        self.assertEqual(driver.processor.snapshot().release_count, 1)

        driver.push(120, count=16)
        events = driver.open_hand(210, count=3)
        self.assertEqual([event.event for event in events], ["RELEASE"])
        self.assertEqual(driver.processor.snapshot().release_count, 2)

    def test_open_without_pushing_does_not_launch(self) -> None:
        driver = Driver()
        driver.grab()
        events = driver.open_hand(220, count=5)
        self.assertEqual(events, [])
        self.assertEqual(driver.processor.snapshot().release_count, 0)


class AimTests(unittest.TestCase):
    def test_neutral_hand_has_zero_steering(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.grab(0.5, 0.5, 200)
        driver.push(140, 0.5, 0.5, count=20)
        snapshot = driver.processor.snapshot()
        self.assertAlmostEqual(snapshot.steering_x, 0.0, places=6)
        self.assertAlmostEqual(snapshot.steering_y, 0.0, places=6)

    def test_pulling_right_aims_left_and_pulling_left_aims_right(self) -> None:
        # Inverse slingshot mapping: the aim opposes the hand pull. +steeringX
        # is world +Z, the player's right, so a left pull must produce it.
        pulled_right = Driver(profile=SYMMETRIC)
        pulled_right.grab(0.5)
        pulled_right.push(180, cx=0.55, count=20)
        self.assertLess(pulled_right.processor.snapshot().steering_x, -0.05)

        pulled_left = Driver(profile=SYMMETRIC)
        pulled_left.grab(0.5)
        pulled_left.push(180, cx=0.45, count=20)
        self.assertGreater(pulled_left.processor.snapshot().steering_x, 0.05)

    def test_full_lateral_range_is_usable_not_saturated_at_a_few_pixels(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.grab(0.5)
        # 0.24 of the frame width is the calibrated full-range distance.
        driver.push(180, cx=0.74, count=24)  # pull right
        self.assertLess(driver.processor.snapshot().steering_x, -0.85)

        driver.push(180, cx=0.26, count=24)  # pull left
        self.assertGreater(driver.processor.snapshot().steering_x, 0.85)

    def test_small_lateral_motion_is_partial_not_instantly_maxed(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.grab(0.5)
        driver.push(180, cx=0.55, count=24)
        steering = driver.processor.snapshot().steering_x
        self.assertLess(steering, -0.05)
        self.assertGreater(steering, -0.25)

    def test_pulling_down_raises_the_arc_and_up_lowers_it(self) -> None:
        pulled_down = Driver(profile=SYMMETRIC)
        pulled_down.grab(0.5, 0.5)
        pulled_down.push(180, cy=0.65, count=20)
        self.assertGreater(pulled_down.processor.snapshot().steering_y, 0.5)
        self.assertGreater(pulled_down.processor.snapshot().elevation, 0.7)

        pulled_up = Driver(profile=SYMMETRIC)
        pulled_up.grab(0.5, 0.5)
        pulled_up.push(180, cy=0.35, count=20)
        self.assertLess(pulled_up.processor.snapshot().steering_y, -0.5)
        self.assertLess(pulled_up.processor.snapshot().elevation, 0.3)

    def test_four_diagonals_invert_both_axes(self) -> None:
        # (pull dx, pull dy, expected aim x sign, expected aim y sign)
        cases = [
            (-0.18, 0.18, 1, 1),  # pull left+down  -> aim right+up
            (0.18, 0.18, -1, 1),  # pull right+down -> aim left+up
            (-0.18, -0.18, 1, -1),  # pull left+up   -> aim right+down
            (0.18, -0.18, -1, -1),  # pull right+up  -> aim left+down
        ]
        for dx, dy, aim_x, aim_y in cases:
            with self.subTest(dx=dx, dy=dy):
                driver = Driver(profile=SYMMETRIC)
                driver.grab(0.5, 0.5)
                driver.push(180, cx=0.5 + dx, cy=0.5 + dy, count=24)
                snapshot = driver.processor.snapshot()
                if aim_x > 0:
                    self.assertGreater(snapshot.steering_x, 0.4)
                else:
                    self.assertLess(snapshot.steering_x, -0.4)
                if aim_y > 0:
                    self.assertGreater(snapshot.steering_y, 0.4)
                else:
                    self.assertLess(snapshot.steering_y, -0.4)

    def test_vertical_aim_can_be_disabled(self) -> None:
        driver = driver_with(enable_vertical_aim=False)
        driver.grab(0.5, 0.5)
        driver.push(180, cy=0.3, count=14)
        self.assertEqual(driver.processor.snapshot().steering_y, 0.0)

    def test_resolution_does_not_change_the_mapping(self) -> None:
        hd = Driver(profile=SYMMETRIC, frame_w=1280, frame_h=720)
        hd.grab(0.5, 0.5, 400)
        hd.push(360, cx=0.74, count=24)
        large = hd.processor.snapshot().steering_x

        sd = Driver(profile=SYMMETRIC)
        sd.grab(0.5, 0.5, 200)
        sd.push(180, cx=0.74, count=24)
        small = sd.processor.snapshot().steering_x

        self.assertAlmostEqual(large, small, delta=0.02)
        # Same pull-right displacement at either resolution: aim left, full range.
        self.assertLess(large, -0.85)

    def test_wide_profile_reduces_sensitivity(self) -> None:
        wide = CalibrationProfile(
            vertical_low=-0.40,
            vertical_high=0.40,
            lateral_left=-0.45,
            lateral_right=0.45,
            measured=True,
        )
        driver = Driver(profile=wide)
        driver.grab(0.5)
        driver.push(180, cx=0.6, cy=0.4, count=24)
        snapshot = driver.processor.snapshot()
        self.assertLess(snapshot.steering_x, -0.05)
        self.assertGreater(snapshot.steering_x, -0.35)
        self.assertLess(snapshot.steering_y, -0.05)
        self.assertGreater(snapshot.steering_y, -0.35)


class PowerTests(unittest.TestCase):
    def test_farther_hand_monotonically_increases_power(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.grab(0.5, 0.5, 200)
        powers = []
        for palm_px in (185, 165, 145, 125):
            driver.push(palm_px, count=14)
            powers.append(driver.processor.snapshot().power)
        self.assertGreater(powers[0], 0.0)
        for first, second in zip(powers, powers[1:]):
            self.assertGreater(second, first + 0.1)
        self.assertGreater(powers[-1], 0.9)

    def test_closer_hand_keeps_power_at_zero(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.grab(0.5, 0.5, 200)
        driver.push(230, count=14)
        self.assertEqual(driver.processor.snapshot().power, 0.0)

    def test_power_saturates_only_at_the_calibrated_maximum(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.grab(0.5, 0.5, 200)
        driver.push(130, count=14)
        near_max = driver.processor.snapshot().power
        self.assertGreater(near_max, 0.85)
        self.assertLess(near_max, 1.0)
        driver.push(100, count=14)
        self.assertAlmostEqual(driver.processor.snapshot().power, 1.0, places=3)

    def test_depth_changes_only_power(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.grab(0.5, 0.5, 200)
        driver.push(120, count=20)
        snapshot = driver.processor.snapshot()
        self.assertGreater(snapshot.power, 0.9)
        self.assertAlmostEqual(snapshot.steering_x, 0.0, places=6)
        self.assertAlmostEqual(snapshot.steering_y, 0.0, places=6)

    def test_axes_remain_independent_in_a_combined_move(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.grab(0.5, 0.5, 200)
        driver.push(120, cx=0.62, cy=0.4, count=24)
        snapshot = driver.processor.snapshot()
        self.assertGreater(snapshot.power, 0.9)
        # Pulled right and up: aim left and down, with no axis cross-talk.
        self.assertLess(snapshot.steering_x, -0.1)
        self.assertLess(snapshot.steering_y, -0.1)

    def test_release_uses_peak_power_and_latest_aim(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.grab(0.5, 0.5, 200)
        driver.push(120, cx=0.68, count=20)
        self.assertLess(driver.processor.snapshot().steering_x, -0.3)
        peak_power = driver.processor.snapshot().power

        driver.push(120, cx=0.5, count=24)
        self.assertLess(abs(driver.processor.snapshot().steering_x), 0.05)

        events = driver.open_hand(210, count=3)
        self.assertEqual(len(events), 1)
        self.assertAlmostEqual(events[0].power, peak_power, places=2)
        self.assertLess(abs(events[0].steering_x), 0.05)

    def test_release_event_carries_the_inverse_aim(self) -> None:
        driver = Driver(profile=SYMMETRIC)
        driver.grab(0.5, 0.5, 200)
        # Pull left and down while pushing away for power.
        driver.push(120, cx=0.32, cy=0.68, count=24)
        events = driver.open_hand(210, count=3)
        self.assertEqual([event.event for event in events], ["RELEASE"])
        self.assertGreater(events[0].steering_x, 0.4)
        self.assertGreater(events[0].steering_y, 0.4)


class TrackLossTests(unittest.TestCase):
    def test_tracking_loss_cancels_exactly_once_after_the_timeout(self) -> None:
        driver = driver_with(tracking_loss_seconds=0.30)
        driver.grab()
        driver.push(140, count=6)

        self.assertEqual(driver.frame(CLOSED_FIST, None, advance=0.05), [])
        self.assertEqual(driver.frame(CLOSED_FIST, None, advance=0.05), [])
        self.assertEqual(driver.frame(CLOSED_FIST, None, advance=0.05), [])
        events = driver.frame(CLOSED_FIST, None, advance=0.2)
        self.assertEqual([event.event for event in events], ["CANCEL"])
        self.assertEqual(events[0].reason, "tracking lost")
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)
        self.assertEqual(driver.frame(CLOSED_FIST, None, advance=1.0), [])
        self.assertEqual(driver.processor.snapshot().cancel_count, 1)

    def test_lost_hand_is_never_read_as_an_open_hand(self) -> None:
        driver = Driver()
        driver.grab()
        driver.push(120, count=12)
        driver.frame(CLOSED_FIST, None, advance=1.0)
        self.assertEqual(driver.processor.snapshot().release_count, 0)
        driver.open_hand(210, count=8)
        self.assertEqual(driver.processor.snapshot().release_count, 0)

    def test_moving_to_the_frame_edge_does_not_cancel_the_pull(self) -> None:
        driver = Driver()
        driver.grab(0.5)
        driver.push(180, cx=0.03, count=8)
        snapshot = driver.processor.snapshot()
        self.assertEqual(snapshot.phase, PULLING)
        self.assertEqual(snapshot.cancel_count, 0)
        # Pulled to the left edge: aim clamps at the far right, never cancels.
        self.assertGreater(snapshot.steering_x, 0.95)

    def test_hand_recovers_after_a_brief_occlusion(self) -> None:
        driver = Driver()
        driver.grab()
        driver.push(140, count=8)
        power_before = driver.processor.snapshot().power
        driver.frame(CLOSED_FIST, None, advance=0.1)
        driver.push(140, count=6)
        snapshot = driver.processor.snapshot()
        self.assertEqual(snapshot.phase, PULLING)
        self.assertAlmostEqual(snapshot.power, power_before, delta=0.05)


class ResetAndCalibrationTests(unittest.TestCase):
    def test_reset_cancels_a_pull_and_rearms(self) -> None:
        driver = Driver()
        driver.grab()
        driver.push(130, count=5)
        events = driver.processor.reset(driver.now)
        self.assertEqual([event.event for event in events], ["CANCEL"])
        self.assertEqual(events[0].reason, "reset")
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)
        self.assertEqual(driver.processor.snapshot().cancel_count, 1)

        # A fist can grab again immediately after a reset.
        driver.grab()
        self.assertEqual(driver.processor.snapshot().phase, PULLING)

    def _fast_config(self) -> GestureConfig:
        return replace(
            GestureConfig(),
            calibration_neutral_seconds=0.1,
            calibration_step_seconds=0.8,
        )

    def test_guided_calibration_measures_frame_fraction_ranges(self) -> None:
        driver = Driver(self._fast_config())
        driver.processor.start_calibration(driver.now)
        self.assertTrue(driver.processor.snapshot().calibrating)

        driver.grab()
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
                points = real_hand(FIST, palm_px=120)
            elif step == "VERTICAL":
                cy = 0.5 + (-0.12 if (step_frame // 12) % 2 else 0.12)
                points = real_hand(FIST, cy=cy, palm_px=200)
            elif step == "LATERAL":
                cx = 0.5 + (-0.16 if (step_frame // 12) % 2 else 0.16)
                points = real_hand(FIST, cx=cx, palm_px=200)
            else:
                points = real_hand(FIST, palm_px=200)
            step_frame += 1
            events.extend(driver.frame(CLOSED_FIST, points))
            if any(
                event.event == "CANCEL" and event.reason == "calibration complete"
                for event in events
            ):
                break

        self.assertEqual(
            [event.event for event in events if event.event == "CANCEL"],
            ["CANCEL"],
        )
        self.assertFalse(driver.processor.snapshot().calibrating)
        self.assertEqual(driver.processor.snapshot().release_count, 0)

        profile = driver.processor.consume_calibration_result()
        self.assertIsNotNone(profile)
        assert profile is not None
        self.assertTrue(profile.measured)
        self.assertGreater(profile.depth_min_ratio, 0.45)
        self.assertLess(profile.depth_min_ratio, 0.75)
        # Ranges are frame fractions, not hand widths.
        self.assertLess(profile.vertical_low, -0.05)
        self.assertGreater(profile.vertical_high, 0.05)
        self.assertLess(profile.lateral_left, -0.08)
        self.assertGreater(profile.lateral_right, 0.08)
        self.assertIsNone(driver.processor.consume_calibration_result())

    def test_calibration_profile_applies_to_later_pulls(self) -> None:
        driver = Driver(
            profile=CalibrationProfile(
                depth_min_ratio=0.60,
                vertical_low=-0.30,
                vertical_high=0.30,
                lateral_left=-0.35,
                lateral_right=0.35,
                measured=True,
            )
        )
        driver.grab(0.5, 0.5, 200)
        driver.push(160, count=24)
        snapshot = driver.processor.snapshot()
        self.assertGreater(snapshot.power, 0.35)
        driver.push(160, cx=0.6, count=24)
        self.assertLess(driver.processor.snapshot().steering_x, -0.05)
        self.assertGreater(driver.processor.snapshot().steering_x, -0.3)

    def test_start_calibration_during_pull_cancels_never_releases(self) -> None:
        driver = Driver()
        driver.grab()
        driver.push(120, count=12)
        events = driver.processor.start_calibration(driver.now)
        self.assertEqual([event.event for event in events], ["CANCEL"])
        self.assertEqual(events[0].reason, "calibration started")
        self.assertEqual(driver.processor.snapshot().phase, WAIT_FOR_OPEN_PALM)
        self.assertTrue(driver.processor.snapshot().calibrating)
        self.assertIsNone(driver.processor.consume_calibration_result())

    def test_open_palm_interrupts_calibration_without_shooting(self) -> None:
        driver = Driver(self._fast_config())
        driver.processor.start_calibration(driver.now)
        driver.grab()
        events = driver.open_hand(220, count=5)
        self.assertEqual([event.event for event in events], ["CANCEL"])
        self.assertEqual(events[0].reason, "calibration interrupted")
        self.assertEqual(driver.processor.snapshot().release_count, 0)
        self.assertFalse(driver.processor.snapshot().calibrating)
        self.assertIsNone(driver.processor.consume_calibration_result())


class LimitsTests(unittest.TestCase):
    def test_impossible_baseline_is_rejected_until_the_scale_is_sane(self) -> None:
        driver = driver_with(max_baseline_ratio=0.5)
        # 0.93 * 900 px is far beyond 0.5 * 480 px.
        driver.pose(FIST, palm_px=900, count=8)
        snapshot = driver.processor.snapshot()
        self.assertEqual(snapshot.phase, WAIT_FOR_OPEN_PALM)
        self.assertIn("out of range", snapshot.calibration_message)

        driver.grab(palm_px=200)
        self.assertEqual(driver.processor.snapshot().phase, PULLING)

    def test_degenerate_landmarks_fall_back_to_the_model_label(self) -> None:
        driver = Driver()
        driver.repeat(CLOSED_FIST, hand(span_px=160), 8)
        snapshot = driver.processor.snapshot()
        self.assertEqual(snapshot.phase, PULLING)
        self.assertEqual(snapshot.gesture, CLOSED_FIST)


if __name__ == "__main__":
    unittest.main()
