"""Tests for body_engine: body features, pose rules, swipe/hold events, YAML reload."""

import os
import shutil
import tempfile
import unittest

from body_engine import NONE, BodyEngine, measure

HERE = os.path.dirname(os.path.abspath(__file__))
YAML_PATH = os.path.join(HERE, "body_gestures.yaml")
FPS = 60.0


def body(S=100.0, cx=320.0, cy=200.0, lw=None, rw=None):
    """Five Pose points (pixels, image y down) of a performer facing the camera.
    Wrist offsets are (right, up) in shoulder widths from the mid-shoulder point. The person's
    LEFT side appears on the image RIGHT (camera faces the performer, image not mirrored)."""
    def pt(off):
        return None if off is None else (cx + off[0] * S, cy - off[1] * S)
    return {"nose": (cx, cy - 0.8 * S), "left_shoulder": (cx + 0.5 * S, cy),
            "right_shoulder": (cx - 0.5 * S, cy), "left_wrist": pt(lw), "right_wrist": pt(rw)}


V = dict(lw=(1.1, 1.6), rw=(-1.1, 1.6))         # both hands above the head, apart
OPEN = dict(lw=(2.0, 0.0), rw=(-2.0, 0.0))      # arms spread at shoulder height
CUPPED = dict(lw=(0.2, -1.0), rw=(-0.2, -1.0))  # wrists together in front of the belly
REST = dict(lw=(0.6, -2.2), rw=(-0.6, -2.2))    # arms hanging


def settle(engine, pts, t0=0.0, frames=5):
    pose = None
    for i in range(frames):
        pose, _, _ = engine.update(t0 + i / FPS, pts)
    return pose


class MeasureTests(unittest.TestCase):
    def test_features(self):
        f = measure(body(**CUPPED))
        self.assertAlmostEqual(f["S"], 100.0)
        self.assertAlmostEqual(f["wrist_gap"], 0.4)
        self.assertAlmostEqual(f["spread"], 0.4)
        self.assertAlmostEqual(f["left_height"], -1.0)
        self.assertAlmostEqual(f["right_height"], -1.0)
        self.assertFalse(f["left_above_head"])
        self.assertTrue(measure(body(**V))["right_above_head"])

    def test_missing_wrist_gives_none(self):
        f = measure(body(lw=(0.2, -1.0), rw=None))
        self.assertIsNone(f["wrist_gap"])
        self.assertIsNone(f["right_height"])
        self.assertAlmostEqual(f["left_height"], -1.0)

    def test_missing_shoulders_gives_all_none(self):
        pts = body(**CUPPED)
        pts["left_shoulder"] = None
        f = measure(pts)
        self.assertIsNone(f["S"])
        self.assertIsNone(f["wrist_gap"])


class PoseTests(unittest.TestCase):
    def setUp(self):
        self.engine = BodyEngine(YAML_PATH)

    def test_each_pose(self):
        for pts, want in ((V, "v"), (OPEN, "open"), (CUPPED, "two_cupped"), (REST, NONE)):
            self.engine.reset()
            self.assertEqual(settle(self.engine, body(**pts)), want, want)

    def test_scale_invariant(self):
        for S in (40.0, 120.0):
            for pts, want in ((V, "v"), (OPEN, "open"), (CUPPED, "two_cupped"), (REST, NONE)):
                self.engine.reset()
                self.assertEqual(settle(self.engine, body(S=S, **pts)), want, f"{want} at S={S}")

    def test_body_lost_gives_none(self):
        settle(self.engine, body(**V))
        pts = body(**V)
        pts["left_shoulder"] = pts["right_shoulder"] = None
        self.assertEqual(settle(self.engine, pts, t0=1.0), NONE)

    def test_debounce(self):
        settle(self.engine, body(**REST))
        pose = None
        for i in range(2):  # debounce_frames = 3
            pose, _, _ = self.engine.update(1.0 + i / FPS, body(**V))
        self.assertEqual(pose, NONE)
        pose, _, _ = self.engine.update(1.0 + 2 / FPS, body(**V))
        self.assertEqual(pose, "v")


