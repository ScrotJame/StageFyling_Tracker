"""Mode C: control the performer with ONE HAND held in front of the webcam (MediaPipe Hands, CPU).

No body needs to be in frame. The hand is a puppet of the performer:
    palm centre (image x, y)          -> performer x, y
    palm size (bigger = nearer)        -> performer z (hand near the camera = downstage)
    hand axis wrist -> middle finger   -> body axis (head): fingers up = upright,
                                          tilted = leaning, pointing sideways = flying across
Gestures (the performer keeps following the hand in every one of them):
    open hand (3+ fingers)             -> free: fish school swims on its own, parts around the flyer
    fist                               -> gather: the school surrounds the performer and follows it
    index + middle up ("V")            -> orbit: the school circles around the performer
    hand out of frame                  -> tracked 0, Unity holds the last pose, school goes free

Sends /stage/performer/pose6d (or /pos with --attitude motion), /stage/performer/tracked and
/stage/performer/gesture (stage_osc.py).

    python tracker_mediapipe_hand.py                  # any hand, attitude from the hand
    python tracker_mediapipe_hand.py --hand right     # follow only the right hand
    python tracker_mediapipe_hand.py --attitude motion   # position only, Unity picks the attitude
    python tracker_mediapipe_hand.py --no-gestures    # never send gather / orbit

Needs mediapipe with the legacy 'solutions' API (0.10.x): run it from the .venv-mp venv.
The preview shows the palm size: tune --size-near / --size-far to your arm's reach.
"""

import argparse
import math
import time

import cv2

from stage_osc import (DEFAULT_HOST, DEFAULT_PORT, GESTURE_FREE, GESTURE_GATHER, GESTURE_NAMES, GESTURE_ORBIT,
                       StageOscSender, matrix_look_rotation, remap, unity_euler_from_matrix)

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
FINGERS = ((8, 6), (12, 10), (16, 14), (20, 18))  # (tip, pip): index, middle, ring, pinky
GESTURE_COLOURS = {GESTURE_FREE: (0, 255, 0), GESTURE_GATHER: (0, 165, 255), GESTURE_ORBIT: (255, 200, 0)}  # BGR
PALM_WIDTH_TO_LENGTH = 1.25  # palm length ~ 1.25 x knuckle width (keeps size stable when the hand turns)


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--camera", type=int, default=0)
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=480)
    p.add_argument("--hand", choices=("any", "left", "right"), default="any",
                   help="which hand to follow (any = the most confident one)")
    p.add_argument("--min-confidence", type=float, default=0.6)
    p.add_argument("--margin", type=float, default=0.12,
                   help="frame border (fraction) not needed to reach the stage edge")
    # Palm size as a fraction of the image width: near -> z = -1 (downstage), far -> z = +1
    p.add_argument("--size-near", type=float, default=0.28)
    p.add_argument("--size-far", type=float, default=0.10)
    p.add_argument("--attitude", choices=("hand", "motion"), default="hand",
                   help="hand: body axis follows the hand (pose6d); motion: position only, Unity decides")
    p.add_argument("--no-gestures", action="store_true", help="always send gesture 0 (free school)")
    p.add_argument("--gesture-frames", type=int, default=3, help="frames a gesture must last (debounce)")
    p.add_argument("--no-mirror", action="store_true", help="do not mirror left/right")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--no-preview", action="store_true")
    return p.parse_args()


def px(lm, w, h):
    return lm.x * w, lm.y * h


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def extended_fingers(pts):
    """(index, middle, ring, pinky) flags: extended when the tip is clearly further from the wrist
    than the PIP joint. Works at any hand orientation; the thumb is ignored."""
    wrist = pts[WRIST]
    return tuple(dist(pts[tip], wrist) > dist(pts[pip], wrist) * 1.12 for tip, pip in FINGERS)


def classify_gesture(ext):
    """Raw (undebounced) gesture: GESTURE_* or None when ambiguous (keep the previous one)."""
    n = sum(ext)
    if n == 0:
        return GESTURE_GATHER                   # fist
    if ext == (True, True, False, False):
        return GESTURE_ORBIT                    # "V": index + middle
    if n >= 3:
        return GESTURE_FREE                     # open hand
    return None                                 # one finger / other pairs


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


def pick_hand(res, want):
    """Index of the hand to follow, or None. Labels are correct because the frame is mirrored."""
    best, best_score = None, -1.0
    for i, cls in enumerate(res.multi_handedness):
        c = cls.classification[0]
        if want != "any" and c.label.lower() != want:
            continue
        if c.score > best_score:
            best, best_score = i, c.score
    return best


