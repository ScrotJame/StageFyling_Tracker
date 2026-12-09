# Step 1 Dry-Run CueDirector Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the `CueDirector` OSC gatekeeper proxy (`:9001 -> :9000`), declarative 60-second `show_cues.yaml` schedule, automated test suite, and live 60-second rehearsal sender to verify timecode-gated show control with Unity's `TL_Show_60s` before introducing cameras or projectors.

**Architecture:** Split pure show-control logic (`cue_engine.py`, deterministic state machines for `PoseCue` and `EventCue` plus YAML hot-reload and 3D spatial gating) from runtime UDP/clock/keyboard I/O (`cue_director.py`). Raw trackers or `dry_run_rehearsal.py` send standard `stage_osc.py` messages to UDP port `9001`; `cue_director.py` passes continuous motion packets straight through to Unity on UDP port `9000`, drives `/show/timecode` at `30 Hz` (clamped at `59.75s` in single-run mode), and gates or synthesizes `/stage/pose` and `/stage/event` according to `show_cues.yaml`.

**Tech Stack:** Python 3.11 (`.venv.3.11`), `python-osc>=1.8`, `PyYAML>=6.0`, Python standard library (`unittest`, `threading`, `time`, `math`, `dataclasses`, `msvcrt` on Windows).

**Spec:** `docs/superpowers/specs/2026-12-09-step1-dry-run-spec.md`

## Global Constraints

- Zero C# modifications on the Unity side (`OscPerformerReceiver.cs`, `ShowTimecodeSync.cs`, `ShowSceneState.cs` stay untouched on UDP `127.0.0.1:9000`).
- Preserve existing `stage_osc.py` default port (`9000`) and packet formats for backward compatibility with Level 1 scripts.
- Use only Python standard library plus `python-osc` and `PyYAML` already listed in `requirements.txt` (use `.\.venv.3.11\Scripts\python.exe` to run scripts and `unittest`).
- In single-run mode (`--once`), never emit `/show/timecode` above `stop_at_sec` (`59.75` seconds) so Unity's `Repeat(tc + age, 60s)` never wraps back to `0.0s` Space at the end of Ocean.
- Motion packets (`/stage/performer/pos`, `/stage/performer/pose6d`, `/stage/performer/tracked`, `/stage/hand/left`, `/stage/hand/right`) always pass through unimpeded at full rate even when all cues are `LOCKED`.

## Review Focus

1. **Invalid hot-reloaded `show_cues.yaml` mid-show** (syntax error, overlapping `PoseCue` `[t_arm, hold_until]`, or `fallback.at` outside `EventCue.window`): `CueEngine.check_reload()` returns an error message and keeps the previous valid rules and active cue states intact without crashing.
2. **Non-unit or zero direction vectors on `/stage/event` and malformed incoming OSC args**: `EventCue` fallback directions (e.g. `[0.8, 0.6, 0.0]`) are normalized to unit length (or `(0.0, 0.0, 0.0)` if zero), and UDP `/stage/event` handlers ignore or zero-fill truncated direction lists without raising exceptions.
3. **External timecode backwards jump (`t` drops by `> 1.0s` when Unity/QLab restarts)**: `CueEngine.step(t)` detects the rewind, automatically resets all cues back to `LOCKED` (`fire_count = 0`), and emits `/stage/pose <default_pose>` if a previous pose was held.
4. **Operator manual override (`1..9`) triggered for a `PoseCue` after its scheduled `hold_until` has already passed** (e.g., pressing key `1` at `t = 42.0s` when `hold_until` was `18.0s`): the manual pose must hold until `max(cue.hold_until, t + 5.0)` instead of being immediately released to `default_pose` on the next `step(t)`.
5. **Startup untracked state before any `/stage/performer/tracked` packet arrives**: when `require_tracked: true`, `performer_tracked` defaults to `False` so stray live gestures are blocked (`"untracked"`), while scheduled `Fallback` and `Manual Override` still fire unconditionally.

---

### File Map

