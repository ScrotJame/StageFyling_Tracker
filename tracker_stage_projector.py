"""Level 2 projector tracker: the performer stands in front of the projection wall.

Webcam placed next to where the projector will hang, seeing the whole wall
  -> MediaPipe Pose (image NOT mirrored: the camera faces the performer from the audience side,
     so MediaPipe's LEFT_* landmarks are the performer's real left)
  -> 4-corner wall calibration (projector_calib.json: homography onto the normalised wall frame)
  -> OSC (stage_osc contract):
       /stage/performer/pos      x y = mid-shoulders on the wall, z = 0
       /stage/performer/tracked
       /stage/hand/left|right    tracked, x, y, 0, curl = -1 (CURL_UNKNOWN: Pose sees no fingers)
       /stage/pose, /stage/event body gestures from body_gestures.yaml (reloaded when saved)
No filtering here: Unity filters (One-Euro) in PerformerMotion / HandsMotion.

    .venv-mp\\Scripts\\python tracker_stage_projector.py --calibrate      # click the 4 tape corners
    .venv-mp\\Scripts\\python tracker_stage_projector.py --exposure -6    # dark room: lock exposure
    .venv-mp\\Scripts\\python tracker_stage_projector.py --model 0        # faster Pose if < 25 fps

Calibration (preview window): click top-left, top-right, bottom-right, bottom-left;
R = restart, Enter = save, Esc = cancel.  Running: C = calibrate, Esc = quit.
"""

import argparse
import time

import cv2
import numpy as np

import projector_calib as pc
from body_engine import POINTS, BodyEngine
from stage_osc import CURL_UNKNOWN, DEFAULT_HOST, DEFAULT_PORT, POSE_NONE, StageOscSender

try:
    import mediapipe as mp
    mp_pose = mp.solutions.pose
    mp_draw = mp.solutions.drawing_utils
except (ImportError, AttributeError) as exc:  # pragma: no cover - environment check
    raise SystemExit("mediapipe with the 'solutions' API is required: run from .venv-mp "
                     f"(Python 3.11 + mediapipe==0.10.21).\nDetails: {exc}")

L = mp_pose.PoseLandmark
BODY_LANDMARKS = {"nose": L.NOSE, "left_shoulder": L.LEFT_SHOULDER, "right_shoulder": L.RIGHT_SHOULDER,
                  "left_wrist": L.LEFT_WRIST, "right_wrist": L.RIGHT_WRIST}
HAND_LANDMARKS = {"left": (L.LEFT_WRIST, L.LEFT_PINKY, L.LEFT_INDEX),
                  "right": (L.RIGHT_WRIST, L.RIGHT_PINKY, L.RIGHT_INDEX)}
WINDOW = "tracker_stage_projector"
GREEN, YELLOW, RED, CYAN, MAGENTA = (0, 255, 0), (0, 255, 255), (0, 0, 255), (255, 255, 0), (255, 0, 255)
FONT = cv2.FONT_HERSHEY_SIMPLEX
CAMERA_LOST_S = 0.5  # continuous read failures before the performer is reported untracked
LOST_RESEND_S = 1.0  # while the camera stays gone, the untracked state is re-sent this often


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--camera", type=int, default=0)
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=480)
    p.add_argument("--model", type=int, choices=(0, 1, 2), default=1, help="Pose model complexity")
    p.add_argument("--exposure", type=float, default=None,
                   help="manual webcam exposure (DirectShow, log2 seconds, e.g. -6); default = auto")
    p.add_argument("--min-visibility", type=float, default=0.5)
    p.add_argument("--calib", default="projector_calib.json")
    p.add_argument("--calibrate", action="store_true", help="start in calibration mode")
    p.add_argument("--gestures", default="body_gestures.yaml")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--no-preview", action="store_true")
    p.add_argument("--max-seconds", type=float, default=0.0, help="quit after N seconds (smoke tests)")
    return p.parse_args()


def open_camera(args):
    cap = cv2.VideoCapture(args.camera, cv2.CAP_DSHOW)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    if args.exposure is not None:
        cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25)  # DirectShow: 0.25 = manual
        cap.set(cv2.CAP_PROP_EXPOSURE, args.exposure)
    if not cap.isOpened():
        raise SystemExit(f"cannot open webcam {args.camera}")
    return cap, int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))


def load_calibration(args, w, h):
    """(corners, calibrated). Missing file -> whole frame. Bad file / other resolution -> exit,
    unless --calibrate (then start from the whole frame and recalibrate)."""
    try:
        return pc.load(args.calib, w, h), True
    except FileNotFoundError:
        print(f"WARNING: {args.calib} not found, mapping the whole camera frame (press C to calibrate)")
    except ValueError as exc:
        if not args.calibrate:
            raise SystemExit(str(exc))
        print(f"WARNING: {exc}")
    return pc.full_frame_corners(w, h), False


