"""Config-driven hand gestures: reads gestures.yaml and turns MediaPipe hand landmarks into a
named POSE (held, debounced) and named one-shot EVENTS (swipe, hold).

The code only measures the hand (which fingers are up, fingertip gaps, fingertip motion);
which combination means what lives in the YAML file, so adding or tuning a gesture needs no
code change. The file is reloaded when it changes (check_reload(), called about once a second);
a broken file is reported and the previous definitions are kept.

    engine = GestureEngine("gestures.yaml")
    pose, events = engine.update(t, pts, palm_size, mirror)   # pts = 21 landmark (x, y) pixels
    # pose: str ("none" when no pose yet), events: [(name, dx, dy)] in the stage frame (x right, y up)

Curl: HandFeatures.curl is 0 = flat open hand .. 1 = tight fist, the mean bend of index..pinky.
Per finger the bend angles at MCP (wrist->MCP vs MCP->PIP), PIP and DIP are summed (degrees) and
mapped linearly from settings curl_flat_deg (-> 0) to curl_fist_deg (-> 1), clamped. Angles between
bone vectors do not change with hand rotation or distance; pass pts3d (MediaPipe world landmarks,
or pixel x, y with z) for a true 3D measure, otherwise the 2D pts are used (z = 0, less robust).
Poses can test it: curl: {min: .., max: ..} and curl_spread: {max: ..} (max - min finger curl).

Two hands: pass both measured hands, the primary first:
    left, right = engine.measure(pts_l, size_l, pts3d_l), engine.measure(pts_r, size_r, pts3d_r)
    pose, events = engine.update(t, pts_r, size_r, mirror, pts3d_r, hands={"left": left, "right": right})
Rules under two_hand_poses: (left: <pose>, right: <pose>, "any" allowed) are checked BEFORE the
single-hand poses when both hands are given; a match becomes the pose (same debounce). Events
(swipe / hold) always use the primary hand (pts).
"""

import math
import os
from collections import deque

try:
    import yaml
except ImportError as exc:  # pragma: no cover - environment check
    raise SystemExit("PyYAML is required for gestures.yaml: pip install pyyaml\n"
                     f"Details: {exc}")

NONE = "none"
WRIST = 0
TIPS = {"thumb": 4, "index": 8, "middle": 12, "ring": 16, "pinky": 20}
PIPS = {"index": 6, "middle": 10, "ring": 14, "pinky": 18}
THUMB_IP, PINKY_MCP = 3, 17
FINGER_NAMES = ("thumb", "index", "middle", "ring", "pinky")
STATES = {"up": True, "down": False, "any": None}
DIRECTIONS = {"right": 0.0, "up": 90.0, "left": 180.0, "down": -90.0}

# Finger chains for the curl: (MCP, PIP, DIP, TIP); the wrist is the base of the first bone.
CURL_CHAINS = {"index": (5, 6, 7, 8), "middle": (9, 10, 11, 12), "ring": (13, 14, 15, 16),
               "pinky": (17, 18, 19, 20)}

DEFAULT_SETTINGS = {"debounce_frames": 2, "two_hand_grace_sec": 0.25, "finger_ratio": 1.12, "thumb_ratio": 1.05,
                    "unmatched": "keep", "curl_flat_deg": 20.0, "curl_fist_deg": 250.0,
                    "gap_hysteresis": 0.04}


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _sub3(a, b):
    return (a[0] - b[0], a[1] - b[1], (a[2] if len(a) > 2 else 0.0) - (b[2] if len(b) > 2 else 0.0))


def _angle_deg(u, v):
    """Angle between two 3D vectors (0 = same direction = no bend)."""
    nu = math.sqrt(u[0] * u[0] + u[1] * u[1] + u[2] * u[2])
    nv = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if nu < 1e-9 or nv < 1e-9:
        return 0.0
    c = (u[0] * v[0] + u[1] * v[1] + u[2] * v[2]) / (nu * nv)
    return math.degrees(math.acos(-1.0 if c < -1.0 else 1.0 if c > 1.0 else c))