- Create: `show_cues.yaml` — 60-second cue configuration aligned to Unity's `TL_Show_60s` (`Space 0–20s`, `Portal 20–25s`, `Ocean 25–60s`).
- Create: `cue_engine.py` — Pure `CueEngine`, `PoseCue`, `EventCue`, `OutAction`, `BlockedNotice`, YAML validator & hot-reloader.
- Create: `cue_director.py` — UDP OSC proxy (`:9001 -> :9000`), `30 Hz` internal/external timecode clock, `1.0s` keep-alive, `msvcrt` operator hotkeys, console HUD.
- Create: `dry_run_rehearsal.py` — 60-second synthetic performer & gesture scenario generator (`happy`, `blackout`, `manual`) targeting `:9001`.
- Create: `test_step1_dry_run.py` — `unittest` suite covering YAML validation, TC1–TC5, all 5 Review Focus failure modes, UDP loopback proxy, and rehearsal scenario integration.
- Modify: `README.md` — Add Step 1 Dry-Run & `CueDirector` usage instructions and Unity `F2` checklist.

---

### Task 1: `show_cues.yaml`, Config Validation, Hot-Reload & Spatial Gating in `cue_engine.py`

**Files:**
- Create: `show_cues.yaml`
- Create: `cue_engine.py`
- Create: `test_step1_dry_run.py`

**Interfaces:**
- Consumes: `PyYAML` (`yaml.safe_load`)
- Produces in `cue_engine.py`:
  - `@dataclass(frozen=True) class OutAction: kind: str; name: str; direction: tuple[float, float, float] = (0.0, 0.0, 0.0); reason: str = ""`
  - `@dataclass(frozen=True) class BlockedNotice: t: float; kind: str; name: str; reason: str`
  - `class CueEngine`:
    - `__init__(self, path: str)`
    - `check_reload(self) -> str | None`
    - `summary(self) -> str`
    - `on_tracked(self, tracked: bool) -> None`
    - `on_position(self, x: float, y: float, z: float) -> None`
    - `spatial_check(self, cue_zone: dict | None = None) -> str | None` (returns `None` when allowed, else block reason `"untracked"`, `"safe_zone"`, or `"cue_zone"`)
    - Attributes: `settings: dict`, `cues: list`, `current_pose: str`, `performer_tracked: bool`, `performer_pos: tuple[float, float, float]`

- [ ] **Step 1: Create `show_cues.yaml` with the exact 60s schedule from the spec**

Write `show_cues.yaml` at the repository root using the exact `settings` (`length_sec: 60.0`, `stop_at_sec: 59.75`, `fps: 30`, `default_pose: open`, `require_tracked: true`, `global_safe_zone: {x: [-0.85, 0.85], y: [-0.85, 1.00], z: [-1.00, 1.00]}`) and the three cues (`space_levitate_asteroids`, `ocean_gather_or_orbit_fish`, `ocean_fish_swipe_climax`) defined in Section 5.3 of `docs/step1_dry_run_spec.md`.

- [ ] **Step 2: Write failing config, hot-reload, and spatial gating tests in `test_step1_dry_run.py`**

```python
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
```

- [ ] **Step 3: Run `unittest` to verify tests fail**

Run: `.\.venv.3.11\Scripts\python.exe -m unittest test_step1_dry_run.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'cue_engine'`

- [ ] **Step 4: Implement YAML parsing, validation, hot-reload, and spatial checks in `cue_engine.py`**

Implement `OutAction`, `BlockedNotice`, `PoseCue`, `EventCue` data structures, and `CueEngine` config loading/hot-reload/spatial validation in `cue_engine.py`:
- Validate `stop_at_sec <= length_sec`, `arm_window` (`0 <= t_arm <= t_fallback <= hold_until`), non-overlapping `[t_arm, hold_until]` intervals across all `PoseCue` rules, `EventCue` `window` (`0 <= t_start < t_end`), and `fallback.at` within `[t_start, t_end]`.
- Normalize `EventCue` `fallback.dir` to a unit 3-tuple (or `(0.0, 0.0, 0.0)` when magnitude `< 1e-9`).
- On `check_reload()`, follow `gesture_engine.py`'s pattern: update `_mtime` and return `"cues: NOT reloaded, error ..."` on exception without mutating `self.settings` or `self.cues`.

- [ ] **Step 5: Run `unittest` to verify Task 1 tests pass**

Run: `.\.venv.3.11\Scripts\python.exe -m unittest test_step1_dry_run.py -v`
Expected: PASS (4 tests)

- [ ] **Step 6: Commit**

```powershell
git add show_cues.yaml cue_engine.py test_step1_dry_run.py
git commit -m "feat(cues): add show_cues.yaml loader, validation, and spatial gating"
```

