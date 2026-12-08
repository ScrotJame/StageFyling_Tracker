"""Regression tests for two_cupped detection, curl thresholds, and brief-dropout grace."""

import os
import unittest

from gesture_engine import GestureEngine, HandFeatures, NONE

GESTURES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gestures.yaml")


def _make_hand(curl_vals, up_map=None, palm=100.0):
    """Build a synthetic HandFeatures with exact per-finger curls without needing MediaPipe."""
    h = object.__new__(HandFeatures)
    h.pts = [(0.0, 0.0)] * 21
    h.palm = palm
    if up_map is None:
        up_map = {
            "thumb": False,
            "index": curl_vals["index"] < 0.30,
            "middle": curl_vals["middle"] < 0.30,
            "ring": curl_vals["ring"] < 0.30,
            "pinky": curl_vals["pinky"] < 0.30,
        }
    h.up = dict(up_map)
    h.n_up = sum(h.up[n] for n in ("index", "middle", "ring", "pinky"))
    h.finger_curl = dict(curl_vals)
    vals = list(curl_vals.values())
    h.curl = sum(vals) / 4.0
    h.curl_spread = max(vals) - min(vals)
    return h


def _uniform_hand(curl, spread=0.0):
    half = spread * 0.5
    return _make_hand({
        "index": max(0.0, min(1.0, curl - half)),
        "middle": curl,
        "ring": curl,
        "pinky": max(0.0, min(1.0, curl + half)),
    })


class TwoCuppedTests(unittest.TestCase):
    def setUp(self):
        self.engine = GestureEngine(GESTURES_PATH)

    def test_two_cupped_accepts_tight_cupped_curl_during_lift(self):
        """Both hands curled firmly (~0.75-0.82) while lifting should still match two_cupped."""
        left = _uniform_hand(0.76, spread=0.10)
        right = _uniform_hand(0.80, spread=0.10)
        pose = NONE
        for i in range(4):
            pose, _ = self.engine.update(
                i * 0.033, right.pts, right.palm, True,
                hands={"left": left, "right": right}, primary=right,
            )
        self.assertEqual(pose, "two_cupped")

    def test_two_cupped_tolerates_moderate_finger_spread_occlusion(self):
        """Self-occlusion when palms tilt upward can create ~0.58 spread between fingers."""
        left = _uniform_hand(0.50, spread=0.58)
        right = _uniform_hand(0.52, spread=0.55)
        pose = NONE
        for i in range(4):
            pose, _ = self.engine.update(
                i * 0.033, right.pts, right.palm, True,
                hands={"left": left, "right": right}, primary=right,
            )
        self.assertEqual(pose, "two_cupped")

    def test_two_cupped_survives_brief_single_hand_dropout(self):
        """A brief 3-frame loss of one hand (~100 ms) must not drop active two_cupped."""
        left = _uniform_hand(0.48)
        right = _uniform_hand(0.50)
        t = 0.0
        for _ in range(4):
            pose, _ = self.engine.update(
                t, right.pts, right.palm, True,
                hands={"left": left, "right": right}, primary=right,
            )
            t += 0.033
        self.assertEqual(pose, "two_cupped")

        # 3 frames (~100 ms) where left hand drops out (hands=None)
        for _ in range(3):
            pose, _ = self.engine.update(
                t, right.pts, right.palm, True,
                hands=None, primary=right,
            )
            t += 0.033
            self.assertEqual(pose, "two_cupped", "Brief single-hand drop should not kill two_cupped")

    def test_two_cupped_releases_cleanly_when_both_hands_open(self):
        """Intentionally opening both hands must release two_cupped promptly."""
        left = _uniform_hand(0.48)
        right = _uniform_hand(0.50)
        t = 0.0
        for _ in range(4):
            pose, _ = self.engine.update(
                t, right.pts, right.palm, True,
                hands={"left": left, "right": right}, primary=right,
            )
            t += 0.033
        self.assertEqual(pose, "two_cupped")

        open_h = _uniform_hand(0.08)
        for _ in range(15):  # ~0.5s
            pose, _ = self.engine.update(
                t, open_h.pts, open_h.palm, True,
                hands={"left": open_h, "right": open_h}, primary=open_h,
            )
            t += 0.033
        self.assertEqual(pose, "open")

    def test_single_hand_fist_still_works_for_fish_gather(self):
        """Widening two_cupped must not break single-hand fist detection."""
        fist = _uniform_hand(0.88)
        pose = NONE
        for i in range(4):
            pose, _ = self.engine.update(
                i * 0.033, fist.pts, fist.palm, True,
                hands=None, primary=fist,
            )
        self.assertEqual(pose, "fist")

    def test_hand_grace_buffer_holds_dropped_hand_then_expires(self):
        """HandGraceBuffer must hold a briefly lost hand within grace_sec and expire it afterward."""
        from tracker_mediapipe_hand import HandGraceBuffer

        buf = HandGraceBuffer(grace_sec=0.25)
        left_obj, right_obj = object(), object()

        eff, lost = buf.update(1.00, {"left": left_obj, "right": right_obj})
        self.assertEqual(eff, {"left": left_obj, "right": right_obj})
        self.assertEqual(lost, [])

        # Left drops for 0.12s (< 0.25s grace): kept in effective, NOT reported lost
        eff, lost = buf.update(1.12, {"right": right_obj})
        self.assertIn("left", eff)
        self.assertIn("right", eff)
        self.assertEqual(lost, [])

        # Left still missing at 1.30s (> 0.25s grace): evicted and reported lost
        eff, lost = buf.update(1.30, {"right": right_obj})
        self.assertNotIn("left", eff)
        self.assertIn("right", eff)
        self.assertEqual(lost, ["left"])


if __name__ == "__main__":
    unittest.main()