def finger_bend_deg(p, chain):
    """Sum of the MCP + PIP + DIP bend angles (degrees) of one finger from 21 landmarks p."""
    mcp, pip, dip, tip = (p[i] for i in chain)
    b0, b1, b2, b3 = _sub3(mcp, p[WRIST]), _sub3(pip, mcp), _sub3(dip, pip), _sub3(tip, dip)
    return _angle_deg(b0, b1) + _angle_deg(b1, b2) + _angle_deg(b2, b3)


def _range_spec(spec, where):
    """{min: a, max: b} (either optional) -> (lo, hi) or None."""
    if spec is None:
        return None
    if not isinstance(spec, dict) or set(spec) - {"min", "max"}:
        raise ValueError(f"{where}: use {{min: .., max: ..}}")
    lo, hi = spec.get("min"), spec.get("max")
    return (None if lo is None else float(lo)), (None if hi is None else float(hi))


def _in_range(v, rng):
    return rng is None or not ((rng[0] is not None and v < rng[0]) or (rng[1] is not None and v > rng[1]))


def _finger(name, where):
    if name not in FINGER_NAMES:
        raise ValueError(f"{where}: unknown finger '{name}' (use {', '.join(FINGER_NAMES)})")
    return name


class HandFeatures:
    """What the code measures; everything a rule may test."""

    def __init__(self, pts, palm_size, settings, pts3d=None):
        self.pts = pts
        self.palm = max(palm_size, 1e-6)
        wrist = pts[WRIST]
        r = settings["finger_ratio"]
        self.up = {n: _dist(pts[TIPS[n]], wrist) > _dist(pts[PIPS[n]], wrist) * r for n in PIPS}
        # thumb: tip clearly further from the pinky knuckle than its IP joint (tucked in a fist = not)
        self.up["thumb"] = _dist(pts[TIPS["thumb"]], pts[PINKY_MCP]) > \
            _dist(pts[THUMB_IP], pts[PINKY_MCP]) * settings["thumb_ratio"]
        self.n_up = sum(self.up[n] for n in PIPS)  # thumb not counted
        # curl: joint angles (rotation / distance invariant), 3D when available
        p = pts3d if pts3d is not None else pts
        flat, fist = float(settings["curl_flat_deg"]), float(settings["curl_fist_deg"])
        span = max(fist - flat, 1e-6)
        self.finger_curl = {}
        for n, chain in CURL_CHAINS.items():
            c = (finger_bend_deg(p, chain) - flat) / span
            self.finger_curl[n] = 0.0 if c < 0.0 else 1.0 if c > 1.0 else c
        vals = self.finger_curl.values()
        self.curl = sum(vals) / 4.0
        self.curl_spread = max(vals) - min(vals)

    def gap(self, a, b):
        """Fingertip distance in palm sizes."""
        return _dist(self.pts[TIPS[a]], self.pts[TIPS[b]]) / self.palm

    def point(self, fingers):
        xs = [self.pts[TIPS[f]] for f in fingers]
        return sum(p[0] for p in xs) / len(xs), sum(p[1] for p in xs) / len(xs)

    def pattern(self):
        """e.g. 'T.M..' : the fingers that are up (thumb index middle ring pinky)."""
        return "".join(n[0].upper() if self.up[n] else "." for n in FINGER_NAMES)


