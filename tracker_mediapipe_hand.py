"""Mode C: control the performer with the HANDS held in front of the webcam (MediaPipe Hands, CPU).

No body needs to be in frame. A hand is a puppet of the performer:
    palm centre (image x, y)          -> performer x, y
    palm size (bigger = nearer)        -> performer z (hand near the camera = downstage)
    hand axis wrist -> middle finger   -> body axis (head): fingers up = upright,
                                          tilted = leaning, pointing sideways = flying across
Up to two hands are tracked. One hand visible: it drives the performer (as before). Two hands
visible: the performer follows the MIDPOINT of the two hands (x, y, z averaged) and the body
axis comes from the --hand choice (right hand for "any"); --two-hands primary keeps the old
behaviour (only the --hand hand drives the performer).
Each hand is also sent on its own: /stage/hand/left and /stage/hand/right (tracked, x, y, z,
curl), x y z normalised exactly like the performer, curl 0 = flat .. 1 = fist. Left / right are
the person's real hands (the frame is mirrored before MediaPipe, so its handedness is correct).
Gestures (the performer keeps following the hand in every one of them) are DATA, not code:
gestures.yaml defines the named poses (cupped, fist, v, two_together, open, ...), the two-hand
poses (two_cupped = both hands cupped, checked first when both hands are visible) and events
(swipe2 = index + middle held together and swiped, ...). Edit and save it while the tracker
runs: it is reloaded within a second. Unity decides what each name does (FishBoids "Gesture
bindings", GestureTrigger components, AsteroidField levitate pose), so a new gesture needs no
code on either side. Single-hand poses and events use the primary hand (--hand; right when
both are visible and --hand any).
    hand out of frame                  -> tracked 0, pose "none", Unity holds the last pose

Sends /stage/performer/pose6d (or /pos with --attitude motion), /stage/performer/tracked,
/stage/hand/left, /stage/hand/right, /stage/pose and /stage/event (stage_osc.py).

    python tracker_mediapipe_hand.py                  # any hand(s), attitude from the hand
    python tracker_mediapipe_hand.py --hand right     # right hand drives (alone, or its attitude
                                                      #   with the midpoint of both hands)
    python tracker_mediapipe_hand.py --hand right --two-hands primary   # right hand only, always
    python tracker_mediapipe_hand.py --attitude motion   # position only, Unity picks the attitude
    python tracker_mediapipe_hand.py --gestures my_show.yaml   # another gesture set
    python tracker_mediapipe_hand.py --no-gestures    # never send poses / events (hands still sent)

Needs mediapipe with the legacy 'solutions' API (0.10.x): run it from the .venv-mp venv.
The preview shows the palm size: tune --size-near / --size-far to your arm's reach.
It also shows the pose ("2H" when it comes from a two-hand rule), each hand labelled L / R with
its curl, which fingers are up (T I M R P) and every fingertip "gap" a pose in gestures.yaml
tests (distance / palm size), to tune the thresholds there.
"""

import argparse
import math
import os
import time
import zlib

import cv2

from gesture_engine import NONE as POSE_NONE, GestureEngine
from stage_osc import (DEFAULT_HOST, DEFAULT_PORT, StageOscSender, matrix_look_rotation, remap,
                       unity_euler_from_matrix)

try:
    import mediapipe as mp
    mp_hands = mp.solutions.hands
    mp_draw = mp.solutions.drawing_utils
except (ImportError, AttributeError) as exc:  # pragma: no cover - environment check
    raise SystemExit(
        "mediapipe with the 'solutions' API is required (mediapipe==0.10.21 in .venv-mp).\n"
        f"Details: {exc}"
    )

