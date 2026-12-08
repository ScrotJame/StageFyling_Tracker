"""Mode A: body tracking with MediaPipe Pose Lite (model_complexity=0), CPU only.

Sends /stage/performer/pos (normalised x, y, z) and /stage/performer/tracked.
x/y come from the chosen landmark in the image; z (depth) is estimated from the
apparent shoulder width, because MediaPipe's own z is relative to the hips.

    python tracker_mediapipe_lite.py                    # chest (mid-shoulders)
    python tracker_mediapipe_lite.py --landmark right_wrist
    python tracker_mediapipe_lite.py --torso-attitude   # also send the body attitude (pose6d)

Without --torso-attitude Unity derives the attitude from the motion (upright when hovering
or moving vertically, horizontal when flying across). With it, the hip -> shoulder line seen
by the camera gives the body axis in the front plane (upright vs lying, and the tilt in
between), chest assumed towards the camera; sent as /stage/performer/pose6d.
"""

import argparse
import time

import cv2

from stage_osc import (DEFAULT_HOST, DEFAULT_PORT, StageOscSender, clamp, matrix_look_rotation, remap,
                       unity_euler_from_matrix)

try:
    import mediapipe as mp
    mp_pose = mp.solutions.pose
except (ImportError, AttributeError) as exc:  # pragma: no cover - environment check
    raise SystemExit(
        "mediapipe with the 'solutions' API is required (pip install mediapipe).\n"
        "If no wheel exists for this Python version, use a Python 3.10-3.12 venv.\n"
        f"Details: {exc}"
    )

LANDMARKS = {
    "chest": None,  # midpoint of both shoulders
    "nose": mp_pose.PoseLandmark.NOSE,
    "left_wrist": mp_pose.PoseLandmark.LEFT_WRIST,
    "right_wrist": mp_pose.PoseLandmark.RIGHT_WRIST,
    "hips": "hips",
}


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--camera", type=int, default=0)
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=480)
    p.add_argument("--landmark", choices=LANDMARKS.keys(), default="chest")
    p.add_argument("--min-visibility", type=float, default=0.5)
    # Shoulder width as a fraction of image width: far -> z=+1, near -> z=-1
    p.add_argument("--shoulder-far", type=float, default=0.12)
    p.add_argument("--shoulder-near", type=float, default=0.40)
    p.add_argument("--no-mirror", action="store_true")
    p.add_argument("--torso-attitude", action="store_true",
                   help="send pose6d with the body attitude from the hip->shoulder line (untested with a real webcam)")
    p.add_argument("--min-torso", type=float, default=0.08,
                   help="min hip-shoulder length (fraction of image height) to trust the attitude")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--no-preview", action="store_true")
    return p.parse_args()


def torso_attitude(lms, lm_enum, shape, args):
    """(pitch, yaw, roll) of the body from the hip -> shoulder line, or None if unreliable.
    The line gives the body axis in the front (x, y) plane; depth is unknown, so the chest is
    assumed to face the camera when upright and the back to face up when lying."""
    pts = [lms[i] for i in (lm_enum.LEFT_SHOULDER, lm_enum.RIGHT_SHOULDER, lm_enum.LEFT_HIP, lm_enum.RIGHT_HIP)]
    if min(p.visibility for p in pts) < args.min_visibility:
        return None
    h, w = shape[:2]
    dx = ((pts[0].x + pts[1].x) - (pts[2].x + pts[3].x)) * 0.5 * w
    dy = -((pts[0].y + pts[1].y) - (pts[2].y + pts[3].y)) * 0.5 * h  # image y is down
    if not args.no_mirror:
        dx = -dx
    length = (dx * dx + dy * dy) ** 0.5
    if length < args.min_torso * h:  # flying towards / away from the camera: axis not readable
        return None
    fx, fy = dx / length, dy / length
    up_hint = (0.0, 1.0 - abs(fy), abs(fy))  # back up when lying, back to the wall when upright
    return unity_euler_from_matrix(matrix_look_rotation((fx, fy, 0.0), up_hint))


def main():
    args = parse_args()
    cap = cv2.VideoCapture(args.camera, cv2.CAP_DSHOW)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    if not cap.isOpened():
        raise SystemExit(f"cannot open webcam {args.camera}")

    osc = StageOscSender(args.host, args.port)
    lm_enum = mp_pose.PoseLandmark
    print(f"MediaPipe Pose Lite -> osc://{args.host}:{args.port}  landmark={args.landmark}")

    fps_t, fps_n, fps = time.perf_counter(), 0, 0.0
    with mp_pose.Pose(model_complexity=0, smooth_landmarks=False, enable_segmentation=False,
                      min_detection_confidence=0.5, min_tracking_confidence=0.5) as pose:
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    continue
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                rgb.flags.writeable = False
                res = pose.process(rgb)

                found = False
                if res.pose_landmarks:
                    lms = res.pose_landmarks.landmark
                    ls, rs = lms[lm_enum.LEFT_SHOULDER], lms[lm_enum.RIGHT_SHOULDER]
                    sel = LANDMARKS[args.landmark]
                    if sel is None:
                        u, v, vis = (ls.x + rs.x) / 2, (ls.y + rs.y) / 2, min(ls.visibility, rs.visibility)
                    elif sel == "hips":
                        lh, rh = lms[lm_enum.LEFT_HIP], lms[lm_enum.RIGHT_HIP]
                        u, v, vis = (lh.x + rh.x) / 2, (lh.y + rh.y) / 2, min(lh.visibility, rh.visibility)
                    else:
                        lm = lms[sel]
                        u, v, vis = lm.x, lm.y, lm.visibility
                    if vis >= args.min_visibility:
                        found = True
                        x = u * 2.0 - 1.0
                        if not args.no_mirror:
                            x = -x
                        y = 1.0 - v * 2.0
                        shoulder_w = abs(ls.x - rs.x)
                        z = remap(shoulder_w, args.shoulder_near, args.shoulder_far)
                        att = torso_attitude(lms, lm_enum, frame.shape, args) if args.torso_attitude else None
                        if att is not None:
                            osc.pose6d(clamp(x), clamp(y), z, *att)
                        else:
                            osc.pos(clamp(x), clamp(y), z)
                        if not args.no_preview:
                            h, w = frame.shape[:2]
                            cv2.circle(frame, (int(u * w), int(v * h)), 8, (0, 255, 0), -1)
                            cv2.putText(frame, f"xyz {x:+.2f} {y:+.2f} {z:+.2f}", (10, 50),
                                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
                osc.tracked(found)

                now = time.perf_counter()
                fps_n += 1
                if now - fps_t >= 1.0:
                    fps, fps_n, fps_t = fps_n / (now - fps_t), 0, now
                    osc._last_tracked = None  # keep-alive resend once per second
                if not args.no_preview:
                    cv2.putText(frame, f"{fps:.0f} fps", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                                (0, 255, 0), 2)
                    cv2.imshow("tracker_mediapipe_lite", frame)
                    if cv2.waitKey(1) == 27:
                        break
        except KeyboardInterrupt:
            pass
        finally:
            osc.tracked(False)
            cap.release()
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
