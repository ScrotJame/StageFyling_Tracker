"""Automated dry-run test suite for Step 1 (CueEngine, CueDirector UDP proxy, rehearsal schedules)."""

import os
import tempfile
import threading
import time
import unittest

from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import ThreadingOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient

from cue_engine import CueEngine
from stage_osc import (ADDR_EVENT, ADDR_HAND_LEFT, ADDR_POSE6D, ADDR_POSE_NAME, ADDR_TIMECODE,
                       ADDR_TRACKED)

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


class TestCueStateMachines(unittest.TestCase):
    def setUp(self):
        self.eng = CueEngine(ROOT_CUES)

    def test_tc1_anti_false_positive_across_all_chapters(self):
        self.eng.on_tracked(True)
        self.eng.on_position(0.0, 0.0, 0.0)
        misfires = [
            (3.0, "pose", "two_cupped"),   # Space intro locked
            (9.0, "event", "swipe2"),      # Space blocks ocean swipe
            (22.5, "pose", "two_cupped"),  # Portal locked
            (22.5, "event", "swipe2"),     # Portal locked
            (26.5, "pose", "two_cupped"),  # Ocean intro locked
            (42.0, "pose", "two_cupped"),  # Ocean swipe window blocks space pose
            (55.0, "event", "swipe2"),     # Ocean outro locked
        ]
        for t, kind, name in misfires:
            self.eng.step(t)
            if kind == "pose":
                acts, blk = self.eng.on_pose(t, name)
            else:
                acts, blk = self.eng.on_event(t, name, 1.0, 0.0, 0.0)
            self.assertEqual(acts, [], f"unexpected output at t={t} for {name}")
            self.assertIsNotNone(blk, f"expected block notice at t={t} for {name}")

    def test_tc2_happy_path_latch_pose_upgrade_and_fallback_cancellation(self):
        self.eng.on_tracked(True)
        self.eng.on_position(0.0, 0.1, 0.0)
        self.eng.step(7.5)
        acts, blk = self.eng.on_pose(7.5, "two_cupped")
        self.assertIsNone(blk)
        self.assertEqual([(a.kind, a.name) for a in acts], [("pose", "two_cupped")])
        # Performer drops hand pose at 9.0s -> latch holds two_cupped; 11.0s fallback does NOT re-fire
        acts_drop, _ = self.eng.on_pose(9.0, "open")
        self.assertEqual(acts_drop, [])
        self.assertEqual(self.eng.step(11.5), [])
        self.assertEqual(self.eng.current_pose, "two_cupped")
        # Auto-release at 18.0s
        self.assertEqual([(a.kind, a.name) for a in self.eng.step(18.0)], [("pose", "open")])
        # Ocean pose cue: fist at 29.0s, upgraded to v at 34.0s, released at 38.0s
        self.eng.step(29.0)
        acts_f, _ = self.eng.on_pose(29.0, "fist")
        self.assertEqual([(a.kind, a.name) for a in acts_f], [("pose", "fist")])
        acts_v, _ = self.eng.on_pose(34.0, "v")
        self.assertEqual([(a.kind, a.name) for a in acts_v], [("pose", "v")])
        self.assertEqual(self.eng.step(32.5), [])
        self.assertEqual([(a.kind, a.name) for a in self.eng.step(38.0)], [("pose", "open")])
        # Ocean swipe: live hits at 40.0s and 46.0s cancel 44.0s fallback
        self.eng.step(40.0)
        acts_s1, blk1 = self.eng.on_event(40.0, "swipe2", 3.0, 4.0, 0.0)
        self.assertIsNone(blk1)
        self.assertAlmostEqual(acts_s1[0].direction[0], 0.6, places=5)
        self.assertAlmostEqual(acts_s1[0].direction[1], 0.8, places=5)
        self.assertEqual(self.eng.step(44.2), [])
        acts_s2, blk2 = self.eng.on_event(46.0, "swipe2", -1.0, 0.0, 0.0)
        self.assertIsNone(blk2)
        self.assertEqual(acts_s2[0].direction, (-1.0, 0.0, 0.0))

    def test_tc3_full_blackout_fallbacks_fire_when_untracked(self):
        # performer_tracked stays False for all 60s
        fired = []
        for step_i in range(0, 6000):
            t = step_i * 0.01
            for a in self.eng.step(t):
                fired.append((round(t, 2), a.kind, a.name, tuple(round(v, 3) for v in a.direction)))
        self.assertEqual(fired, [
            (0.0, "pose", "open", (0.0, 0.0, 0.0)),
            (11.0, "pose", "two_cupped", (0.0, 0.0, 0.0)),
            (18.0, "pose", "open", (0.0, 0.0, 0.0)),
            (32.0, "pose", "v", (0.0, 0.0, 0.0)),
            (38.0, "pose", "open", (0.0, 0.0, 0.0)),
            (44.0, "event", "swipe2", (0.8, 0.6, 0.0)),
        ])

    def test_tc4_cooldown_max_fires_and_wing_mute_zone(self):
        self.eng.on_tracked(True)
        self.eng.step(39.0)
        # Wing mute zone at x = -0.90
        self.eng.on_position(-0.90, 0.0, 0.0)
        acts, blk = self.eng.on_event(39.0, "swipe2", 1.0, 0.0, 0.0)
        self.assertEqual(acts, [])
        self.assertEqual(blk.reason, "safe_zone")
        # Move center stage, rapid bursts test 2.5s cooldown and max_fires=3
        self.eng.on_position(0.0, 0.0, 0.0)
        a1, b1 = self.eng.on_event(40.0, "swipe2", 1.0, 0.0, 0.0)
        self.assertEqual(len(a1), 1)
        for t_spam in (40.5, 41.2, 42.0):
            a_s, b_s = self.eng.on_event(t_spam, "swipe2", 1.0, 0.0, 0.0)
            self.assertEqual(a_s, [])
            self.assertEqual(b_s.reason, "cooldown")
        a2, _ = self.eng.on_event(43.0, "swipe2", 1.0, 0.0, 0.0)
        a3, _ = self.eng.on_event(46.0, "swipe2", 1.0, 0.0, 0.0)
        self.assertEqual(len(a2), 1)
        self.assertEqual(len(a3), 1)
        a4, b4 = self.eng.on_event(49.0, "swipe2", 1.0, 0.0, 0.0)
        self.assertEqual(a4, [])
        self.assertEqual(b4.reason, "max_fires")

    def test_tc5_manual_override_holds_5s_past_hold_until_and_rewind_resets(self):
        # Untracked at t=20.0s (Portal): manual override cue 1 (space_levitate_asteroids, hold_until=18.0)
        self.eng.step(20.0)
        acts = self.eng.manual_trigger(20.0, 1)
        self.assertEqual([(a.kind, a.name) for a in acts], [("pose", "two_cupped")])
        # Must NOT immediately drop back to open at 21.0s; releases at 25.0s (20.0 + 5.0)
        self.assertEqual(self.eng.step(21.0), [])
        self.assertEqual(self.eng.current_pose, "two_cupped")
        self.assertEqual([(a.kind, a.name) for a in self.eng.step(25.0)], [("pose", "open")])
        # Manual override cue 3 at t=25.5s (LOCKED & untracked) fires swipe2 immediately
        acts_e = self.eng.manual_trigger(25.5, 3)
        self.assertEqual([(a.kind, a.name) for a in acts_e], [("event", "swipe2")])
        # External timecode backwards jump (25.0s -> 0.5s) resets cues and releases any active pose
        self.eng.manual_trigger(26.0, 1)
        rewind_acts = self.eng.step(0.5)
        self.assertEqual([(a.kind, a.name) for a in rewind_acts], [("pose", "open")])
        # Cue 1 fallback can fire again at 11.0s on the new loop
        self.assertEqual([(a.kind, a.name) for a in self.eng.step(11.0)], [("pose", "two_cupped")])