WRIST, INDEX_MCP, MIDDLE_MCP, PINKY_MCP = 0, 5, 9, 17
EVENT_COLOUR = (255, 0, 255)  # BGR
DEFAULT_GESTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gestures.yaml")
PALM_WIDTH_TO_LENGTH = 1.25  # palm length ~ 1.25 x knuckle width (keeps size stable when the hand turns)


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--camera", type=int, default=0)
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=480)
    p.add_argument("--hand", choices=("any", "left", "right"), default="any",
                   help="which hand drives the performer: any = the visible one (the most confident; right "
                        "when both); left/right = only that hand when alone, its attitude when both")
    p.add_argument("--two-hands", choices=("mid", "primary"), default="mid",
                   help="both hands visible: mid = performer at the midpoint of the hands (default); "
                        "primary = only the --hand hand drives the performer (old behaviour)")
    p.add_argument("--min-confidence", type=float, default=0.5)
    p.add_argument("--min-tracking-confidence", type=float, default=0.35)
    p.add_argument("--model-complexity", type=int, choices=(0, 1), default=0,
                   help="MediaPipe Hands complexity: 0 = fast lite (default), 1 = more accurate 3D curl")
    p.add_argument("--hand-grace", type=float, default=0.25,
                   help="seconds to hold a hand across brief MediaPipe dropouts before reporting lost")
    p.add_argument("--edge-margin", type=float, default=0.01,
                   help="hold the pose when a landmark is this close to the image border (-1 = off)")
    p.add_argument("--margin", type=float, default=0.12,
                   help="frame border (fraction) not needed to reach the stage edge")
    # Palm size as a fraction of the image width: near -> z = -1 (downstage), far -> z = +1
    p.add_argument("--size-near", type=float, default=0.28)
    p.add_argument("--size-far", type=float, default=0.10)
    p.add_argument("--attitude", choices=("hand", "motion"), default="hand",
                   help="hand: body axis follows the hand (pose6d); motion: position only, Unity decides")
    p.add_argument("--gestures", default=DEFAULT_GESTURES, help="gesture definitions (YAML, hot reloaded)")
    p.add_argument("--no-gestures", action="store_true", help="never send poses / events (pose stays 'none')")
    p.add_argument("--no-mirror", action="store_true", help="do not mirror left/right")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--no-preview", action="store_true")
    return p.parse_args()


def px(lm, w, h):
    return lm.x * w, lm.y * h


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def pose_colour(name):
    """Stable BGR colour per pose name (green for none)."""
    if name == POSE_NONE:
        return 0, 255, 0
    h = zlib.crc32(name.encode("utf-8"))
    return 80 + h % 176, 80 + (h >> 8) % 176, 80 + (h >> 16) % 176


def hand_attitude(pts, palm_size, mirror):
    """(pitch, yaw, roll) of the performer from the wrist -> middle knuckle line, or None when the
    hand points at / away from the camera (axis foreshortened, not readable). Image is selfie
    (mirrored) here; palm towards the camera = chest towards the audience."""
    dx = pts[MIDDLE_MCP][0] - pts[WRIST][0]
    dy = -(pts[MIDDLE_MCP][1] - pts[WRIST][1])  # image y is down
    if not mirror:
        dx = -dx
    length = math.hypot(dx, dy)
    if length < 0.55 * palm_size:
        return None
    fx, fy = dx / length, dy / length
    up_hint = (0.0, 1.0 - abs(fy), abs(fy))  # back up when lying, back to the LED wall when upright
    return unity_euler_from_matrix(matrix_look_rotation((fx, fy, 0.0), up_hint))


def assign_sides(res):
    """{"left": index, "right": index} of the detected hands (person's real hands), plus
    {side: score}. MediaPipe's handedness assumes a mirrored (selfie) image, and the frame IS
    flipped before process(), so its labels are the real hands whatever --no-mirror says.
    Two hands with the same label (happens when they cross or one is unsure): the image
    position decides; in the selfie image the person's right hand is the one further right."""
    found = []
    for i, cls in enumerate(res.multi_handedness):
        c = cls.classification[0]
        found.append((i, c.label.lower(), c.score, res.multi_hand_landmarks[i].landmark[WRIST].x))
    if len(found) == 2 and found[0][1] == found[1][1]:
        a, b = sorted(found, key=lambda f: f[3])
        found = [(a[0], "left", a[2], a[3]), (b[0], "right", b[2], b[3])]
    sides, scores = {}, {}
    for i, label, score, _ in found:
        if label in ("left", "right") and score > scores.get(label, -1.0):
            sides[label], scores[label] = i, score
    return sides, scores