---

### Task 2: `PoseCue` & `EventCue` State Machines, Rewind Reset & Manual Overrides in `cue_engine.py`

**Files:**
- Modify: `cue_engine.py`
- Modify: `test_step1_dry_run.py`

**Interfaces:**
- Consumes: Task 1 `CueEngine`, `OutAction`, `BlockedNotice`
- Produces in `cue_engine.py`:
  - `CueEngine.reset(self) -> list[OutAction]`
  - `CueEngine.step(self, t: float) -> list[OutAction]`
  - `CueEngine.on_pose(self, t: float, name: str) -> tuple[list[OutAction], BlockedNotice | None]`
  - `CueEngine.on_event(self, t: float, name: str, dx: float = 0.0, dy: float = 0.0, dz: float = 0.0) -> tuple[list[OutAction], BlockedNotice | None]`
  - `CueEngine.manual_trigger(self, t: float, index_1based: int) -> list[OutAction]`
  - `CueEngine.panic_open(self, t: float) -> list[OutAction]`
  - `CueEngine.status_line(self, t: float) -> str`
  - `CueEngine.blocked_log: list[BlockedNotice]`

- [ ] **Step 1: Write failing tests for TC1–TC5 and Review Focus items 2–5 in `test_step1_dry_run.py`**

Add `TestCueStateMachines(unittest.TestCase)` to `test_step1_dry_run.py` with explicit tests pinning every spec scenario:

```python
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
        # Untracked at t=42.0s: manual override cue 1 (space_levitate_asteroids, hold_until=18.0)
        self.eng.step(42.0)
        acts = self.eng.manual_trigger(42.0, 1)
        self.assertEqual([(a.kind, a.name) for a in acts], [("pose", "two_cupped")])
        # Must NOT immediately drop back to open at 43.0s; releases at 47.0s (42.0 + 5.0)
        self.assertEqual(self.eng.step(43.0), [])
        self.assertEqual(self.eng.current_pose, "two_cupped")
        self.assertEqual([(a.kind, a.name) for a in self.eng.step(47.0)], [("pose", "open")])
        # Manual override cue 3 at t=15.0s (Space, untracked) fires swipe2 immediately
        acts_e = self.eng.manual_trigger(47.5, 3)
        self.assertEqual([(a.kind, a.name) for a in acts_e], [("event", "swipe2")])
        # External timecode backwards jump (47.5s -> 0.5s) resets cues and releases any active pose
        self.eng.manual_trigger(48.0, 1)
        rewind_acts = self.eng.step(0.5)
        self.assertEqual([(a.kind, a.name) for a in rewind_acts], [("pose", "open")])
        # Cue 1 fallback can fire again at 11.0s on the new loop
        self.assertEqual([(a.kind, a.name) for a in self.eng.step(11.0)], [("pose", "two_cupped")])
```

- [ ] **Step 2: Run `unittest` to verify the new state machine tests fail**

Run: `.\.venv.3.11\Scripts\python.exe -m unittest test_step1_dry_run.py -v`
Expected: FAIL (`AttributeError: 'CueEngine' object has no attribute 'step'`)

- [ ] **Step 3: Implement `PoseCue`, `EventCue`, `step`, `on_pose`, `on_event`, `manual_trigger`, `panic_open`, and `status_line` in `cue_engine.py`**

Key behavioral rules in `cue_engine.py`:
- First `step(t)` after startup emits `OutAction("pose", default_pose, reason="default")` once so Unity starts in a deterministic `"open"` pose.
- If `self._last_t is not None and t < self._last_t - 1.0`, call `self.reset()` internally before advancing `t` so external timecode rewinds/loops cleanly reset all cues and emit `default_pose` if `current_pose != default_pose`.
- `PoseCue`: tracks `state` (`"LOCKED" | "ARMED" | "ACTIVE" | "DONE"`), `source` (`"live" | "fallback" | "manual"`), `active_pose`, and `effective_until` (`hold_until` normally, or `max(hold_until, t + 5.0)` when activated via `manual_trigger`). While `ACTIVE` with `hold_mode == "latch"`, ignore incoming `"open"`/`"none"` poses, but allow switching to another pose in `accept_poses` (provided spatial check passes); when `t >= effective_until`, mark `"DONE"` and release to `default_pose`.
- `panic_open(t)` forces any `ACTIVE` pose cue (or manual override) to release immediately and emits `OutAction("pose", default_pose, reason="panic_open")` if `current_pose != default_pose`.
- Keep `self.blocked_log` bounded (e.g. `deque(maxlen=100)`) and append every `BlockedNotice`.

