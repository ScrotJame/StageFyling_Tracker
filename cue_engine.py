"""Pure show-control cue engine: loads show_cues.yaml, validates cue schedules,
enforces 3D spatial gating, and drives PoseCue / EventCue state machines.

Socket-free by design so the 60-second show logic can be verified deterministically
in milliseconds without Unity, cameras, or projectors.
"""

from collections import deque
from dataclasses import dataclass
import math
import os

try:
    import yaml
except ImportError as exc:  # pragma: no cover - environment check
    raise SystemExit("PyYAML is required for show_cues.yaml: pip install pyyaml\n"
                     f"Details: {exc}")


DEFAULT_SETTINGS = {
    "length_sec": 60.0,
    "stop_at_sec": 59.75,
    "fps": 30,
    "default_pose": "open",
    "require_tracked": True,
    "global_safe_zone": {
        "x": [-0.85, 0.85],
        "y": [-0.85, 1.00],
        "z": [-1.00, 1.00],
    },
}

AXES = ("x", "y", "z")


@dataclass(frozen=True)
class OutAction:
    kind: str  # "pose" or "event"
    name: str
    direction: tuple[float, float, float] = (0.0, 0.0, 0.0)
    reason: str = ""


@dataclass(frozen=True)
class BlockedNotice:
    t: float
    kind: str  # "pose" or "event"
    name: str
    reason: str


def normalize_dir(dx: float, dy: float, dz: float) -> tuple[float, float, float]:
    n = math.sqrt(dx * dx + dy * dy + dz * dz)
    if n < 1e-9:
        return (0.0, 0.0, 0.0)
    return (dx / n, dy / n, dz / n)


def _parse_zone(spec, where: str) -> dict[str, tuple[float, float]] | None:
    if spec is None:
        return None
    if not isinstance(spec, dict):
        raise ValueError(f"{where}: zone must be a mapping of axis -> [lo, hi]")
    unknown = set(spec) - set(AXES)
    if unknown:
        raise ValueError(f"{where}: unknown zone axes {sorted(unknown)}")
    zone = {}
    for axis, bounds in spec.items():
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
            raise ValueError(f"{where}.{axis}: expected [min, max]")
        lo, hi = float(bounds[0]), float(bounds[1])
        if lo > hi:
            raise ValueError(f"{where}.{axis}: min ({lo}) > max ({hi})")
        zone[axis] = (lo, hi)
    return zone


def _in_zone(pos: tuple[float, float, float], zone: dict[str, tuple[float, float]] | None) -> bool:
    if not zone:
        return True
    coords = {"x": pos[0], "y": pos[1], "z": pos[2]}
    for axis, (lo, hi) in zone.items():
        if coords[axis] < lo or coords[axis] > hi:
            return False
    return True


def _parse_window(spec, where: str) -> tuple[float, float]:
    if not isinstance(spec, (list, tuple)) or len(spec) != 2:
        raise ValueError(f"{where}: expected [start, end]")
    lo, hi = float(spec[0]), float(spec[1])
    if lo < 0.0 or hi < lo:
        raise ValueError(f"{where}: invalid bounds [{lo}, {hi}]")
    return lo, hi