class TestCueDirectorUdpProxy(unittest.TestCase):
    def test_udp_passthrough_gating_malformed_event_and_59_75_clamp(self):
        from cue_director import CueDirectorApp

        received = []
        lock = threading.Lock()

        def on_msg(addr, *args):
            with lock:
                received.append((addr, args))

        disp = Dispatcher()
        disp.set_default_handler(on_msg)
        unity_srv = ThreadingOSCUDPServer(("127.0.0.1", 0), disp)
        unity_port = unity_srv.server_address[1]
        t_srv = threading.Thread(target=unity_srv.serve_forever, daemon=True)
        t_srv.start()

        app = CueDirectorApp(ROOT_CUES, listen_port=0, unity_port=unity_port, clock="internal", loop=False, quiet=True)
        app.start_server()
        in_port = app.listen_port
        raw = SimpleUDPClient("127.0.0.1", in_port)
        try:
            t0 = 1000.0
            app.reset_clock(t0, start_sec=0.0)
            app.tick(t0)  # t = 0.0s
            raw.send_message(ADDR_TRACKED, 1)
            raw.send_message(ADDR_POSE6D, [0.1, 0.2, 0.0, -90.0, 180.0, 0.0])
            raw.send_message(ADDR_HAND_LEFT, [1, -0.1, 0.2, 0.0, 0.45])
            raw.send_message(ADDR_EVENT, ["swipe2", 1.0, 0.0, 0.0])  # blocked at t=0.0s
            raw.send_message(ADDR_EVENT, ["swipe2"])                 # malformed short args: must not crash
            time.sleep(0.05)

            # Advance clock to t = 40.0s (inside ocean_fish_swipe_climax)
            app.tick(t0 + 40.0)
            raw.send_message(ADDR_EVENT, ["swipe2", 0.0, 1.0, 0.0])  # allowed at t=40.0s
            time.sleep(0.05)

            # Advance past 60s in --once mode -> timecode must clamp at 59.75s and stop
            still_running = app.tick(t0 + 61.0)
            self.assertFalse(still_running)
            time.sleep(0.05)
        finally:
            raw._sock.close()
            app.stop_server()
            unity_srv.shutdown()
            unity_srv.server_close()

        addrs = [a for a, _ in received]
        self.assertIn(ADDR_POSE6D, addrs)
        self.assertIn(ADDR_HAND_LEFT, addrs)
        events = [args for a, args in received if a == ADDR_EVENT]
        self.assertEqual(len([e for e in events if e[1:] == (0.0, 1.0, 0.0)]), 1)
        tcs = [args[0] for a, args in received if a == ADDR_TIMECODE]
        self.assertTrue(tcs and max(tcs) <= 59.75 + 1e-6)