- [ ] **Step 4: Run `unittest` to verify all Task 1 & Task 2 tests pass**

Run: `.\.venv.3.11\Scripts\python.exe -m unittest test_step1_dry_run.py -v`
Expected: PASS (9 tests, total runtime `< 0.5s`)

- [ ] **Step 5: Commit**

```powershell
git add cue_engine.py test_step1_dry_run.py
git commit -m "feat(cues): implement PoseCue and EventCue state machines and TC1-TC5 tests"
```

---

### Task 3: `cue_director.py` Live OSC Gatekeeper Proxy, Master Clock & UDP Loopback Tests

**Files:**
- Create: `cue_director.py`
- Modify: `test_step1_dry_run.py`

**Interfaces:**
- Consumes:
  - `cue_engine.py`: `CueEngine`, `OutAction`, `BlockedNotice`
  - `stage_osc.py`: `ADDR_POS`, `ADDR_POSE6D`, `ADDR_TRACKED`, `ADDR_HAND_LEFT`, `ADDR_HAND_RIGHT`, `ADDR_POSE_NAME`, `ADDR_EVENT`, `ADDR_TIMECODE`, `DEFAULT_HOST`, `DEFAULT_PORT`, `POSE_NONE`, `StageOscSender`
- Produces in `cue_director.py`:
  - `DEFAULT_LISTEN_PORT = 9001`
  - `class CueDirectorApp`:
    - `__init__(self, cues_path: str, listen_host: str = DEFAULT_HOST, listen_port: int = DEFAULT_LISTEN_PORT, unity_host: str = DEFAULT_HOST, unity_port: int = DEFAULT_PORT, clock: str = "internal", loop: bool = False)`
    - `start_server(self) -> None`
    - `stop_server(self) -> None`
    - `reset_clock(self, now: float, start_sec: float = 0.0) -> None`
    - `tick(self, now: float) -> bool` (advances internal clock or processes pending state, emits `30 Hz` timecode up to `stop_at_sec` when `not self.loop`, sends `1.0s` keep-alive, returns `False` when `--once` finishes after `stop_at_sec`)
    - `handle_key(self, ch: str, now: float) -> bool` (`" "` pause/resume, `"r"` reset to `0.0s`, `"o"` panic open, `"1"`..`"9"` manual cue trigger, `"q"`/`"\x1b"` quit returning `False`)
  - CLI `main()` with flags: `--cues` (default `show_cues.yaml`), `--listen-host` (`127.0.0.1`), `--listen-port` (`9001`), `--unity-host` (`127.0.0.1`), `--unity-port` (`9000`), `--clock` (`internal` | `external`, default `internal`), `--loop` / `--once` (default `--once`), `--start` (`0.0`), `--no-input` (disables `msvcrt` polling for headless runs).

- [ ] **Step 1: Write failing UDP loopback and `stop_at_sec` clamp tests in `test_step1_dry_run.py`**

Add `TestCueDirectorUdpProxy(unittest.TestCase)` to `test_step1_dry_run.py` spinning up a real local `ThreadingOSCUDPServer` on port `0` (ephemeral Unity mock receiver) and `CueDirectorApp` on port `0` (ephemeral raw input port):