class SwipeTests(unittest.TestCase):
    def setUp(self):
        self.engine = BodyEngine(YAML_PATH)

    def run_frames(self, frames):
        events = []
        for i, pts in enumerate(frames):
            _, ev, _ = self.engine.update(i / FPS, pts)
            events.extend(ev)
        return events

    def test_arm_sweep_fires_with_direction(self):
        # right wrist sweeps 2 shoulder widths towards image +x in 0.2 s
        frames = [body(lw=REST["lw"], rw=(-1.5 + 2.0 * i / 12, -0.5)) for i in range(13)]
        events = self.run_frames(frames)
        self.assertEqual([e[0] for e in events], ["swipe2"])
        self.assertGreater(events[0][1], 0.9)  # dx (wall frame, default to_wall keeps x)

    def test_whole_body_translation_does_not_fire(self):
        frames = [body(cx=200.0 + 200.0 * i / 12, **REST) for i in range(13)]
        self.assertEqual(self.run_frames(frames), [])

    def test_to_wall_mirrors_direction(self):
        frames = [body(lw=REST["lw"], rw=(-1.5 + 2.0 * i / 12, -0.5)) for i in range(13)]
        events = []
        for i, pts in enumerate(frames):
            _, ev, _ = self.engine.update(i / FPS, pts, to_wall=lambda u, v: (-u, -v))
            events.extend(ev)
        self.assertLess(events[0][1], -0.9)


class GapTests(unittest.TestCase):
    """Stale detector / hold state after a frame gap (camera outage) must not fire cues."""

    def test_swipe_not_fired_across_gap(self):
        engine = BodyEngine(YAML_PATH)
        events = []
        for i in range(5):
            _, ev, _ = engine.update(i / FPS, body(lw=REST["lw"], rw=(-1.5, -0.5)))
            events += ev
        # 1 s later the arm is 2 shoulder widths away: a swipe distance, but not within the window
        _, ev, _ = engine.update(1.0 + 4 / FPS, body(lw=REST["lw"], rw=(0.5, -0.5)))
        events += ev
        self.assertEqual(events, [])

    def test_hold_not_fired_on_first_frame_after_gap(self):
        fd, path = tempfile.mkstemp(suffix=".yaml")
        os.close(fd)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("poses:\n  v: {when: {left_above_head: true, right_above_head: true}}\n"
                        "events:\n  v_hold: {type: hold, pose: v, seconds: 2.0}\n")
            engine = BodyEngine(path)
            names = []
            for i in range(60):  # 1 s holding "v", hold not yet due
                _, ev, _ = engine.update(i / FPS, body(**V))
                names += [e[0] for e in ev]
            _, ev, _ = engine.update(1.0 + 3.0, body(**V))  # camera was gone for 3 s
            names += [e[0] for e in ev]
            self.assertEqual(names, [])
        finally:
            os.remove(path)


class YamlTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "body.yaml")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)

    def test_hold_event_fires_once(self):
        self.write("poses:\n  v: {when: {left_above_head: true, right_above_head: true}}\n"
                   "events:\n  v_hold: {type: hold, pose: v, seconds: 0.5}\n")
        engine = BodyEngine(self.path)
        names = []
        for i in range(90):  # 1.5 s holding "v"
            _, ev, _ = engine.update(i / FPS, body(**V))
            names += [e[0] for e in ev]
        self.assertEqual(names, ["v_hold"])

    def test_bad_yaml_keeps_rules(self):
        shutil.copy(YAML_PATH, self.path)
        engine = BodyEngine(self.path)
        self.write("poses: [broken")
        st = os.stat(self.path)
        os.utime(self.path, (st.st_atime, st.st_mtime + 10))
        msg = engine.check_reload()
        self.assertIn("NOT reloaded", msg)
        self.assertEqual(settle(engine, body(**V)), "v")

    def test_unknown_feature_rejected(self):
        self.write("poses:\n  bad: {when: {elbow: {min: 1}}}\n")
        with self.assertRaises(ValueError):
            BodyEngine(self.path)

    def test_reserved_name_rejected(self):
        self.write("poses:\n  none: {when: {spread: {min: 1}}}\n")
        with self.assertRaises(ValueError):
            BodyEngine(self.path)


if __name__ == "__main__":
    unittest.main()
