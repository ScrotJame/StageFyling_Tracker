"""Config-driven BODY gestures for the projector tracker (tracker_stage_projector.py).

Reads body_gestures.yaml and turns five MediaPipe Pose points (nose, both shoulders, both
wrists; camera pixels, image y down) into a named POSE (held, debounced) and named one-shot
EVENTS (swipe, hold). Every distance is divided by the shoulder width S, so the rules do not
depend on how far the performer stands from the camera.

Features (None when a needed point is missing):
    wrist_gap           distance between the wrists / S
    spread              horizontal distance between the wrists / S
    left_height         (left shoulder y - left wrist y) / S, + = wrist above the shoulder
    right_height        same, right side
    left_above_head     left wrist above the nose (bool)
    right_above_head    same, right side
"Left" / "right" are the performer's real sides (MediaPipe Pose labels on an unmirrored image).

    engine = BodyEngine("body_gestures.yaml")
    pose, events, feats = engine.update(t, points, to_wall)
    # points: {"nose", "left_shoulder", "right_shoulder", "left_wrist", "right_wrist"} -> (u, v) or None
    # to_wall: (u, v) -> (x, y) in the normalised wall frame (default: (u, -v));
    # events: [(name, dx, dy)], (dx, dy) a unit direction in that frame, or (0, 0)

Swipes reuse gesture_engine.SwipeDetector on the wrist position RELATIVE to the mid-shoulder
point, so walking or stepping sideways does not count as a swipe.
"""

import math
import os

import yaml

from gesture_engine import DIRECTIONS, SwipeDetector

NONE = "none"
POINTS = ("nose", "left_shoulder", "right_shoulder", "left_wrist", "right_wrist")
RANGE_FEATURES = ("wrist_gap", "spread", "left_height", "right_height")
BOOL_FEATURES = ("left_above_head", "right_above_head")
FEATURES = RANGE_FEATURES + BOOL_FEATURES
SIDES = ("left", "right")
DEFAULT_SETTINGS = {"debounce_frames": 3, "unmatched": "none"}


def measure(points):
    """Feature dict (see module doc) plus "S" (shoulder width, px). All None without both shoulders."""
    feats = {name: None for name in FEATURES}
    feats["S"] = None
    ls, rs = points.get("left_shoulder"), points.get("right_shoulder")
    if ls is None or rs is None:
        return feats
    s = math.hypot(ls[0] - rs[0], ls[1] - rs[1])
    if s < 1.0:
        return feats
    feats["S"] = s
    lw, rw, nose = points.get("left_wrist"), points.get("right_wrist"), points.get("nose")
    if lw is not None and rw is not None:
        feats["wrist_gap"] = math.hypot(lw[0] - rw[0], lw[1] - rw[1]) / s
        feats["spread"] = abs(lw[0] - rw[0]) / s
    for side, wrist, shoulder in (("left", lw, ls), ("right", rw, rs)):
        if wrist is None:
            continue
        feats[f"{side}_height"] = (shoulder[1] - wrist[1]) / s
        if nose is not None:
            feats[f"{side}_above_head"] = wrist[1] < nose[1]
    return feats


def _image_to_up(u, v):
    return u, -v


def _in_cone(dx, dy, direction, cone):
    if direction == "any":
        return True
    ang = math.degrees(math.atan2(dy, dx))
    diff = (ang - DIRECTIONS[direction] + 180.0) % 360.0 - 180.0
    return abs(diff) <= cone


class BodyPoseRule:
    def __init__(self, name, spec):
        self.name = name
        if not isinstance(spec, dict) or not isinstance(spec.get("when"), dict) or not spec["when"]:
            raise ValueError(f"poses.{name}: needs a non-empty 'when:' map")
        self.conds = []
        for feat, cond in spec["when"].items():
            where = f"poses.{name}.when.{feat}"
            if feat in BOOL_FEATURES:
                if not isinstance(cond, bool):
                    raise ValueError(f"{where}: use true / false")
                self.conds.append((feat, cond))
            elif feat in RANGE_FEATURES:
                if not isinstance(cond, dict) or not cond or not set(cond) <= {"min", "max"}:
                    raise ValueError(f"{where}: use {{min: .., max: ..}}")
                lo = float(cond["min"]) if "min" in cond else None
                hi = float(cond["max"]) if "max" in cond else None
                self.conds.append((feat, (lo, hi)))
            else:
                raise ValueError(f"{where}: unknown feature (use one of {', '.join(FEATURES)})")

    def match(self, feats):
        for feat, cond in self.conds:
            v = feats.get(feat)
            if v is None:
                return False
            if isinstance(cond, bool):
                if v != cond:
                    return False
            else:
                lo, hi = cond
                if (lo is not None and v < lo) or (hi is not None and v > hi):
                    return False
        return True


class BodyEventRule:
    def __init__(self, name, spec, pose_names):
        self.name = name
        if not isinstance(spec, dict):
            raise ValueError(f"events.{name}: expected a map")
        self.type = str(spec.get("type", "")).lower()
        self.pose = spec.get("pose")
        if self.pose is not None and self.pose not in pose_names:
            raise ValueError(f"events.{name}.pose: unknown pose '{self.pose}'")
        if self.type == "swipe":
            self.hand = str(spec.get("hand", "any")).lower()
            if self.hand not in ("any",) + SIDES:
                raise ValueError(f"events.{name}.hand: use any / left / right")
            self.direction = str(spec.get("direction", "any")).lower()
            if self.direction != "any" and self.direction not in DIRECTIONS:
                raise ValueError(f"events.{name}.direction: use any / left / right / up / down")
            self.cone = float(spec.get("cone", 45.0))
            if "distance" not in spec or "window" not in spec:
                raise ValueError(f"events.{name}: swipe needs distance and window")
            distance, window = float(spec["distance"]), float(spec["window"])
            rearm = float(spec.get("rearm", 0.4))
            self.window = window
            self.detectors = {side: SwipeDetector(distance, window, rearm) for side in SIDES}
        elif self.type == "hold":
            if self.pose is None or "seconds" not in spec:
                raise ValueError(f"events.{name}: hold needs pose and seconds")
            self.seconds = float(spec["seconds"])
            self.fired = False
        else:
            raise ValueError(f"events.{name}.type: use swipe / hold")

    def reset(self):
        if self.type == "swipe":
            for d in self.detectors.values():
                d.reset()
        else:
            self.fired = False