```python
import threading
from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import ThreadingOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient

from stage_osc import ADDR_EVENT, ADDR_HAND_LEFT, ADDR_POSE6D, ADDR_POSE_NAME, ADDR_TIMECODE, ADDR_TRACKED


class TestCueDirectorUdpProxy(unittest.TestCase):
    def test_udp_passthrough_gating_malformed_event_and_59_75_clamp(self):
        from cue_director import CueDirectorApp

        received = []
        lock = threading.Lock()
        disp = Dispatcher()
        disp.set_default_handler(lambda addr, *args: (lock.acquire(), received.append((addr, args)), lock.release()))
        unity_srv = ThreadingOSCUDPServer(("127.0.0.1", 0), disp)
        unity_port = unity_srv.server_address[1]
        t_srv = threading.Thread(target=unity_srv.serve_forever, daemon=True)
        t_srv.start()

        app = CueDirectorApp(ROOT_CUES, listen_port=0, unity_port=unity_port, clock="internal", loop=False)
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
            app.stop_server()
            unity_srv.shutdown()
            unity_srv.server_close()

        addrs = [a for a, _ in received]
        self.assertIn(ADDR_POSE6D, addrs)
        self.assertIn(ADDR_HAND_LEFT, addrs)
        events = [args for a, args in received if a == ADDR_EVENT]
        # Fallback at 44.0s was skipped because 40.0s swipe fired, or only 40.0s swipe arrived before 61s jump:
        self.assertEqual(len([e for e in events if e[1:] == (0.0, 1.0, 0.0)]), 1)
        tcs = [args[0] for a, args in received if a == ADDR_TIMECODE]
        self.assertTrue(tcs and max(tcs) <= 59.75 + 1e-6)
```

- [ ] **Step 2: Run `unittest` to verify it fails**

Run: `.\.venv.3.11\Scripts\python.exe -m unittest test_step1_dry_run.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'cue_director'`

- [ ] **Step 3: Implement `cue_director.py`**

Implement `CueDirectorApp` and `main()` in `cue_director.py`:
- Guard all `CueEngine` access and `StageOscSender` calls behind a single `threading.Lock` because `ThreadingOSCUDPServer` invokes OSC handlers on worker threads while `tick()` runs on the main thread.
- In OSC handlers:
  - `ADDR_POS`: forward `osc.pos(x, y, z)` and call `engine.on_position(x, y, z)`.
  - `ADDR_POSE6D`: forward `osc.pose6d(...)` and call `engine.on_position(x, y, z)`.
  - `ADDR_TRACKED`: forward `osc.tracked(bool(flag))` and call `engine.on_tracked(bool(flag))`.
  - `ADDR_HAND_LEFT` / `ADDR_HAND_RIGHT`: forward raw `[tracked, x, y, z, curl]` via `osc.client.send_message(...)`.
  - `ADDR_POSE_NAME`: call `engine.on_pose(current_t, str(name))`, apply returned `OutAction`s, log `BLOCKED` when notice changes.
  - `ADDR_EVENT`: parse `name = str(args[0])`, safely default missing `dx, dy, dz` to `0.0` (ignoring empty `args`), call `engine.on_event(current_t, name, dx, dy, dz)`, apply returned `OutAction`s, and print `FIRED` or `BLOCKED`.
  - `ADDR_TIMECODE` (only when `clock == "external"`): update `current_t = float(args[0])`, run `engine.step(current_t)`, forward timecode to Unity.
