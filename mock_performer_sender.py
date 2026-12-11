"""Test without a webcam: sends a smooth flight path (Lissajous figure) with added
sensor-like jitter as /stage/performer/pose6d, so the Unity filter and VFX can be
tuned at the desk.

    python mock_performer_sender.py                # 60 Hz, mild jitter
    python mock_performer_sender.py --jitter 0     # perfectly clean signal
    python mock_performer_sender.py --dropout 0.05 # randomly lose tracking 5 % of frames
    python mock_performer_sender.py --path vertical             # rise / sink, body upright
    python mock_performer_sender.py --attitude upright          # always upright
    python mock_performer_sender.py --attitude flying           # always horizontal (old behaviour)
    python mock_performer_sender.py --pose cycle                # /stage/pose: open -> fist -> v
    python mock_performer_sender.py --pose rock                 # any pose name from gestures.yaml
    python mock_performer_sender.py --swipe-every 5             # event swipe2: right, up, left, down, ...
    python mock_performer_sender.py --swipe-every 5 --swipe-event my_swipe
    python mock_performer_sender.py --hands                     # two hands + curl, pose two_cupped
    python mock_performer_sender.py --hands --hands-period 8    # faster curl cycle
    python mock_performer_sender.py --hands --curl-unknown      # curl = -1 like tracker_stage_projector.py

--hands simulates the two hands of the hand tracker: /stage/hand/left and /stage/hand/right
(tracked, x, y, z, curl) on both sides of the flight path (the performer = their midpoint, as
tracker_mediapipe_hand.py does), with a curl cycle: open -> both cupped (pose "two_cupped", the
asteroids levitate) -> right fist ("fist") -> open. The pose is derived from the curls with the
gestures.yaml thresholds and replaces --pose.

--attitude auto (default) mirrors PerformerMotion's rule for position-only trackers:
upright while hovering or moving mostly vertically, horizontal (head first) when
flying across the stage, smoothly blended in between.
"""

import argparse
import math
import random
import time

from stage_osc import (DEFAULT_HOST, DEFAULT_PORT, POSE_NONE, StageOscSender, clamp, matrix_from_unity_euler,
                       unity_euler_from_matrix, CURL_UNKNOWN)

LEGACY_POSES = {"free": "open", "gather": "fist", "orbit": "v"}  # old --gesture values
POSE_CYCLE = ("open", "fist", "v")

# Normalised units -> metres (half of the 12 x 8 x 6 m stage minus margins), only used to
# judge speeds in the attitude rule the same way Unity does.
STAGE_HALF_M = (5.5, 3.5, 2.5)


