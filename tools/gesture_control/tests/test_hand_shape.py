from __future__ import annotations

import unittest

from config import CLOSED_FIST, OPEN_PALM, PARTIAL_HAND, GestureConfig
from hand_shape import classify_shape, fuse_with_model

from tests.helpers import FIST, OPEN, PARTIAL, real_hand


def classify(pose: str, palm_px: float = 200.0):
    return classify_shape(real_hand(pose, palm_px=palm_px), 640, 480)


class ClassifierTests(unittest.TestCase):
    def test_open_pose_is_open_palm(self) -> None:
        shape = classify(OPEN)
        self.assertEqual(shape.shape, OPEN_PALM)
        self.assertGreater(shape.confidence, 0.75)
        self.assertEqual(shape.extended, 4)

    def test_fist_pose_is_closed_fist(self) -> None:
        shape = classify(FIST)
        self.assertEqual(shape.shape, CLOSED_FIST)
        self.assertGreater(shape.confidence, 0.6)
        self.assertEqual(shape.extended, 0)

    def test_two_extended_fingers_are_partial(self) -> None:
        shape = classify(PARTIAL)
        self.assertEqual(shape.shape, PARTIAL_HAND)
        self.assertEqual(shape.extended, 2)

    def test_partial_pose_does_not_become_open_when_the_model_insists(self) -> None:
        shape = classify(PARTIAL)
        gesture, confidence = fuse_with_model(OPEN_PALM, 0.99, shape)
        self.assertEqual(gesture, PARTIAL_HAND)
        self.assertGreater(confidence, 0.5)

    def test_collapsed_landmarks_are_ambiguous_not_a_fist(self) -> None:
        from tests.helpers import hand

        shape = classify_shape(hand(span_px=160), 640, 480)
        self.assertIsNone(shape.shape)
        self.assertLess(shape.confidence, 0.55)

    def test_classification_is_scale_invariant(self) -> None:
        small = classify(OPEN, palm_px=90)
        large = classify(OPEN, palm_px=320)
        self.assertEqual(small.shape, OPEN_PALM)
        self.assertEqual(large.shape, OPEN_PALM)

    def test_mirrored_hand_still_classifies(self) -> None:
        points = real_hand(OPEN, palm_px=200)
        mirrored = [
            type(point)(x=1.0 - point.x, y=point.y) for point in points
        ]
        shape = classify_shape(mirrored, 640, 480)
        self.assertEqual(shape.shape, OPEN_PALM)


class FusionTests(unittest.TestCase):
    def test_confident_geometry_overrides_a_missing_label(self) -> None:
        shape = classify(FIST)
        gesture, confidence = fuse_with_model(None, None, shape)
        self.assertEqual(gesture, CLOSED_FIST)
        self.assertGreater(confidence, 0.6)

    def test_matching_model_and_geometry_keep_the_higher_score(self) -> None:
        shape = classify(OPEN)
        gesture, confidence = fuse_with_model(OPEN_PALM, 0.97, shape)
        self.assertEqual(gesture, OPEN_PALM)
        self.assertAlmostEqual(confidence, 0.97)

    def test_ambiguous_geometry_uses_the_model_label(self) -> None:
        shape = classify_shape(None, 640, 480)
        gesture, confidence = fuse_with_model(CLOSED_FIST, 0.9, shape)
        self.assertEqual(gesture, CLOSED_FIST)
        self.assertAlmostEqual(confidence, 0.9)

    def test_unknown_model_labels_never_become_a_target_gesture(self) -> None:
        shape = classify_shape(None, 640, 480)
        gesture, _ = fuse_with_model("Thumb_Up", 0.95, shape)
        self.assertIsNone(gesture)

    def test_moderate_geometry_yields_to_a_very_confident_model_label(self) -> None:
        config = GestureConfig()
        weak = type(classify(FIST))(
            shape=CLOSED_FIST, confidence=0.60, extended=0
        )
        gesture, _ = fuse_with_model(OPEN_PALM, 0.99, weak, config)
        self.assertEqual(gesture, OPEN_PALM)

    def test_confident_geometry_beats_a_confident_model_label(self) -> None:
        strong = classify(FIST)
        gesture, _ = fuse_with_model(OPEN_PALM, 0.99, strong)
        self.assertEqual(gesture, CLOSED_FIST)


if __name__ == "__main__":
    unittest.main()
