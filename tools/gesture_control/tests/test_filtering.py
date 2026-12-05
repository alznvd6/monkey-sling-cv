from __future__ import annotations

import unittest

from filtering import OneEuroFilter, ema


class OneEuroTests(unittest.TestCase):
    def test_first_sample_passes_through(self) -> None:
        filt = OneEuroFilter()
        self.assertEqual(filt(0.42, 1.0), 0.42)
        self.assertTrue(filt.initialised)

    def test_second_sample_is_smoothed_at_the_real_frame_interval(self) -> None:
        filt = OneEuroFilter(min_cutoff=1.0, beta=0.0, derivative_cutoff=1.0)
        filt(0.0, 100.0)
        # A jump one frame after (re)initialisation must still be filtered; a
        # zeroed clock would treat the gap as 100 s and pass 0.998 through.
        second = filt(1.0, 100.0 + 1 / 30)
        self.assertLess(second, 0.9)
        self.assertGreater(second, 0.0)

    def test_constant_signal_does_not_drift(self) -> None:
        filt = OneEuroFilter(min_cutoff=2.0, beta=0.01)
        for index in range(60):
            value = filt(0.5, index / 30)
        self.assertAlmostEqual(value, 0.5, places=6)

    def test_step_response_converges_quickly(self) -> None:
        filt = OneEuroFilter(min_cutoff=2.5, beta=0.02)
        filt(0.0, 0.0)
        now = 0.0
        for _ in range(12):
            now += 1 / 30
            value = filt(0.2, now)
        self.assertGreater(value, 0.19)

    def test_output_is_monotone_toward_a_moving_target(self) -> None:
        filt = OneEuroFilter(min_cutoff=2.5, beta=0.02)
        filt(0.0, 0.0)
        values = []
        now = 0.0
        for _ in range(10):
            now += 1 / 30
            values.append(filt(1.0, now))
        for first, second in zip(values, values[1:]):
            self.assertGreaterEqual(second, first)
        self.assertGreater(values[-1], values[0])

    def test_small_jitter_is_suppressed(self) -> None:
        filt = OneEuroFilter(min_cutoff=2.5, beta=0.02)
        now = 0.0
        filt(0.5, now)
        worst = 0.0
        for index in range(60):
            now += 1 / 30
            target = 0.5 + (0.002 if index % 2 else -0.002)
            worst = max(worst, abs(filt(target, now) - 0.5))
        self.assertLess(worst, 0.0025)

    def test_reset_forgets_history(self) -> None:
        filt = OneEuroFilter()
        filt(1.0, 0.0)
        filt(1.0, 1 / 30)
        filt.reset()
        self.assertFalse(filt.initialised)
        self.assertEqual(filt(0.25, 2.0), 0.25)

    def test_non_finite_input_is_ignored(self) -> None:
        filt = OneEuroFilter()
        filt(0.3, 0.0)
        self.assertAlmostEqual(filt(float("nan"), 1 / 30), 0.3)

    def test_ema_is_clamped(self) -> None:
        self.assertAlmostEqual(ema(0.0, 1.0, 0.5), 0.5)
        self.assertAlmostEqual(ema(0.0, 1.0, 5.0), 1.0)
        self.assertAlmostEqual(ema(0.0, 1.0, -1.0), 0.0)


if __name__ == "__main__":
    unittest.main()
