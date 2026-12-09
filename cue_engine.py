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
    if not (math.isfinite(dx) and math.isfinite(dy) and math.isfinite(dz)):
        return (0.0, 0.0, 0.0)
    n = math.hypot(dx, dy, dz)
    if n < 1e-9 or not math.isfinite(n):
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
        if not (lo <= coords[axis] <= hi):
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
        self._initialized: bool = False
        self._last_t: float | None = None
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

    def _record_block(self, t: float, kind: str, name: str, reason: str) -> BlockedNotice:
        notice = BlockedNotice(t=t, kind=kind, name=name, reason=reason)
        self.blocked_log.append(notice)
        return notice

    def _active_pose_cue(self) -> PoseCue | None:
        for cue in self.cues:
            if isinstance(cue, PoseCue) and cue.state == "ACTIVE":
                return cue
        return None

    def reset(self) -> list[OutAction]:
        for cue in self.cues:
            cue.reset_state()
        self._last_t = None
        default_pose = self.settings["default_pose"]
        if self.current_pose != default_pose:
            self.current_pose = default_pose
            return [OutAction("pose", default_pose, reason="reset")]
        return []

    def step(self, t: float) -> list[OutAction]:
        actions: list[OutAction] = []
        default_pose = self.settings["default_pose"]

        if self._last_t is not None and t < self._last_t - 1.0:
            actions.extend(self.reset())
        self._last_t = t

        if not self._initialized:
            self._initialized = True
            self.current_pose = default_pose
            if not any(a.kind == "pose" and a.name == default_pose for a in actions):
                actions.append(OutAction("pose", default_pose, reason="default"))

        for cue in self.cues:
            if isinstance(cue, PoseCue):
                if cue.state == "ACTIVE":
                    if t >= cue.effective_until:
                        cue.state = "DONE"
                        cue.active_pose = None
                        if self._active_pose_cue() is None and self.current_pose != default_pose:
                            self.current_pose = default_pose
                            actions.append(OutAction("pose", default_pose, reason=f"release:{cue.id}"))
                elif cue.state == "LOCKED":
                    if t >= cue.hold_until:
                        cue.state = "DONE"
                    elif t >= cue.t_arm:
                        cue.state = "ARMED"
                if cue.state == "ARMED":
                    if t >= cue.hold_until:
                        cue.state = "DONE"
                    elif t >= cue.t_fallback and cue.fallback_pose is not None:
                        cue.state = "ACTIVE"
                        cue.source = "fallback"
                        cue.active_pose = cue.fallback_pose
                        cue.effective_until = cue.hold_until
                        if self.current_pose != cue.fallback_pose:
                            self.current_pose = cue.fallback_pose
                            actions.append(OutAction("pose", cue.fallback_pose, reason=f"fallback:{cue.id}"))
            elif isinstance(cue, EventCue):
                if t < cue.t_start:
                    cue.state = "LOCKED"
                elif t >= cue.t_end:
                    if (cue.state == "ARMED" and cue.fallback is not None and not cue.fallback_fired
                            and cue.fire_count == 0 and t >= cue.fallback["at"]):
                        cue.fallback_fired = True
                        cue.fire_count += 1
                        cue.last_fire_time = t
                        actions.append(OutAction(
                            "event",
                            cue.fallback["event"],
                            cue.fallback["dir"],
                            reason=f"fallback:{cue.id}",
                        ))
                    cue.state = "DONE"
                else:
                    cue.state = "ARMED"
                    if (cue.fallback is not None and not cue.fallback_fired
                            and cue.fire_count == 0 and t >= cue.fallback["at"]):
                        cue.fallback_fired = True
                        cue.fire_count += 1
                        cue.last_fire_time = t
                        actions.append(OutAction(
                            "event",
                            cue.fallback["event"],
                            cue.fallback["dir"],
                            reason=f"fallback:{cue.id}",
                        ))
        return actions

    def on_pose(self, t: float, name: str) -> tuple[list[OutAction], BlockedNotice | None]:
        name = str(name)
        default_pose = self.settings["default_pose"]

        # Neutral poses ("open" / "none") only release a live-mode cue; in latch mode they are ignored.
        if name in (default_pose, "none"):
            active = self._active_pose_cue()
            if active is not None and active.hold_mode == "live" and active.source == "live":
                active.state = "ARMED" if t < active.hold_until else "DONE"
                active.active_pose = None
                if self.current_pose != default_pose:
                    self.current_pose = default_pose
                    return [OutAction("pose", default_pose, reason=f"release_live:{active.id}")], None
            return [], None

        target = None
        for cue in self.cues:
            if not isinstance(cue, PoseCue):
                continue
            if cue.state == "ACTIVE" and t < cue.effective_until and name in cue.accept_poses:
                target = cue
                break
            if cue.state in ("LOCKED", "ARMED") and cue.t_arm <= t < cue.hold_until and name in cue.accept_poses:
                target = cue
                break

        if target is None:
            return [], self._record_block(t, "pose", name, "outside_window")

        spatial_err = self.spatial_check(target.zone)
        if spatial_err is not None:
            return [], self._record_block(t, "pose", name, spatial_err)

        target.state = "ACTIVE"
        target.source = "live"
        target.active_pose = name
        target.effective_until = max(target.effective_until, target.hold_until)
        if self.current_pose != name:
            self.current_pose = name
            return [OutAction("pose", name, reason=f"live:{target.id}")], None
        return [], None

    def on_event(
        self,
        t: float,
        name: str,
        dx: float = 0.0,
        dy: float = 0.0,
        dz: float = 0.0,
    ) -> tuple[list[OutAction], BlockedNotice | None]:
        name = str(name)
        target = None
        for cue in self.cues:
            if isinstance(cue, EventCue) and cue.t_start <= t < cue.t_end and name in cue.accept_events:
                target = cue
                break

        if target is None:
            return [], self._record_block(t, "event", name, "outside_window")

        spatial_err = self.spatial_check(target.zone)
        if spatial_err is not None:
            return [], self._record_block(t, "event", name, spatial_err)

        if target.fire_count >= target.max_fires:
            return [], self._record_block(t, "event", name, "max_fires")

        if target.last_fire_time is not None and (t - target.last_fire_time) < target.cooldown_sec:
            return [], self._record_block(t, "event", name, "cooldown")

        direction = normalize_dir(float(dx), float(dy), float(dz))
        target.state = "ARMED"
        target.fire_count += 1
        target.last_fire_time = t
        return [OutAction("event", name, direction, reason=f"live:{target.id}")], None

    def manual_trigger(self, t: float, index_1based: int) -> list[OutAction]:
        if index_1based < 1 or index_1based > len(self.cues):
            return []
        cue = self.cues[index_1based - 1]
        if isinstance(cue, PoseCue):
            for other in self.cues:
                if isinstance(other, PoseCue) and other is not cue and other.state == "ACTIVE":
                    other.state = "DONE"
                    other.active_pose = None
            pose_name = cue.fallback_pose or cue.accept_poses[0]
            cue.state = "ACTIVE"
            cue.source = "manual"
            cue.active_pose = pose_name
            cue.effective_until = max(cue.hold_until, t + 5.0)
            self.current_pose = pose_name
            return [OutAction("pose", pose_name, reason=f"manual:{cue.id}")]
        if isinstance(cue, EventCue):
            ev_name = cue.fallback["event"] if cue.fallback else cue.accept_events[0]
            ev_dir = cue.fallback["dir"] if cue.fallback else (0.0, 0.0, 0.0)
            cue.fire_count += 1
            cue.last_fire_time = t
            return [OutAction("event", ev_name, ev_dir, reason=f"manual:{cue.id}")]
        return []

    def panic_open(self, t: float) -> list[OutAction]:
        default_pose = self.settings["default_pose"]
        for cue in self.cues:
            if isinstance(cue, PoseCue) and cue.state == "ACTIVE":
                cue.state = "DONE"
                cue.active_pose = None
        if self.current_pose != default_pose:
            self.current_pose = default_pose
            return [OutAction("pose", default_pose, reason="panic_open")]
        return []

    def status_line(self, t: float) -> str:
        mm = int(t // 60)
        ss = t % 60.0
        parts = []
        for idx, cue in enumerate(self.cues, 1):
            tag = cue.state
            if isinstance(cue, PoseCue) and cue.state == "ACTIVE":
                tag = f"ACTIVE({cue.source}:{cue.active_pose})"
            elif isinstance(cue, EventCue) and cue.fire_count > 0:
                tag = f"{cue.state}({cue.fire_count}/{cue.max_fires})"
            parts.append(f"{idx}:{cue.id}={tag}")
        trk = "TRK" if self.performer_tracked else "NO-TRK"
        return f"{mm:02d}:{ss:05.2f} | {trk} | pose={self.current_pose} | " + "  ".join(parts)
