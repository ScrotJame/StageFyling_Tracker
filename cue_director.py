"""Live OSC Gatekeeper Proxy & Master Show Clock (:9001 -> CueEngine -> :9000 Unity).

Raw trackers / rehearsal senders stream standard StageFlying OSC packets to --listen-port
(default 9001). Continuous motion packets (pos, pose6d, tracked, hand/left, hand/right) pass
straight through to Unity (--unity-port, default 9000). /stage/pose and /stage/event are gated
against show_cues.yaml using the show timecode (internal 30 Hz master clock or external
/show/timecode on the listen port).

    python cue_director.py                             # internal 30 Hz clock, single 60s run (--once)
    python cue_director.py --loop                      # loop 60s continuously (auto-resets cues)
    python cue_director.py --clock external            # chase /show/timecode arriving on :9001

Operator hotkeys (Windows console):
    Space : Pause / Resume internal clock (pausing stops /show/timecode so Unity OscTimecode pauses)
    R     : Reset show back to 00:00.0 and re-lock all cues
    1..9  : Manual override trigger for cue #1..#9 (bypasses window / zone / tracked)
    O     : Panic release -> force /stage/pose back to default_pose ("open")
    Q/Esc : Quit safely (sends /stage/pose "none")
"""

import argparse
import math
import os
import threading
import time

try:
    import msvcrt
except ImportError:  # pragma: no cover - non-Windows platforms
    msvcrt = None

from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import ThreadingOSCUDPServer

from cue_engine import CueEngine, OutAction
from stage_osc import (ADDR_EVENT, ADDR_HAND_LEFT, ADDR_HAND_RIGHT, ADDR_POS, ADDR_POSE6D,
                       ADDR_POSE_NAME, ADDR_TIMECODE, ADDR_TRACKED, DEFAULT_HOST, DEFAULT_PORT,
                       POSE_NONE, StageOscSender)

DEFAULT_LISTEN_PORT = 9001
DEFAULT_CUES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "show_cues.yaml")


def _safe_float(val, default: float = 0.0) -> float:
    try:
        v = float(val)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