class PoseCue:
    KEYS = {"id", "type", "arm_window", "hold_until", "hold_mode", "accept_poses", "fallback_pose", "zone"}

    def __init__(self, spec: dict, length_sec: float):
        cid = str(spec.get("id") or "").strip()
        if not cid:
            raise ValueError("pose cue missing non-empty 'id'")
        where = f"cues.{cid}"
        unknown = set(spec) - self.KEYS
        if unknown:
            raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
        self.id = cid
        self.type = "pose"
        self.t_arm, self.t_fallback = _parse_window(spec.get("arm_window"), f"{where}.arm_window")
        if "hold_until" not in spec:
            raise ValueError(f"{where}: missing 'hold_until'")
        self.hold_until = float(spec["hold_until"])
        if self.hold_until < self.t_fallback or self.hold_until > length_sec:
            raise ValueError(f"{where}: hold_until ({self.hold_until}) must be in [{self.t_fallback}, {length_sec}]")
        self.hold_mode = str(spec.get("hold_mode", "latch")).lower()
        if self.hold_mode not in ("latch", "live"):
            raise ValueError(f"{where}.hold_mode: use 'latch' or 'live'")
        accept = spec.get("accept_poses") or []
        if not isinstance(accept, list) or not accept:
            raise ValueError(f"{where}.accept_poses: must be a non-empty list")
        self.accept_poses = [str(p) for p in accept]
        fb = spec.get("fallback_pose")
        self.fallback_pose = None if fb is None else str(fb)
        self.zone = _parse_zone(spec.get("zone"), f"{where}.zone")
        self.reset_state()

    def reset_state(self) -> None:
        self.state = "LOCKED"
        self.source = ""
        self.active_pose = None
        self.effective_until = self.hold_until


class EventCue:
    KEYS = {"id", "type", "window", "accept_events", "cooldown_sec", "max_fires", "fallback", "zone"}

    def __init__(self, spec: dict, length_sec: float):
        cid = str(spec.get("id") or "").strip()
        if not cid:
            raise ValueError("event cue missing non-empty 'id'")
        where = f"cues.{cid}"
        unknown = set(spec) - self.KEYS
        if unknown:
            raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
        self.id = cid
        self.type = "event"
        self.t_start, self.t_end = _parse_window(spec.get("window"), f"{where}.window")
        if self.t_end <= self.t_start or self.t_end > length_sec:
            raise ValueError(f"{where}.window: end ({self.t_end}) must be in ({self.t_start}, {length_sec}]")
        accept = spec.get("accept_events") or []
        if not isinstance(accept, list) or not accept:
            raise ValueError(f"{where}.accept_events: must be a non-empty list")
        self.accept_events = [str(e) for e in accept]
        self.cooldown_sec = float(spec.get("cooldown_sec", 2.5))
        if self.cooldown_sec < 0.0:
            raise ValueError(f"{where}.cooldown_sec: must be >= 0")
        self.max_fires = int(spec.get("max_fires", 3))
        if self.max_fires < 1:
            raise ValueError(f"{where}.max_fires: must be >= 1")
        self.zone = _parse_zone(spec.get("zone"), f"{where}.zone")
        fb = spec.get("fallback")
        if fb is None:
            self.fallback = None
        else:
            if not isinstance(fb, dict):
                raise ValueError(f"{where}.fallback: must be a mapping")
            fb_at = float(fb["at"])
            if fb_at < self.t_start or fb_at > self.t_end:
                raise ValueError(f"{where}.fallback.at ({fb_at}) outside window [{self.t_start}, {self.t_end}]")
            fb_event = str(fb.get("event") or self.accept_events[0])
            raw_dir = fb.get("dir", [0.0, 0.0, 0.0])
            if not isinstance(raw_dir, (list, tuple)) or len(raw_dir) != 3:
                raise ValueError(f"{where}.fallback.dir: expected [dx, dy, dz]")
            fb_dir = normalize_dir(float(raw_dir[0]), float(raw_dir[1]), float(raw_dir[2]))
            self.fallback = {"at": fb_at, "event": fb_event, "dir": fb_dir}
        self.reset_state()

    def reset_state(self) -> None:
        self.state = "LOCKED"
        self.fire_count = 0
        self.last_fire_time = None
        self.fallback_fired = False