class PoseRule:
    def __init__(self, name, spec):
        where = f"poses.{name}"
        spec = spec or {}
        self.name = str(name)
        self.fingers = {}
        for f, v in (spec.get("fingers") or {}).items():
            v = str(v).lower()
            if v not in STATES:
                raise ValueError(f"{where}.fingers.{f}: '{v}' (use up / down / any)")
            if STATES[v] is not None:
                self.fingers[_finger(f, where)] = STATES[v]
        self.min_up = spec.get("min_fingers_up")
        self.max_up = spec.get("max_fingers_up")
        self.gaps = []
        for g in spec.get("gaps") or []:
            pair = g.get("fingers") or []
            if len(pair) != 2:
                raise ValueError(f"{where}.gaps: 'fingers' needs two fingers, got {pair}")
            self.gaps.append((_finger(pair[0], where), _finger(pair[1], where), g.get("min"), g.get("max")))
        self.curl = _range_spec(spec.get("curl"), f"{where}.curl")
        self.curl_spread = _range_spec(spec.get("curl_spread"), f"{where}.curl_spread")
        unknown = set(spec) - {"fingers", "min_fingers_up", "max_fingers_up", "gaps", "curl", "curl_spread"}
        if unknown:
            raise ValueError(f"{where}: unknown keys {sorted(unknown)}")

    def match(self, h, slack=0.0):
        """slack widens the gap limits (hysteresis for the pose already held)."""
        if any(h.up[f] != want for f, want in self.fingers.items()):
            return False
        if self.min_up is not None and h.n_up < self.min_up:
            return False
        if self.max_up is not None and h.n_up > self.max_up:
            return False
        for a, b, lo, hi in self.gaps:
            g = h.gap(a, b)
            if (lo is not None and g < lo - slack) or (hi is not None and g > hi + slack):
                return False
        return _in_range(h.curl, self.curl) and _in_range(h.curl_spread, self.curl_spread)


class TwoHandRule:
    """Both hands at once: each side names a single-hand pose, a list of allowed poses, or "any"."""

    def __init__(self, name, spec, pose_names):
        where = f"two_hand_poses.{name}"
        if not isinstance(spec, dict):
            raise ValueError(f"{where}: use {{left: <pose>, right: <pose>}}")
        unknown = set(spec) - {"left", "right"}
        if unknown:
            raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
        self.name = str(name)
        self.sides = {}
        for side in ("left", "right"):
            raw = spec.get(side, "any")
            if isinstance(raw, (list, tuple)):
                names = [str(item) for item in raw]
                if not names or "any" in names:
                    self.sides[side] = None
                    continue
                for p in names:
                    if p not in pose_names:
                        raise ValueError(f"{where}.{side}: no pose named '{p}'")
                self.sides[side] = tuple(names)
            else:
                p = str(raw)
                if p != "any" and p not in pose_names:
                    raise ValueError(f"{where}.{side}: no pose named '{p}'")
                self.sides[side] = None if p == "any" else (p,)

    def match(self, hands, rules):
        """hands: {"left": HandFeatures, "right": HandFeatures}; rules: {pose name: PoseRule}."""
        return all(
            poses is None or any(rules[p].match(hands[side]) for p in poses)
            for side, poses in self.sides.items()
        )


class SwipeDetector:
    """Fires once when a point travels >= distance palm sizes within window seconds.
    Then disarmed until reset() (pose released) or the hand rests still for rearm seconds,
    so bringing the hand back after a swipe does not fire the opposite direction."""

    def __init__(self, distance, window, rearm):
        self.distance, self.window, self.rearm = distance, window, rearm
        self.hist = deque()
        self.armed = True
        self.still_since = None

    def reset(self):
        self.hist.clear()
        self.armed = True
        self.still_since = None

    def update(self, t, x, y, scale):
        """x, y: point (px), scale: palm size (px). Returns (dx, dy) in px or None."""
        self.hist.append((t, x, y))
        while len(self.hist) > 2 and t - self.hist[0][0] > self.window:
            self.hist.popleft()
        _, x0, y0 = self.hist[0]
        dx, dy = x - x0, y - y0
        travel = math.hypot(dx, dy) / max(scale, 1e-6)
        if not self.armed:
            if travel < 0.25 * self.distance:
                if self.still_since is None:
                    self.still_since = t
                if t - self.still_since >= self.rearm:
                    self.armed = True
                    self.hist.clear()
                    self.hist.append((t, x, y))
            else:
                self.still_since = None
            return None
        if travel >= self.distance and t - self.hist[0][0] > 0.03:
            self.armed, self.still_since = False, None
            self.hist.clear()
            self.hist.append((t, x, y))
            return dx, dy
        return None