class CueDirectorApp:
    def __init__(
        self,
        cues_path: str = DEFAULT_CUES,
        listen_host: str = DEFAULT_HOST,
        listen_port: int = DEFAULT_LISTEN_PORT,
        unity_host: str = DEFAULT_HOST,
        unity_port: int = DEFAULT_PORT,
        clock: str = "internal",
        loop: bool = False,
        quiet: bool = False,
    ):
        if clock not in ("internal", "external"):
            raise ValueError(f"clock must be 'internal' or 'external', got '{clock}'")
        self.engine = CueEngine(cues_path)
        self.listen_host = listen_host
        self.listen_port = int(listen_port)
        self.unity_host = unity_host
        self.unity_port = int(unity_port)
        self.clock = clock
        self.loop = bool(loop)
        self.quiet = bool(quiet)

        self.osc = StageOscSender(self.unity_host, self.unity_port)
        self._lock = threading.Lock()
        self._server: ThreadingOSCUDPServer | None = None
        self._server_thread: threading.Thread | None = None

        now = time.perf_counter()
        self._t0 = now
        self._start_sec = 0.0
        self.current_t = 0.0
        self.paused = False
        self.finished = False
        self._last_tc_sent: float | None = None
        self._last_keepalive: float | None = None
        self._last_block_key: tuple[str, str, str] | None = None

    def _log(self, text: str) -> None:
        if not self.quiet:
            print(text, flush=True)

    def _emit_actions(self, actions: list[OutAction]) -> None:
        for act in actions:
            if act.kind == "pose":
                self.osc.pose(act.name)
                self._log(f"[{self.current_t:05.2f}s] POSE -> {act.name} ({act.reason})")
            elif act.kind == "event":
                dx, dy, dz = act.direction
                self.osc.event(act.name, dx, dy, dz)
                self._log(
                    f"[{self.current_t:05.2f}s] EVENT -> {act.name} "
                    f"({dx:+.2f}, {dy:+.2f}, {dz:+.2f}) ({act.reason})"
                )

    # ---- OSC handlers (invoked on server worker threads) ----

    def _on_pos(self, _addr, *args) -> None:
        if len(args) < 3:
            return
        x, y, z = _safe_float(args[0]), _safe_float(args[1]), _safe_float(args[2])
        with self._lock:
            self.engine.on_position(x, y, z)
            self.osc.pos(x, y, z)

    def _on_pose6d(self, _addr, *args) -> None:
        if len(args) < 6:
            return
        vals = [_safe_float(a) for a in args[:6]]
        with self._lock:
            self.engine.on_position(vals[0], vals[1], vals[2])
            self.osc.pose6d(*vals)

    def _on_tracked(self, _addr, *args) -> None:
        if not args:
            return
        tracked = bool(int(_safe_float(args[0], 0.0)))
        with self._lock:
            self.engine.on_tracked(tracked)
            self.osc.tracked(tracked)

    def _on_hand(self, addr, *args) -> None:
        if len(args) < 5:
            return
        payload = [
            int(_safe_float(args[0], 0.0)),
            _safe_float(args[1]),
            _safe_float(args[2]),
            _safe_float(args[3]),
            _safe_float(args[4]),
        ]
        with self._lock:
            self.osc.client.send_message(addr, payload)

    def _on_pose_name(self, _addr, *args) -> None:
        if not args:
            return
        name = str(args[0])
        with self._lock:
            if self.finished:
                return
            actions, blocked = self.engine.on_pose(self.current_t, name)
            self._emit_actions(actions)
            if blocked is not None:
                key = (blocked.kind, blocked.name, blocked.reason)
                if key != self._last_block_key:
                    self._last_block_key = key
                    self._log(f"[{self.current_t:05.2f}s] BLOCKED pose '{blocked.name}' ({blocked.reason})")

    def _on_event(self, _addr, *args) -> None:
        if not args:
            return
        name = str(args[0])
        dx = _safe_float(args[1]) if len(args) > 1 else 0.0
        dy = _safe_float(args[2]) if len(args) > 2 else 0.0
        dz = _safe_float(args[3]) if len(args) > 3 else 0.0
        with self._lock:
            if self.finished:
                return
            actions, blocked = self.engine.on_event(self.current_t, name, dx, dy, dz)
            self._emit_actions(actions)
            if blocked is not None:
                self._log(f"[{self.current_t:05.2f}s] BLOCKED event '{blocked.name}' ({blocked.reason})")

    def _on_timecode(self, _addr, *args) -> None:
        if self.clock != "external" or not args:
            return
        t = _safe_float(args[0], -1.0)
        if t < 0.0:
            return
        with self._lock:
            if self.finished:
                return
            fps = self.engine.settings["fps"]
            stop_at = self.engine.settings["stop_at_sec"]
            if not self.loop and t >= stop_at:
                t = stop_at
                self.current_t = t
                self._emit_actions(self.engine.step(t))
                self.osc.pose(self.engine.settings["default_pose"])
                self.osc.timecode(t, fps)
                self.finished = True
                self._log(
                    f"[{stop_at:05.2f}s] SHOW FINISHED (--once stopped at {stop_at:.2f}s; "
                    f"Unity OscTimecode will pause cleanly)"
                )
                return
            self.current_t = t
            self._emit_actions(self.engine.step(t))
            self.osc.timecode(t, fps)

    # ---- Lifecycle & clock loop ----

    def start_server(self) -> None:
        disp = Dispatcher()
        disp.map(ADDR_POS, self._on_pos)
        disp.map(ADDR_POSE6D, self._on_pose6d)
        disp.map(ADDR_TRACKED, self._on_tracked)
        disp.map(ADDR_HAND_LEFT, self._on_hand)
        disp.map(ADDR_HAND_RIGHT, self._on_hand)
        disp.map(ADDR_POSE_NAME, self._on_pose_name)
        disp.map(ADDR_EVENT, self._on_event)
        disp.map(ADDR_TIMECODE, self._on_timecode)
        self._server = ThreadingOSCUDPServer((self.listen_host, self.listen_port), disp)
        self.listen_port = self._server.server_address[1]
        self._server_thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._server_thread.start()

    def stop_server(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
            self._server_thread = None
        sock = getattr(self.osc.client, "_sock", None)
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def reset_clock(self, now: float, start_sec: float = 0.0) -> None:
        with self._lock:
            self._t0 = now
            self._start_sec = float(start_sec)
            self.current_t = float(start_sec)
            self.paused = False
            self.finished = False
            self._last_tc_sent = None
            self._last_keepalive = now
            self._last_block_key = None
            actions = self.engine.reset()
            self._emit_actions(actions)

    def tick(self, now: float) -> bool:
        with self._lock:
            if self.finished:
                return False
            fps = self.engine.settings["fps"]
            length = self.engine.settings["length_sec"]
            stop_at = self.engine.settings["stop_at_sec"]

            if self.clock == "internal" and not self.paused:
                t = self._start_sec + (now - self._t0)
                if not self.loop and t >= stop_at:
                    self.current_t = stop_at
                    self._emit_actions(self.engine.step(stop_at))
                    default_pose = self.engine.settings["default_pose"]
                    self.osc.pose(default_pose)
                    self.osc.timecode(stop_at, fps)
                    self.finished = True
                    self._log(
                        f"[{stop_at:05.2f}s] SHOW FINISHED (--once stopped at {stop_at:.2f}s; "
                        f"Unity OscTimecode will pause cleanly)"
                    )
                    return False
                if self.loop and t >= length:
                    t %= length
                    self._start_sec = t
                    self._t0 = now
                self.current_t = t
                self._emit_actions(self.engine.step(t))
                period = 1.0 / fps
                if self._last_tc_sent is None or (now - self._last_tc_sent) >= period - 1e-4:
                    self.osc.timecode(t, fps)
                    self._last_tc_sent = now

            if self._last_keepalive is None or (now - self._last_keepalive) >= 1.0:
                self._last_keepalive = now
                msg = self.engine.check_reload()
                if msg:
                    self._log(msg)
                self.osc.keep_alive()
                self.osc.pose(self.engine.current_pose)
                tag = " [PAUSED]" if self.paused else ""
                self._log(self.engine.status_line(self.current_t) + tag)
            return True

    def handle_key(self, ch: str, now: float) -> bool:
        if not ch:
            return True
        if ch in ("q", "Q", "\x1b"):
            return False
        if ch == " ":
            with self._lock:
                if self.clock == "internal":
                    if not self.paused:
                        self._start_sec = self.current_t
                        self.paused = True
                        self._log(f"[{self.current_t:05.2f}s] PAUSED (timecode stopped)")
                    else:
                        self._t0 = now
                        self.paused = False
                        self._log(f"[{self.current_t:05.2f}s] RESUMED")
            return True
        if ch in ("r", "R"):
            self.reset_clock(now, start_sec=0.0)
            with self._lock:
                if self.clock == "internal":
                    self.osc.timecode(0.0, self.engine.settings["fps"])
            self._log("[00.00s] RESET show to 00:00.0")
            return True
        if ch in ("o", "O"):
            with self._lock:
                actions = self.engine.panic_open(self.current_t)
                self._emit_actions(actions)
                self.osc.client.send_message(ADDR_POSE_NAME, self.engine.settings["default_pose"])
            self._log(f"[{self.current_t:05.2f}s] PANIC OPEN")
            return True
        if "1" <= ch <= "9":
            idx = int(ch)
            with self._lock:
                actions = self.engine.manual_trigger(self.current_t, idx)
                self._emit_actions(actions)
            return True
        return True


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cues", default=DEFAULT_CUES, help="cue script YAML (hot reloaded)")
    p.add_argument("--listen-host", default=DEFAULT_HOST)
    p.add_argument("--listen-port", type=int, default=DEFAULT_LISTEN_PORT, help="raw OSC input port (default 9001)")
    p.add_argument("--unity-host", default=DEFAULT_HOST)
    p.add_argument("--unity-port", type=int, default=DEFAULT_PORT, help="Unity OSC output port (default 9000)")
    p.add_argument("--clock", choices=("internal", "external"), default="internal")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="single run stopping cleanly at stop_at_sec (default)")
    mode.add_argument("--loop", action="store_true", help="loop continuously over length_sec")
    p.add_argument("--start", type=float, default=0.0, help="start time in seconds")
    p.add_argument("--no-input", action="store_true", help="disable console keyboard hotkeys")
    return p.parse_args()