class CueEngine:
    def __init__(self, path: str):
        self.path = path
        self._mtime = None
        self.settings: dict = {}
        self._safe_zone: dict[str, tuple[float, float]] | None = None
        self.cues: list = []
        self.performer_tracked: bool = False
        self.performer_pos: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self.current_pose: str = DEFAULT_SETTINGS["default_pose"]
        self.blocked_log: deque[BlockedNotice] = deque(maxlen=100)
        self._load()

    def _load(self) -> None:
        with open(self.path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if not isinstance(data, dict):
            raise ValueError("show_cues.yaml root must be a mapping")
        raw_settings = data.get("settings") or {}
        if not isinstance(raw_settings, dict):
            raise ValueError("settings must be a mapping")
        settings = dict(DEFAULT_SETTINGS)
        settings.update(raw_settings)
        settings["length_sec"] = float(settings["length_sec"])
        settings["stop_at_sec"] = float(settings["stop_at_sec"])
        settings["fps"] = int(settings["fps"])
        settings["default_pose"] = str(settings["default_pose"])
        settings["require_tracked"] = bool(settings["require_tracked"])
        if settings["length_sec"] <= 0.0:
            raise ValueError("settings.length_sec must be > 0")
        if not (0.0 < settings["stop_at_sec"] <= settings["length_sec"]):
            raise ValueError("settings.stop_at_sec must be in (0, length_sec]")
        if settings["fps"] <= 0:
            raise ValueError("settings.fps must be > 0")
        safe_zone = _parse_zone(settings.get("global_safe_zone"), "settings.global_safe_zone")

        raw_cues = data.get("cues") or []
        if not isinstance(raw_cues, list):
            raise ValueError("cues must be a list")
        cues = []
        seen_ids = set()
        for spec in raw_cues:
            if not isinstance(spec, dict):
                raise ValueError("each cue must be a mapping")
            ctype = str(spec.get("type", "")).lower()
            if ctype == "pose":
                cue = PoseCue(spec, settings["length_sec"])
            elif ctype == "event":
                cue = EventCue(spec, settings["length_sec"])
            else:
                raise ValueError(f"cue '{spec.get('id')}': unknown type '{ctype}' (use pose / event)")
            if cue.id in seen_ids:
                raise ValueError(f"duplicate cue id '{cue.id}'")
            seen_ids.add(cue.id)
            cues.append(cue)

        # Verify PoseCues do not have overlapping [t_arm, hold_until] intervals.
        pose_cues = sorted((c for c in cues if isinstance(c, PoseCue)), key=lambda c: c.t_arm)
        for prev, nxt in zip(pose_cues, pose_cues[1:]):
            if nxt.t_arm < prev.hold_until:
                raise ValueError(
                    f"overlapping pose cues '{prev.id}' [{prev.t_arm}, {prev.hold_until}] "
                    f"and '{nxt.id}' [{nxt.t_arm}, {nxt.hold_until}]"
                )

        self.settings = settings
        self._safe_zone = safe_zone
        self.cues = cues
        self.current_pose = settings["default_pose"]
        self._mtime = os.path.getmtime(self.path)

    def check_reload(self) -> str | None:
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            return None
        if m == self._mtime:
            return None
        try:
            self._load()
        except Exception as exc:
            self._mtime = m
            return f"cues: NOT reloaded, error in {os.path.basename(self.path)}: {exc}"
        return f"cues: reloaded {self.summary()}"

    def summary(self) -> str:
        items = ", ".join(f"{i + 1}:{c.id}({c.type})" for i, c in enumerate(self.cues))
        return f"[{items}] ({self.settings['length_sec']:.0f}s, stop {self.settings['stop_at_sec']:.2f}s)"

    def on_tracked(self, tracked: bool) -> None:
        self.performer_tracked = bool(tracked)

    def on_position(self, x: float, y: float, z: float) -> None:
        self.performer_pos = (float(x), float(y), float(z))

    def spatial_check(self, cue_zone: dict[str, tuple[float, float]] | None = None) -> str | None:
        if self.settings["require_tracked"] and not self.performer_tracked:
            return "untracked"
        if not _in_zone(self.performer_pos, self._safe_zone):
            return "safe_zone"
        if not _in_zone(self.performer_pos, cue_zone):
            return "cue_zone"
        return None
