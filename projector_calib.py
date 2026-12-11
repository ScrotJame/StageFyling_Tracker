"""Projector wall calibration for tracker_stage_projector.py.

The operator clicks the 4 corners of the projection area (the tape frame) in the camera image,
in this order: top-left, top-right, bottom-right, bottom-left. A homography then maps any camera
pixel (u, v) onto the normalised wall frame of stage_osc: x -1 = left edge .. +1 = right edge,
y -1 = bottom edge .. +1 = top edge. The tape frame must have the projector's aspect (16:9),
otherwise the picture is stretched relative to the performer.

Pure functions (OpenCV + numpy only, no camera, no MediaPipe) so they can be unit tested.
"""

import json

import cv2
import numpy as np

CORNER_NAMES = ("top-left", "top-right", "bottom-right", "bottom-left")
TARGET = np.float32([[-1.0, 1.0], [1.0, 1.0], [1.0, -1.0], [-1.0, -1.0]])
LIMIT = 1.5  # wall coordinates are clamped to [-LIMIT, LIMIT]
VERSION = 1


def validate_corners(corners):
    """Raise ValueError unless corners are 4 (u, v) pixels forming a convex quad clicked
    top-left, top-right, bottom-right, bottom-left (clockwise on screen; image y points down)."""
    pts = np.asarray(corners, dtype=np.float64)
    if pts.shape != (4, 2):
        raise ValueError(f"need 4 corners (u, v), got shape {pts.shape}")
    if not np.isfinite(pts).all():
        raise ValueError("corners must be finite numbers")
    for i in range(4):
        a, b, c = pts[i], pts[(i + 1) % 4], pts[(i + 2) % 4]
        e1, e2 = b - a, c - b
        cross = e1[0] * e2[1] - e1[1] * e2[0]  # > 0: clockwise turn on screen (y down)
        if cross <= 1.0:
            raise ValueError("corners must form a convex quad clicked top-left, top-right, "
                             "bottom-right, bottom-left")


def homography(corners):
    """3x3 matrix (float64) mapping camera pixels onto the normalised wall frame."""
    validate_corners(corners)
    return cv2.getPerspectiveTransform(np.float32(corners), TARGET)


def map_point(H, u, v, limit=LIMIT):
    """Camera pixel (u, v) -> wall (x, y), clamped to [-limit, limit]."""
    p = H @ np.array([float(u), float(v), 1.0])
    if abs(p[2]) < 1e-12:
        return 0.0, 0.0
    x, y = p[0] / p[2], p[1] / p[2]
    return float(np.clip(x, -limit, limit)), float(np.clip(y, -limit, limit))


def full_frame_corners(width, height):
    """Corners of the whole image: the fallback mapping before any calibration."""
    w, h = float(width), float(height)
    return [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]


def save(path, corners, width, height, camera):
    validate_corners(corners)
    data = {"version": VERSION, "camera": int(camera), "width": int(width), "height": int(height),
            "corners_px": [[float(u), float(v)] for u, v in corners]}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load(path, width, height):
    """Corners [(u, v)] x4 from a calibration file. FileNotFoundError when there is none;
    ValueError when it is broken or was made at another camera resolution."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    try:
        version = data.get("version")
        made = (int(data["width"]), int(data["height"]))
        corners = [(float(c[0]), float(c[1])) for c in data["corners_px"]]
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError(f"{path}: malformed calibration file ({exc})") from exc
    if version != VERSION:
        raise ValueError(f"{path}: unsupported version {version!r}")
    if made != (int(width), int(height)):
        raise ValueError(f"{path} was made at {made[0]}x{made[1]} but the camera runs at "
                         f"{width}x{height}: recalibrate (--calibrate or key C)")
    validate_corners(corners)
    return corners