def main():
    args = parse_args()
    app = CueDirectorApp(
        cues_path=args.cues,
        listen_host=args.listen_host,
        listen_port=args.listen_port,
        unity_host=args.unity_host,
        unity_port=args.unity_port,
        clock=args.clock,
        loop=args.loop,
    )
    app.start_server()
    now = time.perf_counter()
    app.reset_clock(now, start_sec=args.start)
    print(
        f"CueDirector osc://{app.listen_host}:{app.listen_port} -> osc://{app.unity_host}:{app.unity_port}  "
        f"clock={app.clock}  mode={'loop' if app.loop else 'once'}",
        flush=True,
    )
    print(f"cues: {app.engine.summary()}", flush=True)
    if not args.no_input and msvcrt is not None:
        print("Hotkeys: [Space] Pause/Resume  [R] Reset  [1-9] Manual Cue  [O] Panic Open  [Q/Esc] Quit", flush=True)
    try:
        while True:
            now = time.perf_counter()
            if not args.no_input and msvcrt is not None:
                while msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if not app.handle_key(ch, now):
                        return
            if not app.tick(now):
                if not args.no_input and msvcrt is not None:
                    print("Finished. Press [R] to replay or [Q/Esc] to exit.", flush=True)
                    while True:
                        if msvcrt.kbhit():
                            ch = msvcrt.getwch()
                            if ch in ("r", "R"):
                                app.handle_key(ch, time.perf_counter())
                                break
                            if ch in ("q", "Q", "\x1b"):
                                return
                        time.sleep(0.02)
                else:
                    return
            time.sleep(0.005)
    except KeyboardInterrupt:
        pass
    finally:
        app.osc.pose(POSE_NONE)
        app.stop_server()


if __name__ == "__main__":
    main()
