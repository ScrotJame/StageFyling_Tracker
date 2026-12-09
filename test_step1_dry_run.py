"""Automated dry-run test suite for Step 1 (CueEngine, CueDirector UDP proxy, rehearsal schedules)."""

import os
import tempfile
import time
import unittest

from cue_engine import CueEngine

ROOT_CUES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "show_cues.yaml")


class TestConfigAndSpatial(unittest.TestCase):
    def test_loads_default_show_cues(self):
        eng = CueEngine(ROOT_CUES)
        self.assertEqual(eng.settings["stop_at_sec"], 59.75)
        self.assertEqual(eng.settings["default_pose"], "open")
        self.assertEqual([c.id for c in eng.cues], [
            "space_levitate_asteroids",
            "ocean_gather_or_orbit_fish",
            "ocean_fish_swipe_climax",
        ])
        self.assertFalse(eng.performer_tracked)

    def test_rejects_overlapping_pose_cues_and_out_of_window_fallback(self):
        bad_overlap = """
cues:
  - {id: a, type: pose, arm_window: [5.0, 10.0], hold_until: 20.0, accept_poses: [fist]}
  - {id: b, type: pose, arm_window: [18.0, 22.0], hold_until: 25.0, accept_poses: [v]}
"""
        bad_fb = """
cues:
  - id: e
    type: event
    window: [10.0, 20.0]
    accept_events: [swipe2]
    fallback: {at: 25.0, event: swipe2, dir: [1, 0, 0]}
"""
        for text in (bad_overlap, bad_fb):
            with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as f:
                f.write(text)
                p = f.name
            try:
                with self.assertRaises(ValueError):
                    CueEngine(p)
            finally:
                os.remove(p)

    def test_broken_hot_reload_keeps_previous_rules(self):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            with open(ROOT_CUES, encoding="utf-8") as src:
                f.write(src.read())
            p = f.name
        try:
            eng = CueEngine(p)
            time.sleep(0.02)
            with open(p, "w", encoding="utf-8") as f:
                f.write("cues: [unclosed")
            os.utime(p, (time.time() + 2.0, time.time() + 2.0))
            msg = eng.check_reload()
            self.assertIsNotNone(msg)
            self.assertIn("NOT reloaded", msg)
            self.assertEqual(len(eng.cues), 3)
        finally:
            os.remove(p)

    def test_spatial_gating_untracked_safe_zone_and_cue_zone(self):
        eng = CueEngine(ROOT_CUES)
        space_zone = eng.cues[0].zone
        self.assertEqual(eng.spatial_check(space_zone), "untracked")
        eng.on_tracked(True)
        eng.on_position(-0.90, 0.0, 0.0)
        self.assertEqual(eng.spatial_check(space_zone), "safe_zone")
        eng.on_position(0.78, 0.0, 0.0)  # inside global [-0.85, 0.85], outside space [-0.70, 0.70]
        self.assertEqual(eng.spatial_check(space_zone), "cue_zone")
        eng.on_position(0.0, 0.2, 0.0)
        self.assertIsNone(eng.spatial_check(space_zone))


if __name__ == "__main__":
    unittest.main(verbosity=2)