class Calibrator:
    """Collects the 4 corner clicks in the preview window."""

    def __init__(self):
        self.points, self.active, self.error = [], False, None

    def start(self):
        self.points, self.active, self.error = [], True, None

    def on_mouse(self, event, x, y, flags, param):
        if self.active and event == cv2.EVENT_LBUTTONDOWN and len(self.points) < 4:
            self.points.append((float(x), float(y)))

    def draw(self, frame):
        for i, (u, v) in enumerate(self.points):
            cv2.circle(frame, (int(u), int(v)), 6, YELLOW, -1)
            cv2.putText(frame, str(i + 1), (int(u) + 8, int(v) - 8), FONT, 0.7, YELLOW, 2)
        if len(self.points) > 1:
            cv2.polylines(frame, [np.int32(self.points).reshape(-1, 1, 2)], len(self.points) == 4, YELLOW, 1)
        msg = (f"CALIBRATE: click {pc.CORNER_NAMES[len(self.points)]}" if len(self.points) < 4
               else "Enter = save   R = restart   Esc = cancel")
        cv2.putText(frame, msg, (10, frame.shape[0] - 40), FONT, 0.6, YELLOW, 2)
        if self.error:
            cv2.putText(frame, self.error[:70], (10, frame.shape[0] - 15), FONT, 0.5, RED, 1)


def landmark_px(lms, idx, w, h, min_vis):
    lm = lms[idx]
    return (lm.x * w, lm.y * h) if lm.visibility >= min_vis else None


def hand_px(lms, side, w, h, min_vis):
    """Palm centre = mean of wrist, pinky and index knuckle landmarks; None if poorly visible."""
    ids = HAND_LANDMARKS[side]
    if sum(lms[i].visibility for i in ids) / 3.0 < min_vis:
        return None
    return sum(lms[i].x for i in ids) / 3.0 * w, sum(lms[i].y for i in ids) / 3.0 * h


def wall_to_px(Hinv, x, y):
    p = Hinv @ np.array([x, y, 1.0])
    return int(round(p[0] / p[2])), int(round(p[1] / p[2]))


def fmt(v):
    if v is None:
        return "-"
    if isinstance(v, bool):
        return "Y" if v else "n"
    return f"{v:+.2f}"


def send_untracked(osc, resend):
    """Report 'no performer': tracked 0, both hands 0, pose none. resend=True also re-sends the
    state the sender already holds (hands first, so keep_alive() repeats tracked 0 for them)."""
    osc.hand("left", False)
    osc.hand("right", False)
    if resend:
        osc.keep_alive()
    osc.tracked(False)
    osc.pose(POSE_NONE)


def draw_preview(frame, H, corners, calibrated, landmarks, hands_px, wall_hands, pose_name, feats, fps, ms,
                 reload_error=None):
    Hinv = np.linalg.inv(H)
    cv2.polylines(frame, [np.int32(corners).reshape(-1, 1, 2)], True, YELLOW, 2)
    for g in (-0.5, 0.0, 0.5):  # wall grid
        cv2.line(frame, wall_to_px(Hinv, g, -1.0), wall_to_px(Hinv, g, 1.0), YELLOW, 1)
        cv2.line(frame, wall_to_px(Hinv, -1.0, g), wall_to_px(Hinv, 1.0, g), YELLOW, 1)
    if landmarks is not None:
        mp_draw.draw_landmarks(frame, landmarks, mp_pose.POSE_CONNECTIONS)
    for side, color, tag in (("left", CYAN, "L"), ("right", MAGENTA, "R")):
        px = hands_px.get(side)
        if px is None or side not in wall_hands:
            continue
        x, y = wall_hands[side]
        cv2.circle(frame, (int(px[0]), int(px[1])), 9, color, -1)
        cv2.putText(frame, f"{tag} ({x:+.2f}, {y:+.2f})", (int(px[0]) + 12, int(px[1])), FONT, 0.9, color, 2)
    cv2.putText(frame, f"{fps:.0f} fps  {ms:.0f} ms  pose: {pose_name}", (10, 25), FONT, 0.6, GREEN, 2)
    cv2.putText(frame, (f"gap {fmt(feats['wrist_gap'])} spread {fmt(feats['spread'])} "
                        f"hL {fmt(feats['left_height'])} hR {fmt(feats['right_height'])} "
                        f"headL {fmt(feats['left_above_head'])} headR {fmt(feats['right_above_head'])}"),
                (10, 50), FONT, 0.45, GREEN, 1)
    if not calibrated:
        cv2.putText(frame, "NOT CALIBRATED - press C", (10, 80), FONT, 0.8, RED, 2)
    if reload_error:
        cv2.putText(frame, reload_error.encode("ascii", "replace").decode()[:80],
                    (10, frame.shape[0] - 10), FONT, 0.45, RED, 1)