def main():
    args = parse_args()
    mirror = not args.no_mirror
    cap = cv2.VideoCapture(args.camera, cv2.CAP_DSHOW)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    if not cap.isOpened():
        raise SystemExit(f"cannot open webcam {args.camera}")

    osc = StageOscSender(args.host, args.port)
    print(f"MediaPipe Hands -> osc://{args.host}:{args.port}  hand={args.hand} attitude={args.attitude} "
          f"gestures={'off' if args.no_gestures else 'fist = gather, V = orbit'}  Esc to quit")

    gesture = GESTURE_FREE   # debounced gesture
    gesture_run, gesture_last = 0, None
    last_att = None
    fps_t, fps_n, fps, sent = time.perf_counter(), 0, 0.0, 0
    status = "no hand"

    with mp_hands.Hands(static_image_mode=False, max_num_hands=1 if args.hand == "any" else 2,
                        model_complexity=0, min_detection_confidence=args.min_confidence,
                        min_tracking_confidence=0.5) as hands:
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

                found = False
                idx = pick_hand(res, args.hand) if res.multi_hand_landmarks else None
                if idx is not None:
                    lms = res.multi_hand_landmarks[idx].landmark
                    pts = [px(lm, w, h) for lm in lms]
                    palm_len = dist(pts[WRIST], pts[MIDDLE_MCP])
                    palm_w = dist(pts[INDEX_MCP], pts[PINKY_MCP]) * PALM_WIDTH_TO_LENGTH
                    palm_size = max(palm_len, palm_w)

                    # Gesture, debounced: must last gesture_frames frames before it switches.
                    ext = extended_fingers(pts)
                    n_ext = sum(ext)
                    g = classify_gesture(ext)
                    if g is None:
                        g = gesture_last if gesture_last is not None else gesture
                    gesture_run = gesture_run + 1 if g == gesture_last else 1
                    gesture_last = g
                    if not args.no_gestures and gesture_run >= args.gesture_frames:
                        gesture = g

                    cx = (pts[WRIST][0] + pts[INDEX_MCP][0] + pts[MIDDLE_MCP][0] + pts[PINKY_MCP][0]) / 4.0
                    cy = (pts[WRIST][1] + pts[INDEX_MCP][1] + pts[MIDDLE_MCP][1] + pts[PINKY_MCP][1]) / 4.0
                    u, v = cx / w, cy / h
                    x = remap(u, args.margin, 1.0 - args.margin)
                    if not mirror:
                        x = -x
                    y = remap(1.0 - v, args.margin, 1.0 - args.margin)
                    z = remap(palm_size / w, args.size_near, args.size_far)

                    found = True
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
                    status = (f"{GESTURE_NAMES[gesture].upper()}  xyz {x:+.2f} {y:+.2f} {z:+.2f}  "
                              f"size {palm_size / w:.2f}  fingers {n_ext}{pitch}")

                    if not args.no_preview:
                        mp_draw.draw_landmarks(frame, res.multi_hand_landmarks[idx], mp_hands.HAND_CONNECTIONS)
                        cv2.circle(frame, (int(cx), int(cy)), 9, GESTURE_COLOURS[gesture], -1)
                else:
                    status = "no hand"
                    gesture, gesture_run, gesture_last = GESTURE_FREE, 0, None
                osc.tracked(found)
                osc.gesture(gesture)

                now = time.perf_counter()
                fps_n += 1
                if now - fps_t >= 1.0:
                    fps = fps_n / (now - fps_t)
                    print(f"{fps:5.1f} fps | sent {sent:3d}/s | {status}", flush=True)
                    fps_n, fps_t, sent = 0, now, 0
                    osc.keep_alive()  # resend tracked + gesture once per second
                if not args.no_preview:
                    m = int(args.margin * w), int(args.margin * h)
                    cv2.rectangle(frame, m, (w - m[0], h - m[1]), (90, 90, 90), 1)
                    cv2.putText(frame, f"{fps:.0f} fps  {status}", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                                GESTURE_COLOURS[gesture], 2)
                    cv2.putText(frame, "open = free   fist = fish gather   V = fish orbit   Esc = quit", (10, h - 12),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
                    cv2.imshow("tracker_mediapipe_hand", frame)
                    if cv2.waitKey(1) == 27:
                        break
        except KeyboardInterrupt:
            pass
        finally:
            osc.gesture(GESTURE_FREE)
            osc.tracked(False)
            cap.release()
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