class HandMeasure:
    """One detected hand: pixel landmarks, palm, stage-normalised position, gesture features."""

    def __init__(self, side, lms, world, w, h, args, mirror, engine):
        self.side = side
        self.pts = [px(lm, w, h) for lm in lms]
        pts = self.pts
        palm_len = dist(pts[WRIST], pts[MIDDLE_MCP])
        palm_w = dist(pts[INDEX_MCP], pts[PINKY_MCP]) * PALM_WIDTH_TO_LENGTH
        self.palm_size = max(palm_len, palm_w)
        # 3D landmarks for the curl: world landmarks (metres, true 3D) when the model gives them,
        # else pixel x, y with MediaPipe's relative z (same scale as x).
        self.pts3d = [(lm.x, lm.y, lm.z) for lm in world] if world is not None else \
            [(lm.x * w, lm.y * h, lm.z * w) for lm in lms]
        self.cx = (pts[WRIST][0] + pts[INDEX_MCP][0] + pts[MIDDLE_MCP][0] + pts[PINKY_MCP][0]) / 4.0
        self.cy = (pts[WRIST][1] + pts[INDEX_MCP][1] + pts[MIDDLE_MCP][1] + pts[PINKY_MCP][1]) / 4.0
        u, v = self.cx / w, self.cy / h
        x = remap(u, args.margin, 1.0 - args.margin)
        self.x = x if mirror else -x
        self.y = remap(1.0 - v, args.margin, 1.0 - args.margin)
        self.z = remap(self.palm_size / w, args.size_near, args.size_far)
        # a landmark on / outside the border means part of the hand is cut off
        e = args.edge_margin
        self.clipped = e >= 0 and any(not (e < lm.x < 1 - e and e < lm.y < 1 - e) for lm in lms)
        self.features = engine.measure(self.pts, self.palm_size, self.pts3d)
        self.curl = self.features.curl


class HandGraceBuffer:
    """Holds recently seen hands across brief MediaPipe dropouts (motion blur / tilt) so Unity
    does not immediately lose HandsState.BothTracked or drop two_cupped on a 1-3 frame glitch."""

    def __init__(self, grace_sec=0.25):
        self.grace_sec = max(0.0, float(grace_sec))
        self._last = {}  # side -> (timestamp, HandMeasure)

    def update(self, now, detected):
        """Return (effective, lost_sides): effective includes freshly detected hands plus recently
        lost ones still within grace_sec; lost_sides are sides whose grace has expired."""
        effective = {}
        lost = []
        for side in ("left", "right"):
            hm = detected.get(side)
            if hm is not None:
                self._last[side] = (now, hm)
                effective[side] = hm
            else:
                prev = self._last.get(side)
                if prev is not None and now - prev[0] <= self.grace_sec:
                    effective[side] = prev[1]
                else:
                    self._last.pop(side, None)
                    lost.append(side)
        return effective, lost


