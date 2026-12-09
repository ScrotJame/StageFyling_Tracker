"""60-second visual dry-run rehearsal sender (Step 1: 0% camera, 0% projector).

Streams a smooth 60 Hz performer path + hands + scripted poses/events into cue_director.py
(default port 9001) so you can watch and hear the full 60s TL_Show_60s show in Unity:

    python cue_director.py                            # terminal 1 (9001 -> 9000 Unity)
    python dry_run_rehearsal.py --scenario happy      # terminal 2 (live hits + noisy misfires)
    python dry_run_rehearsal.py --scenario blackout   # terminal 2 (zero gestures -> 3 fallbacks)
    python dry_run_rehearsal.py --scenario manual     # terminal 2 (hover only -> test hotkeys)
"""

import argparse
import math
import time

from cue_director import DEFAULT_LISTEN_PORT
from mock_performer_sender import STAGE_HALF_M, AutoAttitude, hand_positions
from stage_osc import DEFAULT_HOST, POSE_NONE, StageOscSender, clamp

SCENARIOS = ("happy", "blackout", "manual")

_HAPPY_EVENTS = (
    (22.0, "swipe2", 1.0, 0.0, 0.0),   # Portal noisy misfire (blocked)
    (40.0, "swipe2", 1.0, 0.2, 0.0),   # Valid swipe #1
    (40.6, "swipe2", 1.0, 0.2, 0.0),   # Rapid duplicate inside 2.5s cooldown (blocked)
    (46.0, "swipe2", -0.8, 0.5, 0.0),  # Valid swipe #2
    (55.0, "swipe2", 0.0, 1.0, 0.0),   # Outro noisy misfire (blocked)
)

_POSE_CURLS = {
    "open": (0.08, 0.08),
    "two_cupped": (0.48, 0.48),
    "fist": (0.90, 0.90),
    "v": (0.45, 0.45),
}


def rehearsal_frame(
    scenario: str,
    t: float,
    prev_t: float | None = None,
) -> tuple[bool, tuple[float, float, float], str, list[tuple[str, float, float, float]]]:
    """Deterministic frame for scenario at elapsed time t (seconds).

    Returns (tracked, (x, y, z), raw_pose, due_events). Any scheduled one-shot event at
    timestamp ev_t is emitted once when prev_t < ev_t <= t.
    """
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario '{scenario}' (use {', '.join(SCENARIOS)})")

    due_events: list[tuple[str, float, float, float]] = []

    if scenario == "happy":
        tracked = True
        if t < 1.5:
            x, y, z = -0.92, 0.0, 0.0
        elif t < 3.0:
            u = (t - 1.5) / 1.5
            x = -0.92 * (1.0 - u)
            y = 0.05 * math.sin(u * math.pi)
            z = 0.0
        else:
            dt = t - 3.0
            x = 0.45 * math.sin(dt * 0.45)
            y = 0.10 + 0.35 * math.sin(dt * 0.65)
            z = 0.25 * math.sin(dt * 0.30)

        if 1.0 <= t < 1.8 or 3.2 <= t < 4.0:
            raw_pose = "two_cupped"  # noisy intro / wing misfires (should be blocked)
        elif 7.5 <= t < 16.0:
            raw_pose = "two_cupped"  # valid live trigger in Space window [6, 11]
        elif 29.0 <= t < 33.5:
            raw_pose = "fist"        # valid live trigger in Ocean window [28, 32]
        elif 33.5 <= t < 37.0:
            raw_pose = "v"           # live upgrade to Orbit during active Ocean cue
        else:
            raw_pose = "open"

        if prev_t is not None:
            for ev_t, name, dx, dy, dz in _HAPPY_EVENTS:
                if prev_t < ev_t <= t:
                    due_events.append((name, dx, dy, dz))
        return tracked, (clamp(x), clamp(y), clamp(z)), raw_pose, due_events

    if scenario == "blackout":
        tracked = not ((10.0 <= t < 13.0) or (43.0 <= t < 45.0))
        x = 0.40 * math.sin(t * 0.45)
        y = 0.30 * math.sin(t * 0.70)
        z = 0.20 * math.sin(t * 0.30)
        return tracked, (clamp(x), clamp(y), clamp(z)), "open", due_events

    # scenario == "manual"
    x = 0.12 * math.sin(t * 0.40)
    y = 0.10 + 0.08 * math.sin(t * 0.70)
    z = 0.0
    return True, (clamp(x), clamp(y), clamp(z)), "open", due_events


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_LISTEN_PORT, help="CueDirector raw input port (default 9001)")
    p.add_argument("--rate", type=float, default=60.0, help="send rate in Hz")
    p.add_argument("--scenario", choices=SCENARIOS, default="happy")
    p.add_argument("--duration", type=float, default=61.0, help="run duration in seconds (0 = until Ctrl+C)")
    return p.parse_args()


def main():
    args = parse_args()
    osc = StageOscSender(args.host, args.port)
    auto = AutoAttitude()
    period = 1.0 / args.rate
    t0 = time.perf_counter()
    nxt = t0
    prev_t = -period
    prev_pos = (0.0, 0.0, 0.0)
    last_pose = None
    keep_alive_t = t0

    print(
        f"rehearsal ({args.scenario}) -> osc://{args.host}:{args.port}  "
        f"({args.rate:.0f} Hz, duration {args.duration:.0f}s)  Ctrl+C to quit",
        flush=True,
    )
    try:
        while True:
            now = time.perf_counter()
            t = now - t0
            if args.duration > 0.0 and t > args.duration:
                break
            tracked, (x, y, z), raw_pose, due_events = rehearsal_frame(args.scenario, t, prev_t)
            dt = max(t - prev_t, 1e-3)
            v_m = (
                (x - prev_pos[0]) / dt * STAGE_HALF_M[0],
                (y - prev_pos[1]) / dt * STAGE_HALF_M[1],
                (z - prev_pos[2]) / dt * STAGE_HALF_M[2],
            )
            pitch, yaw, roll = auto.update(v_m, dt)
            prev_t = t
            prev_pos = (x, y, z)

            if tracked:
                osc.pose6d(x, y, z, pitch, yaw, roll)
                osc.tracked(True)
            else:
                osc.tracked(False)

            cl, cr = _POSE_CURLS.get(raw_pose, (0.08, 0.08))
            left_p, right_p = hand_positions(t, (x, y, z), cl, cr)
            for side, (hx, hy, hz), c in (("left", left_p, cl), ("right", right_p, cr)):
                if tracked:
                    osc.hand(side, True, hx, hy, hz, c)
                else:
                    osc.hand(side, False)

            if raw_pose != last_pose:
                print(f"[{t:05.2f}s] send pose: {raw_pose}", flush=True)
                last_pose = raw_pose
            osc.pose(raw_pose)

            for name, dx, dy, dz in due_events:
                osc.event(name, dx, dy, dz)
                print(f"[{t:05.2f}s] send event: {name} ({dx:+.2f}, {dy:+.2f}, {dz:+.2f})", flush=True)

            if now - keep_alive_t >= 1.0:
                osc.keep_alive()
                keep_alive_t = now

            nxt += period
            delay = nxt - time.perf_counter()
            if delay > 0.0:
                time.sleep(delay)
            else:
                nxt = time.perf_counter()
    except KeyboardInterrupt:
        pass
    finally:
        osc.pose(POSE_NONE)
        osc.tracked(False)
        osc.hand("left", False)
        osc.hand("right", False)
        sock = getattr(osc.client, "_sock", None)
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


if __name__ == "__main__":
    main()