- In `tick(now)`:
  - When `clock == "internal"` and not paused: compute `t = start_sec + (now - t0)`. If `not loop and t >= stop_at_sec`: clamp `t = stop_at_sec`, step engine, force `osc.pose(engine.settings["default_pose"])`, send one final `osc.timecode(stop_at_sec, fps)`, mark finished, and return `False`. If `loop and t >= length_sec`: wrap `t %= length_sec` (triggering `CueEngine`'s rewind reset).
  - Rate-limit `/show/timecode` output to `settings["fps"]` (`30 Hz`).
  - Once per second: call `engine.check_reload()`, resend `osc.client.send_message(ADDR_POSE_NAME, engine.current_pose)` as keep-alive, and print a 1-line status HUD (`MM:SS.cc | pose=... | cues=...`).

- [ ] **Step 4: Run `unittest` to verify all tests including UDP proxy pass**

Run: `.\.venv.3.11\Scripts\python.exe -m unittest test_step1_dry_run.py -v`
Expected: PASS (10 tests)

- [ ] **Step 5: Commit**

```powershell
git add cue_director.py test_step1_dry_run.py
git commit -m "feat(director): add cue_director OSC gatekeeper proxy and master clock"
```

---

### Task 4: `dry_run_rehearsal.py` 60-Second Scenario Sender & `README.md` Documentation

**Files:**
- Create: `dry_run_rehearsal.py`
- Modify: `test_step1_dry_run.py`
- Modify: `README.md`

**Interfaces:**
- Consumes:
  - `stage_osc.py`: `StageOscSender`, `POSE_NONE`, `clamp`
  - `mock_performer_sender.py`: `AutoAttitude`, `STAGE_HALF_M`, `hand_positions`
  - `cue_director.py`: `DEFAULT_LISTEN_PORT` (`9001`)
- Produces in `dry_run_rehearsal.py`:
  - `SCENARIOS = ("happy", "blackout", "manual")`
  - `rehearsal_frame(scenario: str, t: float, prev_t: float | None = None) -> tuple[bool, tuple[float, float, float], str, list[tuple[str, float, float, float]]]`
    - Returns `(tracked, (x, y, z), raw_pose, due_events)` for elapsed time `t` (`0.0 .. 60.0s`), emitting any scheduled one-shot event whose timestamp `ev_t` satisfies `prev_t is not None and prev_t < ev_t <= t` (works identically at `60 Hz` real-time or `100 Hz` unit test ticks without skipping frames):
      - `"happy"`: `0–2.5s` enters from left wing (`x: -0.95 -> 0.0`, sends noisy `two_cupped` at `1.5s` & `3.5s` to prove intro/wing blocking); `7.5s–16.0s` holds `two_cupped` center stage; `22.0s` fires noisy `swipe2` during Portal (blocked); `29.0s–33.5s` holds `fist`, `33.5s–37.0s` holds `v`; `40.0s` fires `swipe2 (+1, 0.2, 0)` and `40.6s` fires a spam duplicate (blocked by cooldown), `46.0s` fires `swipe2 (-0.8, 0.5, 0)`; `55.0s` fires noisy outro `swipe2` (blocked).
      - `"blackout"`: smooth center flight for 60s (`tracked = True` except simulated tracking dropout `10.0s–13.0s` and `43.0s–45.0s`), `raw_pose = "open"`, zero events — proving all 3 fallbacks fire on Unity even during tracking loss.
      - `"manual"`: gentle hover near `(0.0, 0.1, 0.0)`, `tracked = True`, `raw_pose = "open"`, zero events — clean canvas for testing `1, 2, 3, O, Space, R` hotkeys on `cue_director.py`.

- [ ] **Step 1: Write failing rehearsal-to-engine integration test in `test_step1_dry_run.py`**

Add `TestDryRunRehearsalScenarios(unittest.TestCase)` to `test_step1_dry_run.py`:

```python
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
```

- [ ] **Step 2: Run `unittest` to verify it fails**

Run: `.\.venv.3.11\Scripts\python.exe -m unittest test_step1_dry_run.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'dry_run_rehearsal'`

- [ ] **Step 3: Implement `dry_run_rehearsal.py` and update `README.md`**

1. Implement `rehearsal_frame(scenario, t)` and the `60 Hz` real-time sender loop (`--host 127.0.0.1`, `--port 9001`, `--rate 60`, `--scenario happy|blackout|manual`, `--duration 61.0`) in `dry_run_rehearsal.py`, streaming `pose6d`, `tracked`, `hand/left`, `hand/right`, `pose`, and scheduled one-shot `event`s to `:9001`.
2. Update `README.md`: add `show_cues.yaml`, `cue_engine.py`, `cue_director.py`, `dry_run_rehearsal.py`, and `test_step1_dry_run.py` to the file table, plus a concise **"Test Bước 1: Kịch bản 60s với CueDirector (chưa cần Camera / Máy chiếu)"** section documenting:
   - Running `.\.venv.3.11\Scripts\python.exe -m unittest test_step1_dry_run.py -v`
   - Setting Unity `Live Control Panel (F2)` to `Mode: Timeline 60s` and `Clock: OscTimecode`
   - Running `cue_director.py` alongside `dry_run_rehearsal.py --scenario happy | blackout | manual` and hotkeys `Space, R, O, 1..3, Q`.

- [ ] **Step 4: Run full unit test suite and CLI `--help` smoke checks**

Run: `.\.venv.3.11\Scripts\python.exe -m unittest test_step1_dry_run.py -v ; .\.venv.3.11\Scripts\python.exe cue_director.py --help ; .\.venv.3.11\Scripts\python.exe dry_run_rehearsal.py --help`
Expected: All 11 tests PASS in `< 2s`, and both CLI `--help` outputs print cleanly with exit code `0`.

- [ ] **Step 5: Commit**

```powershell
git add dry_run_rehearsal.py test_step1_dry_run.py README.md
git commit -m "feat(rehearsal): add 60s dry-run rehearsal sender and Step 1 docs"
```
