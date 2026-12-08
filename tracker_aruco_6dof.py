"""Mode B: 6-DoF tracking of a printed 5 x 5 cm ArUco marker, 100 % on the CPU.

Sends /stage/performer/pose6d (normalised x, y, z + pitch, yaw, roll in degrees)
and /stage/performer/tracked to Unity over OSC/UDP.

    python tracker_aruco_6dof.py                 # webcam 0, DICT_4X4_50, marker id any
    python tracker_aruco_6dof.py --camera 1 --id 7 --no-preview

Print a marker:  python tracker_aruco_6dof.py --make-marker 0   (writes aruco_4x4_id0.png)
Print it at exactly 5 cm (or pass the real size with --size).

What the marker means (--rest):
    upright (default): marker facing the camera = performer standing upright in the air,
        chest to the audience. Turn the marker in its own plane (like a clock hand) to lay
        the performer down: 90 deg = horizontal, flying across the stage. Tilt the top of
        the marker away / towards the camera to lean the performer forward / back. Every
        attitude from vertical to horizontal stays readable by the camera.
    flat: the old mapping - marker facing the camera = lying horizontal, head upstage.
        Upright then needs the marker edge-on to the camera, where it cannot be detected.
"""

import argparse
import math
import time

import cv2
import numpy as np

from stage_osc import (DEFAULT_HOST, DEFAULT_PORT, StageOscSender, matrix_from_unity_euler, remap,
                       unity_euler_from_matrix)

DICTS = {
    "4x4_50": cv2.aruco.DICT_4X4_50,
    "5x5_50": cv2.aruco.DICT_5X5_50,
    "6x6_50": cv2.aruco.DICT_6X6_50,
}

# Marker at rest = upright, facing the camera. In OpenCV camera space that is
# marker x -> cam x, marker y (up) -> cam -y, marker z (out) -> cam -z.
R_REST = np.diag([1.0, -1.0, -1.0])
# OpenCV (right-handed, y down) -> Unity (left-handed, y up)
S_CV_TO_UNITY = np.diag([1.0, -1.0, 1.0])
S_MIRROR = np.diag([-1.0, 1.0, 1.0])
# Body attitude when the marker is at rest (see --rest). Body frame: +Z head, +Y back.
BODY_REST = {
    "upright": np.array(matrix_from_unity_euler(-90.0, 180.0, 0.0)),  # head up, chest to camera
    "flat": np.eye(3),                                                 # lying, head upstage
}


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--camera", type=int, default=0)
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=480)
    p.add_argument("--fps", type=int, default=60, help="requested webcam fps (driver may give 30)")
    p.add_argument("--dict", choices=DICTS.keys(), default="4x4_50")
    p.add_argument("--id", type=int, default=-1, help="marker id to follow, -1 = first seen")
    p.add_argument("--size", type=float, default=0.05, help="printed marker edge length in metres")
    p.add_argument("--fov", type=float, default=60.0,
                   help="horizontal webcam FOV in degrees, used when no calibration file is given")
    p.add_argument("--calib", help="optional .npz with camera_matrix and dist_coeffs")
    # Desk working volume (metres, camera space) that maps to the whole stage
    p.add_argument("--range-x", type=float, default=0.30, help="half width of desk volume")
    p.add_argument("--range-y", type=float, default=0.20, help="half height of desk volume")
    p.add_argument("--near", type=float, default=0.25, help="closest distance to camera")
    p.add_argument("--far", type=float, default=0.80, help="furthest distance to camera")
    p.add_argument("--no-mirror", action="store_true", help="do not mirror left/right")
    p.add_argument("--rest", choices=BODY_REST.keys(), default="upright",
                   help="performer attitude when the marker faces the camera (default upright)")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--no-preview", action="store_true", help="no OpenCV window (saves CPU)")
    p.add_argument("--exposure", type=float, default=None,
                   help="manual webcam exposure (DirectShow, log2 seconds, e.g. -6); default = auto")
    p.add_argument("--make-marker", type=int, metavar="ID", help="write a printable marker PNG and exit")
    return p.parse_args()


def camera_model(args, w, h):
    if args.calib:
        data = np.load(args.calib)
        return data["camera_matrix"], data["dist_coeffs"]
    fx = (w / 2.0) / math.tan(math.radians(args.fov) / 2.0)
    k = np.array([[fx, 0, w / 2.0], [0, fx, h / 2.0], [0, 0, 1]], dtype=np.float64)
    return k, np.zeros((5, 1))