def main():
    args = parse_args()
    cap, w, h = open_camera(args)
    corners, calibrated = load_calibration(args, w, h)
    H = pc.homography(corners)
    engine = BodyEngine(args.gestures)
    osc = StageOscSender(args.host, args.port)
    calib = Calibrator()
    if args.no_preview:
        if args.calibrate:
            raise SystemExit("--calibrate needs the preview window")
    else:
        cv2.namedWindow(WINDOW)
        cv2.setMouseCallback(WINDOW, calib.on_mouse)
        if args.calibrate:
            calib.start()
    print(f"MediaPipe Pose (model {args.model}) {w}x{h} -> osc://{args.host}:{args.port}  "
          f"calibrated={calibrated}  gestures: {engine.summary()}")

    t0 = time.perf_counter()
    fps_t, fps_n, fps, ms_sum, ms = t0, 0, 0.0, 0.0, 0.0
    pose_name = POSE_NONE
    fail_since, lost_sent, last_lost_send = None, False, 0.0
    reload_error = None
    with mp_pose.Pose(model_complexity=args.model, smooth_landmarks=False, enable_segmentation=False,
                      min_detection_confidence=0.5, min_tracking_confidence=0.5) as pose_model:
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    now = time.perf_counter()
                    if fail_since is None:
                        fail_since = now
                    if not lost_sent and now - fail_since >= CAMERA_LOST_S:
                        lost_sent, last_lost_send = True, now
                        send_untracked(osc, resend=False)
                        engine.reset()  # pose restarts from none, as Unity was just told
                        print(f"WARNING: no camera frames for {CAMERA_LOST_S} s, sent untracked; retrying", flush=True)
                    if lost_sent and now - last_lost_send >= LOST_RESEND_S:
                        last_lost_send = now
                        send_untracked(osc, resend=True)
                    if args.max_seconds and now - t0 >= args.max_seconds:
                        break
                    time.sleep(0.01)
                    continue
                if lost_sent:
                    print("camera frames resumed", flush=True)
                fail_since, lost_sent = None, False
                t = time.perf_counter()
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                rgb.flags.writeable = False
                res = pose_model.process(rgb)

                points = {k: None for k in POINTS}
                hands_px = {"left": None, "right": None}
                if res.pose_landmarks:
                    lms = res.pose_landmarks.landmark
                    points = {k: landmark_px(lms, i, w, h, args.min_visibility) for k, i in BODY_LANDMARKS.items()}
                    hands_px = {s: hand_px(lms, s, w, h, args.min_visibility) for s in hands_px}

                def to_wall(u, v):
                    return pc.map_point(H, u, v)

                def to_wall_dir(u, v):  # unclamped: swipe directions must not bend past the clamp
                    return pc.map_point(H, u, v, limit=float("inf"))

                ls, rs = points["left_shoulder"], points["right_shoulder"]
                body_ok = ls is not None and rs is not None
                if body_ok:
                    bx, by = to_wall((ls[0] + rs[0]) / 2.0, (ls[1] + rs[1]) / 2.0)
                    osc.pos(bx, by, 0.0)
                osc.tracked(body_ok)

                wall_hands = {}
                for side, px in hands_px.items():
                    if px is None:
                        osc.hand(side, False)
                    else:
                        x, y = to_wall(*px)
                        wall_hands[side] = (x, y)
                        osc.hand(side, True, x, y, 0.0, CURL_UNKNOWN)

                pose_name, events, feats = engine.update(t, points, to_wall_dir)
                osc.pose(pose_name)
                for name, dx, dy in events:
                    osc.event(name, dx, dy, 0.0)
                    print(f"event: {name} ({dx:+.2f}, {dy:+.2f})", flush=True)

                now = time.perf_counter()
                ms_sum += (now - t) * 1000.0
                fps_n += 1
                if now - fps_t >= 1.0:
                    fps, ms = fps_n / (now - fps_t), ms_sum / fps_n
                    fps_n, ms_sum, fps_t = 0, 0.0, now
                    osc.keep_alive()  # resend tracked + pose + hands once per second
                    print(f"{fps:5.1f} fps  {ms:5.1f} ms/frame  body={int(body_ok)}  "
                          f"hands={''.join(s[0].upper() for s in wall_hands) or '-'}  pose={pose_name}", flush=True)
                    msg = engine.check_reload()
                    if msg:
                        print(msg, flush=True)
                        reload_error = msg if "NOT reloaded" in msg else None
                if args.max_seconds and now - t0 >= args.max_seconds:
                    break
                if args.no_preview:
                    continue

                draw_preview(frame, H, corners, calibrated, res.pose_landmarks, hands_px, wall_hands,
                             pose_name, feats, fps, ms, reload_error)
                if calib.active:
                    calib.draw(frame)
                cv2.imshow(WINDOW, frame)
                key = cv2.waitKey(1) & 0xFF
                if calib.active:
                    if key == 27:
                        calib.active = False
                    elif key in (ord("r"), ord("R")):
                        calib.start()
                    elif key == 13 and len(calib.points) == 4:
                        try:
                            pc.save(args.calib, calib.points, w, h, args.camera)
                        except (ValueError, OSError) as exc:
                            calib.error, calib.points = str(exc), []
                        else:
                            corners, calibrated = list(calib.points), True
                            H = pc.homography(corners)
                            calib.active = False
                            engine.reset()
                            print(f"calibration saved to {args.calib}: {corners}", flush=True)
                elif key == 27:
                    break
                elif key in (ord("c"), ord("C")):
                    calib.start()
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