class BodyEngine:
    def __init__(self, path):
        self.path = path
        self._mtime = None
        self._load()
        self.reset()

    # ---- config ----

    def _load(self):
        with open(self.path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if not isinstance(data, dict):
            raise ValueError("top level must be a map (settings / poses / events)")
        settings = dict(DEFAULT_SETTINGS)
        settings.update(data.get("settings") or {})
        settings["debounce_frames"] = max(1, int(settings["debounce_frames"]))
        settings["unmatched"] = str(settings["unmatched"]).lower()
        if settings["unmatched"] not in ("keep", "none"):
            raise ValueError("settings.unmatched: use keep / none")
        poses = [BodyPoseRule(n, s) for n, s in (data.get("poses") or {}).items()]
        names = {p.name for p in poses}
        if NONE in names:
            raise ValueError(f"poses: '{NONE}' is reserved (no pose)")
        events = [BodyEventRule(n, s, names) for n, s in (data.get("events") or {}).items()]
        self.settings, self.poses, self.events = settings, poses, events
        self._mtime = os.path.getmtime(self.path)

    def check_reload(self):
        """Reload the YAML if it changed. Returns a message to print, or None."""
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            return None
        if m == self._mtime:
            return None
        try:
            self._load()
        except Exception as exc:  # keep running with the previous definitions
            self._mtime = m
            return f"body gestures: NOT reloaded, error in {os.path.basename(self.path)}: {exc}"
        self.reset()
        return f"body gestures: reloaded {self.summary()}"

    def summary(self):
        return (f"{len(self.poses)} poses ({', '.join(p.name for p in self.poses) or '-'}), "
                f"{len(self.events)} events ({', '.join(e.name for e in self.events) or '-'})")

    # ---- runtime ----

    def reset(self):
        self.pose = NONE
        self.pose_since = None
        self._last_t = None
        self._candidate, self._count = None, 0
        for e in self.events:
            e.reset()

    def classify(self, feats):
        for p in self.poses:
            if p.match(feats):
                return p.name
        return None

    def update(self, t, points, to_wall=None):
        """One frame. Returns (pose, events, feats); see the module doc."""
        to_wall = to_wall or _image_to_up
        if self._last_t is not None and t - self._last_t > self._gap_limit():
            self._after_gap(t)
        self._last_t = t
        feats = measure(points)
        if feats["S"] is None:
            raw = NONE  # body lost
        else:
            raw = self.classify(feats)
            if raw is None:
                raw = NONE if self.settings["unmatched"] == "none" else self.pose
        if raw == self._candidate:
            self._count += 1
        else:
            self._candidate, self._count = raw, 1
        if self._count >= self.settings["debounce_frames"] and raw != self.pose:
            self.pose, self.pose_since = raw, t
            for e in self.events:
                if e.type == "hold":
                    e.fired = False
        events = []
        for e in self.events:
            ev = self._hold(e, t) if e.type == "hold" else self._swipe(e, t, points, feats, to_wall)
            if ev is not None:
                events.append(ev)
        return self.pose, events, feats

    def _gap_limit(self):
        """Longest silence (s) after which swipe history / hold timers are stale."""
        windows = [e.window for e in self.events if e.type == "swipe"]
        return max(windows) if windows else 0.5

    def _after_gap(self, t):
        """Frames were missing (camera outage): drop swipe history, restart hold timing.
        The debounced pose is kept; a pose change is still handled by the debounce."""
        for e in self.events:
            e.reset()
        if self.pose_since is not None:
            self.pose_since = t

    def _hold(self, e, t):
        if e.fired or self.pose != e.pose or self.pose_since is None:
            return None
        if t - self.pose_since >= e.seconds:
            e.fired = True
            return e.name, 0.0, 0.0
        return None

    def _swipe(self, e, t, points, feats, to_wall):
        if feats["S"] is None or (e.pose is not None and self.pose != e.pose):
            e.reset()
            return None
        ls, rs = points["left_shoulder"], points["right_shoulder"]
        cx, cy = (ls[0] + rs[0]) / 2.0, (ls[1] + rs[1]) / 2.0
        fired = None
        for side in SIDES:
            det = e.detectors[side]
            wrist = points.get(f"{side}_wrist")
            if wrist is None or (e.hand != "any" and e.hand != side):
                det.reset()
                continue
            d = det.update(t, wrist[0] - cx, wrist[1] - cy, feats["S"])
            if d is None or fired is not None:
                continue
            # Direction on the wall: the image displacement d that ends at the wrist's current spot.
            x1, y1 = to_wall(wrist[0], wrist[1])
            x0, y0 = to_wall(wrist[0] - d[0], wrist[1] - d[1])
            dx, dy = x1 - x0, y1 - y0
            n = math.hypot(dx, dy)
            if n < 1e-9 or not _in_cone(dx, dy, e.direction, e.cone):
                continue
            fired = (e.name, dx / n, dy / n)
        return fired