class EventRule:
    KEYS = {"type", "pose", "point", "distance", "window", "rearm", "direction", "cone", "seconds"}

    def __init__(self, name, spec, pose_names):
        where = f"events.{name}"
        spec = spec or {}
        unknown = set(spec) - self.KEYS
        if unknown:
            raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
        self.name = str(name)
        self.type = str(spec.get("type", "swipe")).lower()
        if self.type not in ("swipe", "hold"):
            raise ValueError(f"{where}.type: '{self.type}' (use swipe / hold)")
        self.pose = spec.get("pose")
        if self.pose is not None and str(self.pose) not in pose_names:
            raise ValueError(f"{where}.pose: no pose named '{self.pose}'")
        self.pose = None if self.pose is None else str(self.pose)
        if self.type == "swipe":
            self.point = [_finger(f, where) for f in (spec.get("point") or ["index", "middle"])]
            self.detector = SwipeDetector(float(spec.get("distance", 1.2)), float(spec.get("window", 0.3)),
                                          float(spec.get("rearm", 0.4)))
            d = str(spec.get("direction", "any")).lower()
            if d != "any" and d not in DIRECTIONS:
                raise ValueError(f"{where}.direction: '{d}' (use any / left / right / up / down)")
            self.direction = None if d == "any" else DIRECTIONS[d]
            self.cone = float(spec.get("cone", 45.0))
        else:
            self.seconds = float(spec.get("seconds", 1.0))
            self.fired = False
        self.tip = None  # last measured point (px), for the preview

    def reset(self):
        if self.type == "swipe":
            self.detector.reset()
        else:
            self.fired = False
        self.tip = None

    def update(self, t, h, pose, pose_since, mirror):
        """Returns (dx, dy) in the stage frame (unit, x right, y up) when the event fires, else None."""
        if self.pose is not None and pose != self.pose:
            self.reset()
            return None
        if self.type == "hold":
            if not self.fired and t - pose_since >= self.seconds:
                self.fired = True
                return 0.0, 0.0
            return None
        self.tip = h.point(self.point)
        d = self.detector.update(t, self.tip[0], self.tip[1], h.palm)
        if d is None:
            return None
        sx, sy = (d[0] if mirror else -d[0]), -d[1]  # image -> stage (x right, y up)
        n = math.hypot(sx, sy)
        if n < 1e-9:
            return None
        if self.direction is not None:
            ang = math.degrees(math.atan2(sy, sx))
            if abs((ang - self.direction + 180.0) % 360.0 - 180.0) > self.cone:
                return None
        return sx / n, sy / n