def main():
    args = parse_args()
    dictionary = cv2.aruco.getPredefinedDictionary(DICTS[args.dict])

    if args.make_marker is not None:
        img = cv2.aruco.generateImageMarker(dictionary, args.make_marker, 600)
        img = cv2.copyMakeBorder(img, 60, 60, 60, 60, cv2.BORDER_CONSTANT, value=255)
        name = f"aruco_{args.dict}_id{args.make_marker}.png"
        cv2.imwrite(name, img)
        print(f"wrote {name} - print the black square at {args.size * 100:.1f} cm")
        return

    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    detector = cv2.aruco.ArucoDetector(dictionary, params)

    cap = cv2.VideoCapture(args.camera, cv2.CAP_DSHOW)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    cap.set(cv2.CAP_PROP_FPS, args.fps)
    if args.exposure is not None:
        cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25)  # DirectShow: 0.25 = manual
        cap.set(cv2.CAP_PROP_EXPOSURE, args.exposure)
    if not cap.isOpened():
        raise SystemExit(f"cannot open webcam {args.camera}")
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    k, dist = camera_model(args, w, h)

    half = args.size / 2.0
    obj_pts = np.array([[-half, half, 0], [half, half, 0], [half, -half, 0], [-half, -half, 0]],
                       dtype=np.float64)
    s = S_CV_TO_UNITY @ (S_MIRROR if not args.no_mirror else np.eye(3))
    body_rest = BODY_REST[args.rest]
    osc = StageOscSender(args.host, args.port)
    print(f"ArUco 6-DoF -> osc://{args.host}:{args.port}  ({w}x{h}, dict {args.dict})  Ctrl+C / Esc to quit")

    fps_t, fps_n, fps = time.perf_counter(), 0, 0.0
    found_n = 0
    last_keepalive = 0.0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            corners, ids, rejected = detector.detectMarkers(gray)

            found = False
            if ids is not None:
                flat = ids.flatten()
                idx = 0 if args.id < 0 else (int(np.where(flat == args.id)[0][0]) if args.id in flat else -1)
                if idx >= 0:
                    # SQPNP: IPPE / IPPE_SQUARE return flipped or NaN poses in OpenCV 5.0.0
                    # (verified with synthetic renders); SQPNP is global and needs no initial guess.
                    ok_pnp, rvec, tvec = cv2.solvePnP(obj_pts, corners[idx][0].astype(np.float64), k, dist,
                                                      flags=cv2.SOLVEPNP_SQPNP)
                    if ok_pnp and np.all(np.isfinite(rvec)) and np.all(np.isfinite(tvec)):
                        found = True
                        t = tvec.flatten()
                        r_cv, _ = cv2.Rodrigues(rvec)
                        r_u = s @ (r_cv @ R_REST.T) @ s.T   # marker rotation from its rest pose
                        # body = marker rotation applied to the body's rest attitude; pitch can
                        # reach +-90 (upright) - Unity rebuilds a quaternion, no gimbal issue
                        pitch, yaw, roll = unity_euler_from_matrix(r_u @ body_rest)
                        p_u = s @ t  # Unity-frame camera-space position, metres
                        nx = remap(p_u[0], -args.range_x, args.range_x)
                        ny = remap(p_u[1], -args.range_y, args.range_y)
                        nz = remap(p_u[2], args.near, args.far)
                        osc.pose6d(nx, ny, nz, pitch, yaw, roll)
                        if not args.no_preview:
                            cv2.aruco.drawDetectedMarkers(frame, [corners[idx]])
                            cv2.drawFrameAxes(frame, k, dist, rvec, tvec, args.size * 0.75)
                            cv2.putText(frame, f"xyz {nx:+.2f} {ny:+.2f} {nz:+.2f}", (10, 50),
                                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
                            cv2.putText(frame, f"pyr {pitch:+.0f} {yaw:+.0f} {roll:+.0f}", (10, 75),
                                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

            now = time.perf_counter()
            osc.tracked(found)
            if now - last_keepalive > 1.0:  # resend state so Unity recovers after a restart
                osc._last_tracked = None
                last_keepalive = now

            fps_n += 1
            found_n += found
            if now - fps_t >= 1.0:
                fps = fps_n / (now - fps_t)
                # one status line per second: lets you diagnose without looking at the preview
                print(f"{fps:5.1f} fps | brightness {gray.mean():5.1f} | markers {0 if ids is None else len(ids)} "
                      f"(ids {[] if ids is None else ids.flatten().tolist()}) | candidates rejected {len(rejected)} | "
                      f"tracked {found_n}/{fps_n} frames", flush=True)
                fps_n, found_n, fps_t = 0, 0, now
            if not args.no_preview:
                if not found and len(rejected):
                    # red = square-ish shapes whose bits could not be read (glare, blur, too small)
                    cv2.polylines(frame, [c.astype(np.int32) for c in rejected], True, (0, 0, 255), 1)
                cv2.putText(frame, f"{fps:.0f} fps  {'TRACKED' if found else 'lost'}", (10, 25),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0) if found else (0, 0, 255), 2)
                cv2.imshow("tracker_aruco_6dof", frame)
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