class TestDryRunRehearsalScenarios(unittest.TestCase):
    def test_happy_and_blackout_rehearsal_schedules_through_cue_engine(self):
        from dry_run_rehearsal import rehearsal_frame

        # 1. Happy scenario: live triggers hit all 3 cues, noisy misfires get blocked
        eng_happy = CueEngine(ROOT_CUES)
        happy_out = []
        last_sent_pose = None
        prev_t = -0.01
        for i in range(0, 6000):
            t = i * 0.01
            tracked, (x, y, z), pose, due_events = rehearsal_frame("happy", t, prev_t)
            prev_t = t
            eng_happy.on_tracked(tracked)
            eng_happy.on_position(x, y, z)
            happy_out.extend((t, a.kind, a.name, a.reason) for a in eng_happy.step(t))
            if pose != last_sent_pose:
                acts, _ = eng_happy.on_pose(t, pose)
                happy_out.extend((t, a.kind, a.name, a.reason) for a in acts)
                last_sent_pose = pose
            for ev in due_events:
                acts, _ = eng_happy.on_event(t, *ev)
                happy_out.extend((t, a.kind, a.name, a.reason) for a in acts)

        reasons = [r for _, _, _, r in happy_out]
        self.assertTrue(any(r.startswith("live:space_levitate_asteroids") for r in reasons))
        self.assertTrue(any(r.startswith("live:ocean_gather_or_orbit_fish") for r in reasons))
        self.assertEqual(len([1 for _, k, n, r in happy_out if k == "event" and n == "swipe2"]), 2)
        self.assertFalse(any(r.startswith("fallback:") for r in reasons))
        self.assertGreaterEqual(len(eng_happy.blocked_log), 4)

        # 2. Blackout scenario: all 3 fallbacks rescue the show
        eng_blk = CueEngine(ROOT_CUES)
        blk_reasons = []
        prev_t = -0.01
        for i in range(0, 6000):
            t = i * 0.01
            tracked, (x, y, z), pose, _ = rehearsal_frame("blackout", t, prev_t)
            prev_t = t
            eng_blk.on_tracked(tracked)
            eng_blk.on_position(x, y, z)
            blk_reasons.extend(a.reason for a in eng_blk.step(t))
        self.assertEqual([r for r in blk_reasons if r.startswith("fallback:")], [
            "fallback:space_levitate_asteroids",
            "fallback:ocean_gather_or_orbit_fish",
            "fallback:ocean_fish_swipe_climax",
        ])