class GestureEngine:
    def __init__(self, path):
        self.path = path
        self._mtime = None
        self.settings = dict(DEFAULT_SETTINGS)
        self.poses, self.events, self.two_hand_poses = [], [], []
        self._rules = {}
        self._load()
        self.reset()

    # ---- config ----

    def _load(self):
        with open(self.path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        settings = dict(DEFAULT_SETTINGS)
        settings.update(data.get("settings") or {})
        if str(settings["unmatched"]).lower() not in ("keep", "none"):
            raise ValueError("settings.unmatched: use keep / none")
        if float(settings["curl_fist_deg"]) <= float(settings["curl_flat_deg"]):
            raise ValueError("settings: curl_fist_deg must be greater than curl_flat_deg")
        poses = [PoseRule(n, s) for n, s in (data.get("poses") or {}).items()]
        names = {p.name for p in poses}
        if NONE in names:
            raise ValueError(f"poses: '{NONE}' is reserved (no pose)")
        two = [TwoHandRule(n, s, names) for n, s in (data.get("two_hand_poses") or {}).items()]
        clash = names & {r.name for r in two}
        if clash or NONE in {r.name for r in two}:
            raise ValueError(f"two_hand_poses: names already used {sorted(clash) or [NONE]}")
        all_names = names | {r.name for r in two}
        events = [EventRule(n, s, all_names) for n, s in (data.get("events") or {}).items()]
        self.settings, self.poses, self.events, self.two_hand_poses = settings, poses, events, two
        self._rules = {p.name: p for p in poses}
        self._two_names = {r.name for r in two}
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
            return f"gestures: NOT reloaded, error in {os.path.basename(self.path)}: {exc}"
        self.reset()
        return f"gestures: reloaded {self.summary()}"

    def summary(self):
        return (f"poses [{', '.join(p.name for p in self.poses)}]  "
                f"two_hand_poses [{', '.join(r.name for r in self.two_hand_poses)}]  "
                f"events [{', '.join(e.name for e in self.events)}]")

    def gap_pairs(self):
        """Distinct fingertip pairs any pose tests (shown in the preview for tuning)."""
        seen = []
        for p in self.poses:
            for a, b, _, _ in p.gaps:
                if (a, b) not in seen and (b, a) not in seen:
                    seen.append((a, b))
        return seen

    # ---- runtime ----

    def reset(self):
        """Hand lost: no pose, every event re-armed."""
        self.pose = NONE
        self.pose_since = 0.0
        self._raw_last, self._raw_run = None, 0
        self._last_two_match_t = None
        self.hand = None
        self.hands = {}
        self.raw_two_hand = None  # name of the two-hand rule matched this frame (preview), else None
        for e in self.events:
            e.reset()

    def measure(self, pts, palm_size, pts3d=None):
        """HandFeatures (fingers up, gaps, curl) of one hand, without touching the pose state."""
        return HandFeatures(pts, palm_size, self.settings, pts3d)

    def classify(self, h):
        for p in self.poses:
            if p.match(h):
                return p.name
        return None

    def classify_two(self, hands):
        """First two_hand_poses rule matched by {"left": .., "right": ..}, or None."""
        if not hands or hands.get("left") is None or hands.get("right") is None:
            return None
        for r in self.two_hand_poses:
            if r.match(hands, self._rules):
                return r.name
        return None

    def update(self, t, pts, palm_size, mirror, pts3d=None, hands=None, primary=None, clipped=False):
        """Returns (pose, [(event name, dx, dy), ...]).
        pts / palm_size / pts3d: the primary hand (single-hand poses, events); primary: its already
        measured HandFeatures (skips measuring again). hands: {"left": HandFeatures, "right": ..}
        when both are visible -> two_hand_poses are checked first.
        clipped: the primary hand touches the image border (landmarks are guesses) -> keep the
        current pose, fire nothing."""
        h = self.hand = primary if primary is not None else HandFeatures(pts, palm_size, self.settings, pts3d)
        self.hands = hands or {}
        if clipped:
            self._raw_last, self._raw_run = None, 0
            self.raw_two_hand = None
            for e in self.events:  # forget the swipe path, keep armed / fired state
                if e.type == "swipe":
                    e.detector.hist.clear()
                    e.tip = None
            return self.pose, []
        self.raw_two_hand = self.classify_two(self.hands)
        grace = max(0.0, float(self.settings.get("two_hand_grace_sec", 0.0)))
        if self.raw_two_hand is not None:
            raw = self.raw_two_hand
            if raw == self.pose:
                self._last_two_match_t = t
        elif (self.pose in self._two_names and self._last_two_match_t is not None
              and t - self._last_two_match_t <= grace):
            # Hold an active two-hand pose briefly across 1-hand dropouts or occlusion jitter.
            raw = self.pose
        else:
            held = self._rules.get(self.pose)
            slack = float(self.settings["gap_hysteresis"])
            if held is not None and held.gaps and held.match(h, slack):
                raw = self.pose  # stay on v / two_together while the gap hovers at the limit
            else:
                raw = self.classify(h)
        if raw is None:
            keep = str(self.settings["unmatched"]).lower() == "keep"
            raw = (self._raw_last if self._raw_last is not None else self.pose) if keep else NONE
        self._raw_run = self._raw_run + 1 if raw == self._raw_last else 1
        self._raw_last = raw
        if raw != self.pose and self._raw_run >= int(self.settings["debounce_frames"]):
            self.pose, self.pose_since = raw, t
            self._last_two_match_t = t if raw in self._two_names else None
        fired = []
        for e in self.events:
            d = e.update(t, h, self.pose, self.pose_since, mirror)
            if d is not None:
                fired.append((e.name, d[0], d[1]))
        return self.pose, fired