def _smoothstep(a, b, x):
    t = clamp((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _lerp_angle(a, b, t):
    d = (b - a + 180.0) % 360.0 - 180.0
    return a + d * t


def _move_towards_angle(a, b, step):
    d = (b - a + 180.0) % 360.0 - 180.0
    return b if abs(d) <= step else a + math.copysign(step, d)


class AutoAttitude:
    """Port of PerformerMotion.VelocityFacing (Unity): keep the two in step."""

    HOVER, FLY = 0.25, 0.9           # m/s
    VERT0, VERT1 = 0.65, 0.9         # |vy| / speed (about 40 .. 64 deg off horizontal)
    MAX_PITCH = 45.0
    SMOOTH = 0.35                    # s
    HEADING_RATE, FACE_RATE = 8.0, 60.0

    def __init__(self):
        self.heading = 0.0
        self.upright = 1.0

    def update(self, v, dt):
        """v = velocity in m/s (stage frame). Returns (pitch, yaw, roll) degrees."""
        h = math.hypot(v[0], v[2])
        s = math.sqrt(h * h + v[1] * v[1])
        vertical = _smoothstep(self.VERT0, self.VERT1, abs(v[1]) / s) if s > 1e-3 else 0.0
        slow = 1.0 - _smoothstep(self.HOVER, self.FLY, s)
        target = max(vertical, slow)
        self.upright += (target - self.upright) * (1.0 - math.exp(-dt / self.SMOOTH))
        if h > 0.2:
            k = (1.0 - self.upright) * (1.0 - math.exp(-dt * self.HEADING_RATE))
            self.heading = _lerp_angle(self.heading, math.degrees(math.atan2(v[0], v[2])), k)
        if self.upright > 0.5:  # standing in the air: turn to face the audience
            self.heading = _move_towards_angle(self.heading, 180.0, self.FACE_RATE * self.upright * dt)
        flight = clamp(-math.degrees(math.atan2(v[1], max(h, 1e-3))), -self.MAX_PITCH, self.MAX_PITCH)
        flight *= _smoothstep(0.05, self.HOVER, s)
        pitch = flight + (-90.0 - flight) * self.upright
        self.heading = (self.heading + 180.0) % 360.0 - 180.0
        return pitch, self.heading, 0.0


def upright_attitude(vx_m):
    """Upright, chest to the audience, leaning sideways into horizontal motion (max 20 deg)."""
    lean = math.radians(clamp(-vx_m * 12.0, -20.0, 20.0))
    c, s_ = math.cos(lean), math.sin(lean)
    rz = [[c, -s_, 0.0], [s_, c, 0.0], [0.0, 0.0, 1.0]]  # world roll about the camera axis
    m = matrix_from_unity_euler(-90.0, 180.0, 0.0)
    return unity_euler_from_matrix([[sum(rz[i][k] * m[k][j] for k in range(3)) for j in range(3)] for i in range(3)])


def path(name, t):
    """Position and velocity (normalised units, per second of path time)."""
    if name == "vertical":  # elevator-like rise and sink with a small drift
        x, vx = 0.20 * math.sin(t * 0.35), 0.20 * 0.35 * math.cos(t * 0.35)
        y, vy = 0.80 * math.sin(t * 0.70), 0.80 * 0.70 * math.cos(t * 0.70)
        z, vz = 0.15 * math.sin(t * 0.25 + 1.0), 0.15 * 0.25 * math.cos(t * 0.25 + 1.0)
    else:  # lissajous
        x, vx = 0.75 * math.sin(t * 0.50), 0.75 * 0.50 * math.cos(t * 0.50)
        y, vy = 0.55 * math.sin(t * 0.85 + 0.6), 0.55 * 0.85 * math.cos(t * 0.85 + 0.6)
        z, vz = 0.50 * math.sin(t * 0.30 + 1.3), 0.50 * 0.30 * math.cos(t * 0.30 + 1.3)
    return (x, y, z), (vx, vy, vz)


CUPPED_BAND = (0.24, 0.72)  # same as gestures.yaml poses.cupped.curl
# Curl cycle for --hands: (phase 0..1, left curl, right curl), smoothly interpolated.
HAND_CURL_KEYS = ((0.00, 0.08, 0.08), (0.25, 0.08, 0.08), (0.33, 0.48, 0.50), (0.65, 0.48, 0.50),
                  (0.72, 0.10, 0.92), (0.88, 0.10, 0.92), (0.96, 0.08, 0.08), (1.00, 0.08, 0.08))


def hand_curls(t, period):
    """(left curl, right curl) at time t for the --hands curl cycle (smoothstep between keys)."""
    ph = (t / period) % 1.0
    for (p0, l0, r0), (p1, l1, r1) in zip(HAND_CURL_KEYS, HAND_CURL_KEYS[1:]):
        if ph <= p1:
            k = _smoothstep(p0, p1, ph) if p1 > p0 else 1.0
            wob = 0.03 * math.sin(t * 2.3)  # a living hand never holds perfectly still
            return clamp(l0 + (l1 - l0) * k + wob, 0.0, 1.0), clamp(r0 + (r1 - r0) * k - wob, 0.0, 1.0)
    return HAND_CURL_KEYS[-1][1], HAND_CURL_KEYS[-1][2]


def hands_pose(cl, cr):
    """Pose name the tracker would send for these curls (gestures.yaml thresholds)."""
    lo, hi = CUPPED_BAND
    if lo <= cl <= hi and lo <= cr <= hi:
        return "two_cupped"
    return "open" if cr < lo else "fist" if cr > hi else "cupped"


def hand_positions(t, centre, cl, cr):
    """Left / right hand (x, y, z) around the performer point; cupped hands come closer (a ball)."""
    x, y, z = centre
    spread_l = 0.30 - 0.10 * clamp(cl * 2.0, 0.0, 1.0) + 0.05 * math.sin(t * 1.3)
    spread_r = 0.30 - 0.10 * clamp(cr * 2.0, 0.0, 1.0) + 0.05 * math.sin(t * 1.1 + 0.8)
    dy = 0.08 * math.sin(t * 0.9)
    dz = 0.05 * math.sin(t * 0.7)
    left = (clamp(x - spread_l), clamp(y + dy), clamp(z + dz))
    right = (clamp(x + spread_r), clamp(y - dy), clamp(z - dz))
    return left, right


class MockView:
    """Front view of the stage (x right, y up) with the path, drawn with OpenCV (demo only)."""

    W, H = 960, 540

    def __init__(self):
        import cv2  # only needed for --view
        import numpy as np
        self.cv2, self.np = cv2, np
        self.trail = []
        self.frame = 0
        cv2.namedWindow("StageFlying mock tracker", cv2.WINDOW_AUTOSIZE)

    def draw(self, x, y, z, pitch, yaw, roll, tracked):
        self.frame += 1
        if self.frame % 2:  # 30 fps is plenty for the window
            return True
        cv2, np = self.cv2, self.np
        img = np.full((self.H, self.W, 3), 18, np.uint8)
        x0, y0, x1, y1 = 60, 50, self.W - 60, self.H - 80
        cv2.rectangle(img, (x0, y0), (x1, y1), (90, 90, 90), 1)
        for gx in range(1, 6):
            xx = x0 + (x1 - x0) * gx // 6
            cv2.line(img, (xx, y0), (xx, y1), (40, 40, 40), 1)
        px = int((x + 1) * 0.5 * (x1 - x0) + x0)
        py = int((1 - (y + 1) * 0.5) * (y1 - y0) + y0)
        self.trail.append((px, py))
        self.trail = self.trail[-90:]
        for i in range(1, len(self.trail)):
            c = int(60 + 180 * i / len(self.trail))
            cv2.line(img, self.trail[i - 1], self.trail[i], (c, c // 2, 0), 2)
        r = int(16 + 10 * (1 - z) * 0.5)  # nearer = bigger
        col = (60, 220, 255) if tracked else (60, 60, 255)
        cv2.circle(img, (px, py), r, col, -1)
        # body axis (head direction) projected on the front view
        m = matrix_from_unity_euler(pitch, yaw, roll)
        hx, hy = m[0][2], m[1][2]
        L = 3.2 * r
        cv2.line(img, (int(px - hx * L * 0.5), int(py + hy * L * 0.5)),
                 (int(px + hx * L * 0.5), int(py - hy * L * 0.5)), col, 4, cv2.LINE_AA)
        cv2.circle(img, (int(px + hx * L * 0.5), int(py - hy * L * 0.5)), max(4, r // 3), (255, 255, 255), -1)
        cv2.putText(img, "MOCK TRACKER - simulated flight path (webcam/ArUco test pending)", (20, self.H - 48),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1, cv2.LINE_AA)
        cv2.putText(img, f"x {x:+.2f}  y {y:+.2f}  z {z:+.2f}  pitch {pitch:+.0f}  {'UPRIGHT' if hy > 0.7 else 'flying'}"
                         f"   {'TRACKED' if tracked else 'LOST'}",
                    (20, self.H - 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 1, cv2.LINE_AA)
        cv2.imshow("StageFlying mock tracker", img)
        return cv2.waitKey(1) != 27  # Esc closes


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--rate", type=float, default=60.0)
    p.add_argument("--speed", type=float, default=1.0, help="path speed multiplier")
    p.add_argument("--jitter", type=float, default=0.01, help="position noise, normalised units")
    p.add_argument("--angle-jitter", type=float, default=1.0, help="angle noise, degrees")
    p.add_argument("--dropout", type=float, default=0.0, help="probability of a lost frame")
    p.add_argument("--path", choices=("lissajous", "vertical"), default="lissajous",
                   help="lissajous: wide figure across the stage; vertical: rise and sink with small drift")
    p.add_argument("--attitude", choices=("auto", "flying", "upright"), default="auto",
                   help="auto: upright when hovering / moving vertically, horizontal when flying across "
                        "(default); flying: always horizontal (old behaviour); upright: always upright")
    p.add_argument("--pose", "--gesture", dest="pose", default="open",
                   help="pose name sent as /stage/pose (any name from gestures.yaml); cycle = open -> fist -> v")
    p.add_argument("--pose-period", "--gesture-period", dest="pose_period", type=float, default=8.0,
                   help="seconds per pose with --pose cycle")
    p.add_argument("--swipe-every", type=float, default=0.0,
                   help="send a swipe /stage/event every N seconds (right, up, left, down, ...); 0 = never")
    p.add_argument("--swipe-event", default="swipe2", help="event name used by --swipe-every")
    p.add_argument("--hands", action="store_true",
                   help="also send /stage/hand/left + /stage/hand/right with a curl cycle; the pose follows "
                        "the curls (open -> two_cupped -> fist) and replaces --pose")
    p.add_argument("--hands-period", type=float, default=12.0, help="seconds per --hands curl cycle")
    p.add_argument("--curl-unknown", action="store_true",
                   help="with --hands: send curl = -1 (CURL_UNKNOWN) like the projector body tracker")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--view", action="store_true",
                   help="open a 'StageFlying mock tracker' window (front view of the path, for the demo video)")
    args = p.parse_args()
    if args.curl_unknown and not args.hands:
        p.error("--curl-unknown needs --hands")
    view = MockView() if args.view else None

    osc = StageOscSender(args.host, args.port)
    period = 1.0 / args.rate
    t0 = time.perf_counter()
    nxt = t0
    auto = AutoAttitude()
    fixed_pose = None if args.pose == "cycle" else LEGACY_POSES.get(args.pose, args.pose)
    last_pose, keep_alive_t = None, t0
    swipes = (((1.0, 0.0), "right"), ((0.0, 1.0), "up"), ((-1.0, 0.0), "left"), ((0.0, -1.0), "down"))
    swipe_n, swipe_t = 0, t0
    print(f"mock performer -> osc://{args.host}:{args.port}  ({args.rate:.0f} Hz, path {args.path}, "
          f"attitude {args.attitude}{', two hands' if args.hands else ''})  Ctrl+C to quit")
    try:
        while True:
            t = (time.perf_counter() - t0) * args.speed
            (x, y, z), (vx, vy, vz) = path(args.path, t)
            if args.attitude == "flying":
                # derivative of the path -> bank into turns and dive when descending
                pitch = clamp(-vy * 60.0, -45.0, 45.0)
                yaw = math.degrees(math.atan2(vx, 0.35))
                roll = clamp(-vx * 50.0, -40.0, 40.0)
            else:
                v_m = (vx * args.speed * STAGE_HALF_M[0], vy * args.speed * STAGE_HALF_M[1],
                       vz * args.speed * STAGE_HALF_M[2])
                if args.attitude == "upright":
                    pitch, yaw, roll = upright_attitude(v_m[0])
                else:
                    pitch, yaw, roll = auto.update(v_m, period)

            j, aj = args.jitter, args.angle_jitter
            visible = random.random() >= args.dropout
            if visible:
                osc.pose6d(
                    clamp(x + random.gauss(0, j)), clamp(y + random.gauss(0, j)), clamp(z + random.gauss(0, j)),
                    pitch + random.gauss(0, aj), yaw + random.gauss(0, aj), roll + random.gauss(0, aj),
                )
                osc.tracked(True)
            else:
                osc.tracked(False)
            now = time.perf_counter()
            hand_pose = None
            if args.hands:  # two hands around the performer point (its midpoint), curl cycle
                th = now - t0
                cl, cr = hand_curls(th, args.hands_period)
                for side, (hx, hy, hz), c in zip(("left", "right"), hand_positions(t, (x, y, z), cl, cr), (cl, cr)):
                    if visible:
                        curl = CURL_UNKNOWN if args.curl_unknown else clamp(c + random.gauss(0, j), 0.0, 1.0)
                        osc.hand(side, True, clamp(hx + random.gauss(0, j)), clamp(hy + random.gauss(0, j)),
                                 clamp(hz + random.gauss(0, j)), curl)
                    else:
                        osc.hand(side, False)
                hand_pose = hands_pose(cl, cr)  # kept through dropouts (Unity holds the pose anyway)
            g = hand_pose if hand_pose is not None else fixed_pose if fixed_pose is not None else \
                POSE_CYCLE[int((now - t0) / args.pose_period) % len(POSE_CYCLE)]
            if g != last_pose:
                print(f"pose: {g}" + (f"   (curl L {cl:.2f} R {cr:.2f})" if args.hands else ""), flush=True)
                last_pose = g
            osc.pose(g)
            if args.swipe_every > 0.0 and now - swipe_t >= args.swipe_every:
                (sx, sy), name = swipes[swipe_n % len(swipes)]
                osc.event(args.swipe_event, sx, sy, 0.0)
                print(f"event: {args.swipe_event} {name}", flush=True)
                swipe_n, swipe_t = swipe_n + 1, now
            if now - keep_alive_t >= 1.0:
                osc.keep_alive()
                keep_alive_t = now

            if view is not None and not view.draw(x, y, z, pitch, yaw, roll, random.random() >= args.dropout):
                break
            nxt += period
            time.sleep(max(0.0, nxt - time.perf_counter()))
    except KeyboardInterrupt:
        osc.pose(POSE_NONE)
        osc.tracked(False)
        if args.hands:
            osc.hand("left", False)
            osc.hand("right", False)


if __name__ == "__main__":
    main()