class TestFinalReviewRegressions(unittest.TestCase):
    def test_event_cue_fallback_at_window_end_fires(self):
        cfg = """
cues:
  - id: end_fb
    type: event
    window: [10.0, 20.0]
    accept_events: [swipe2]
    fallback: {at: 20.0, event: swipe2, dir: [1, 0, 0]}
"""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            f.write(cfg)
            p = f.name
        try:
            eng = CueEngine(p)
            eng.step(10.0)
            eng.step(19.5)
            acts = eng.step(20.0)
            self.assertEqual([(a.kind, a.name, a.reason) for a in acts], [("event", "swipe2", "fallback:end_fb")])
            self.assertEqual(eng.step(20.5), [])
        finally:
            os.remove(p)

    def test_nan_and_inf_rejected_in_spatial_direction_and_udp(self):
        import math
        from cue_engine import normalize_dir
        from cue_director import CueDirectorApp

        eng = CueEngine(ROOT_CUES)
        eng.on_tracked(True)
        eng.on_position(float("nan"), 0.0, 0.0)
        self.assertEqual(eng.spatial_check(), "safe_zone")
        self.assertEqual(normalize_dir(float("nan"), 1.0, 0.0), (0.0, 0.0, 0.0))
        ux, uy, uz = normalize_dir(1e200, 1e200, 0.0)
        self.assertTrue(all(math.isfinite(v) for v in (ux, uy, uz)))
        self.assertAlmostEqual(math.hypot(ux, uy, uz), 1.0, places=5)

        received = []
        lock = threading.Lock()

        def on_msg(addr, *args):
            with lock:
                received.append((addr, args))

        disp = Dispatcher()
        disp.set_default_handler(on_msg)
        unity_srv = ThreadingOSCUDPServer(("127.0.0.1", 0), disp)
        unity_port = unity_srv.server_address[1]
        threading.Thread(target=unity_srv.serve_forever, daemon=True).start()

        app = CueDirectorApp(ROOT_CUES, listen_port=0, unity_port=unity_port, clock="external", loop=False, quiet=True)
        app.start_server()
        raw = SimpleUDPClient("127.0.0.1", app.listen_port)
        try:
            raw.send_message(ADDR_TIMECODE, [float("nan"), "00:00:00:00"])
            raw.send_message(ADDR_TRACKED, float("nan"))
            raw.send_message(ADDR_HAND_LEFT, [float("nan"), 0.0, 0.0, 0.0, 0.0])
            raw.send_message(ADDR_EVENT, ["swipe2", float("nan"), float("inf"), 0.0])
            time.sleep(0.05)
            self.assertTrue(math.isfinite(app.current_t))
            self.assertEqual(app.current_t, 0.0)
        finally:
            raw._sock.close()
            app.stop_server()
            unity_srv.shutdown()
            unity_srv.server_close()

    def test_external_clock_once_clamps_and_ignores_post_finish_packets(self):
        from cue_director import CueDirectorApp

        received = []
        lock = threading.Lock()

        def on_msg(addr, *args):
            with lock:
                received.append((addr, args))

        disp = Dispatcher()
        disp.set_default_handler(on_msg)
        unity_srv = ThreadingOSCUDPServer(("127.0.0.1", 0), disp)
        unity_port = unity_srv.server_address[1]
        threading.Thread(target=unity_srv.serve_forever, daemon=True).start()

        app = CueDirectorApp(ROOT_CUES, listen_port=0, unity_port=unity_port, clock="external", loop=False, quiet=True)
        app.start_server()
        raw = SimpleUDPClient("127.0.0.1", app.listen_port)
        try:
            raw.send_message(ADDR_TIMECODE, [59.80, "00:00:59:24"])  # triggers finish & clamps to 59.75
            raw.send_message(ADDR_TIMECODE, [59.90, "00:00:59:27"])  # post-finish -> must be ignored
            raw.send_message(ADDR_TIMECODE, [0.10, "00:00:00:03"])   # external loop wrap -> must be ignored
            time.sleep(0.05)
            self.assertTrue(app.finished)
            self.assertAlmostEqual(app.current_t, 59.75, places=4)
        finally:
            raw._sock.close()
            app.stop_server()
            unity_srv.shutdown()
            unity_srv.server_close()

        tcs = [args[0] for a, args in received if a == ADDR_TIMECODE]
        self.assertEqual(len(tcs), 1)
        self.assertAlmostEqual(tcs[0], 59.75, places=4)

    def test_valid_hot_reload_resyncs_last_pose_and_tracked_keepalive_forwards(self):
        from cue_director import CueDirectorApp

        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            with open(ROOT_CUES, encoding="utf-8") as src:
                f.write(src.read())
            tmp_cues = f.name

        received = []
        lock = threading.Lock()

        def on_msg(addr, *args):
            with lock:
                received.append((addr, args))

        disp = Dispatcher()
        disp.set_default_handler(on_msg)
        unity_srv = ThreadingOSCUDPServer(("127.0.0.1", 0), disp)
        unity_port = unity_srv.server_address[1]
        threading.Thread(target=unity_srv.serve_forever, daemon=True).start()

        app = CueDirectorApp(tmp_cues, listen_port=0, unity_port=unity_port, clock="internal", loop=False, quiet=True)
        app.start_server()
        raw = SimpleUDPClient("127.0.0.1", app.listen_port)
        try:
            t0 = 2000.0
            app.reset_clock(t0, start_sec=0.0)
            raw.send_message(ADDR_TRACKED, 1)
            time.sleep(0.03)
            # Trigger Space fallback -> Unity receives "two_cupped"
            app.tick(t0 + 11.2)
            time.sleep(0.03)
            # Touch YAML to trigger valid hot-reload at next 1s keep-alive boundary
            os.utime(tmp_cues, (time.time() + 5.0, time.time() + 5.0))
            app.tick(t0 + 12.5)
            # Send tracked=1 keep-alive from upstream after keep_alive boundary
            raw.send_message(ADDR_TRACKED, 1)
            # Advance to trigger two_cupped fallback immediately after reload (without waiting 1s keep-alive!)
            app.tick(t0 + 12.6)
            time.sleep(0.05)
        finally:
            raw._sock.close()
            app.stop_server()
            unity_srv.shutdown()
            unity_srv.server_close()
            os.remove(tmp_cues)

        poses = [args[0] for a, args in received if a == ADDR_POSE_NAME]
        tracked_pkts = [args[0] for a, args in received if a == ADDR_TRACKED]
        self.assertGreaterEqual(poses.count("two_cupped"), 2, f"expected two_cupped re-emitted after reload, got {poses}")
        self.assertGreaterEqual(len(tracked_pkts), 2, f"expected tracked keep-alive forwarded, got {tracked_pkts}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