def main():
    args = parse_args()
    mirror = not args.no_mirror
    cap = cv2.VideoCapture(args.camera, cv2.CAP_DSHOW)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    if not cap.isOpened():
        raise SystemExit(f"cannot open webcam {args.camera}")

    osc = StageOscSender(args.host, args.port)
    engine = GestureEngine(args.gestures)
    print(f"MediaPipe Hands -> osc://{args.host}:{args.port}  hand={args.hand} two-hands={args.two_hands} "
          f"attitude={args.attitude}  Esc to quit")
    print(f"gestures {'OFF' if args.no_gestures else args.gestures}: {engine.summary()}", flush=True)

    pose = POSE_NONE
    last_event = None              # (time, start px, end px, label) for the preview
    last_att = None
    fps_t, fps_n, fps, sent = time.perf_counter(), 0, 0.0, 0
    status = "no hand"
    two_names = {r.name for r in engine.two_hand_poses}
    hand_grace = HandGraceBuffer(args.hand_grace)

    # Two hands always (model_complexity 0 keeps it cheap; --model-complexity 1 improves 3D curl).
    with mp_hands.Hands(static_image_mode=False, max_num_hands=2,
                        model_complexity=args.model_complexity, min_detection_confidence=args.min_confidence,
                        min_tracking_confidence=args.min_tracking_confidence) as hands:
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    continue
                frame = cv2.flip(frame, 1)  # selfie view: handedness labels and preview read naturally
                h, w = frame.shape[:2]
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                rgb.flags.writeable = False
                res = hands.process(rgb)

                # Measure every detected hand (real left / right) and apply brief dropout grace.
                now = time.perf_counter()
                measured, sides = {}, {}
                if res.multi_hand_landmarks:
                    sides, _ = assign_sides(res)
                    world = getattr(res, "multi_hand_world_landmarks", None)
                    for side, i in sides.items():
                        wl = world[i].landmark if world and i < len(world) else None
                        measured[side] = HandMeasure(side, res.multi_hand_landmarks[i].landmark, wl, w, h,
                                                     args, mirror, engine)
                effective, lost_sides = hand_grace.update(now, measured)
                for side in ("left", "right"):
                    hm = measured.get(side)
                    if hm is not None:
                        osc.hand(side, True, hm.x, hm.y, hm.z, hm.curl)
                    elif side in lost_sides:
                        osc.hand(side, False)  # only report loss once grace expires
                both = len(effective) == 2

                # Primary hand: drives the performer's attitude, single-hand poses and events.
                if args.hand == "any":
                    primary = effective.get("right") if both else next(iter(effective.values()), None)
                else:
                    primary = effective.get(args.hand)

                found = False
                if primary is not None:
                    pts, palm_size = primary.pts, primary.palm_size

                    # Named pose (debounced; two-hand rules first) + events, all defined in gestures.yaml.
                    if not args.no_gestures:
                        pair = {s: m.features for s, m in effective.items()} if both else None
                        pose, events = engine.update(now, pts, palm_size, mirror, primary.pts3d, hands=pair,
                                                     primary=primary.features, clipped=primary.clipped)
                        for name, ex, ey in events:
                            osc.event(name, ex, ey, 0.0)
                            label = name if ex == 0.0 and ey == 0.0 else \
                                f"{name} {math.degrees(math.atan2(ey, ex)):+.0f} deg"
                            tip = next((e.tip for e in engine.events if e.name == name and e.tip), None)
                            a_ = (tip[0] - ex * palm_size * 1.5 * (1 if mirror else -1), tip[1] + ey * palm_size * 1.5) \
                                if tip else None
                            last_event = (now, a_, tip, label)
                            print(f"EVENT {label}", flush=True)

                    # Performer position: the primary hand, or the midpoint of both hands.
                    if both and args.two_hands == "mid":
                        l_, r_ = effective["left"], effective["right"]
                        x, y, z = (l_.x + r_.x) * 0.5, (l_.y + r_.y) * 0.5, (l_.z + r_.z) * 0.5
                        cx, cy = (l_.cx + r_.cx) * 0.5, (l_.cy + r_.cy) * 0.5
                    else:
                        x, y, z, cx, cy = primary.x, primary.y, primary.z, primary.cx, primary.cy

                    found = True
                    if measured:
                        if args.attitude == "hand":
                            att = hand_attitude(pts, palm_size, mirror)
                            if att is not None:
                                last_att = att
                            if last_att is not None:
                                osc.pose6d(x, y, z, *last_att)
                            else:
                                osc.pos(x, y, z)
                        else:
                            osc.pos(x, y, z)
                        sent += 1
                    pitch = f"  pitch {last_att[0]:+.0f}" if args.attitude == "hand" and last_att else ""
                    hf = engine.hand
                    detail = ""
                    if hf is not None and not args.no_gestures:
                        gaps = "  ".join(f"gap {a[0]}{b[0]} {hf.gap(a, b):.2f}" for a, b in engine.gap_pairs())
                        detail = f"  {hf.pattern()}  {gaps}"
                    curls = "  ".join(f"{s[0].upper()} curl {m.curl:.2f}" for s, m in sorted(effective.items()))
                    tag = " (2H)" if pose in two_names else ""
                    if primary.clipped:
                        tag += " [EDGE]"
                    status = (f"{pose.upper()}{tag}  xyz {x:+.2f} {y:+.2f} {z:+.2f}  "
                              f"size {palm_size / w:.2f}  {curls}{detail}{pitch}")

                    if not args.no_preview:
                        cv2.circle(frame, (int(cx), int(cy)), 9, pose_colour(pose), -1)
                        if both and args.two_hands == "mid":
                            l_, r_ = effective["left"], effective["right"]
                            cv2.line(frame, (int(l_.cx), int(l_.cy)), (int(r_.cx), int(r_.cy)), pose_colour(pose), 1)
                        for e in engine.events:  # swipe point while its pose is held: magenta = armed
                            if e.type == "swipe" and e.tip is not None:
                                cv2.circle(frame, (int(e.tip[0]), int(e.tip[1])), 7,
                                           EVENT_COLOUR if e.detector.armed else (128, 128, 128), 2)
                else:
                    status = "no hand" if not effective else \
                        f"no {args.hand} hand  " + "  ".join(f"{s[0].upper()} curl {m.curl:.2f}"
                                                             for s, m in effective.items())
                    pose = POSE_NONE
                    engine.reset()
                osc.tracked(found)
                osc.pose(pose)

                if not args.no_preview:  # every hand: skeleton + "L 0.45" (curl) at the wrist
                    for side, i in sides.items():
                        mp_draw.draw_landmarks(frame, res.multi_hand_landmarks[i], mp_hands.HAND_CONNECTIONS)
                        hm = measured[side]
                        wx, wy = hm.pts[WRIST]
                        cv2.putText(frame, f"{side[0].upper()} {hm.curl:.2f}", (int(wx) - 20, int(wy) + 22),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255) if hm is primary else (255, 255, 0), 2)

                now = time.perf_counter()
                fps_n += 1
                if now - fps_t >= 1.0:
                    fps = fps_n / (now - fps_t)
                    print(f"{fps:5.1f} fps | sent {sent:3d}/s | {status}", flush=True)
                    fps_n, fps_t, sent = 0, now, 0
                    osc.keep_alive()  # resend tracked + pose + hands once per second
                    msg = engine.check_reload()
                    if msg:
                        print(msg, flush=True)
                        pose = POSE_NONE
                        two_names = {r.name for r in engine.two_hand_poses}
                if not args.no_preview:
                    m = int(args.margin * w), int(args.margin * h)
                    cv2.rectangle(frame, m, (w - m[0], h - m[1]), (90, 90, 90), 1)
                    cv2.putText(frame, f"{fps:.0f} fps  {status}", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                                pose_colour(pose), 2)
                    if pose in two_names:  # two-hand pose: big label
                        cv2.putText(frame, f"TWO HANDS: {pose}", (10, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.9,
                                    pose_colour(pose), 2)
                    if last_event is not None and now - last_event[0] < 0.8:
                        _, a, b, label = last_event
                        if a is not None and b is not None:
                            cv2.arrowedLine(frame, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), EVENT_COLOUR, 4,
                                            tipLength=0.25)
                        cv2.putText(frame, label, (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.7, EVENT_COLOUR, 2)
                    cv2.putText(frame, f"gestures: {os.path.basename(args.gestures)} (save to reload)",
                                (10, h - 30), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
                    cv2.putText(frame, "Esc = quit", (10, h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
                    cv2.imshow("tracker_mediapipe_hand", frame)
                    if cv2.waitKey(1) == 27:
                        break
        except KeyboardInterrupt:
            pass
        finally:
            osc.pose(POSE_NONE)
            osc.tracked(False)
            osc.hand("left", False)
            osc.hand("right", False)
            cap.release()
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()