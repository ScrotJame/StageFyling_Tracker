"""Tests for projector_calib: 4-corner wall calibration (pure functions, no camera)."""

import json
import os
import tempfile
import unittest

import numpy as np

import projector_calib as pc

# A keystoned projection area as a camera would see it (TL, TR, BR, BL; image y down).
SKEW = [(100.0, 80.0), (540.0, 60.0), (560.0, 420.0), (80.0, 400.0)]
TARGETS = [(-1.0, 1.0), (1.0, 1.0), (1.0, -1.0), (-1.0, -1.0)]


def diagonal_intersection(c):
    """Intersection of TL-BR and TR-BL: the point a homography maps to the wall centre."""
    (x1, y1), (x2, y2) = c[0], c[2]
    (x3, y3), (x4, y4) = c[1], c[3]
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    a, b = x1 * y2 - y1 * x2, x3 * y4 - y3 * x4
    return (a * (x3 - x4) - (x1 - x2) * b) / den, (a * (y3 - y4) - (y1 - y2) * b) / den


class ProjectorCalibTests(unittest.TestCase):
    def test_corners_map_to_unit_square(self):
        H = pc.homography(SKEW)
        for (u, v), (tx, ty) in zip(SKEW, TARGETS):
            x, y = pc.map_point(H, u, v)
            self.assertAlmostEqual(x, tx, places=6)
            self.assertAlmostEqual(y, ty, places=6)

    def test_diagonal_intersection_maps_to_centre(self):
        H = pc.homography(SKEW)
        x, y = pc.map_point(H, *diagonal_intersection(SKEW))
        self.assertAlmostEqual(x, 0.0, places=6)
        self.assertAlmostEqual(y, 0.0, places=6)

    def test_points_outside_are_clamped(self):
        H = pc.homography(SKEW)
        x, y = pc.map_point(H, 5000.0, -5000.0)
        self.assertLessEqual(abs(x), pc.LIMIT)
        self.assertLessEqual(abs(y), pc.LIMIT)

    def test_full_frame_fallback(self):
        H = pc.homography(pc.full_frame_corners(640, 480))
        x, y = pc.map_point(H, 0.0, 0.0)
        self.assertAlmostEqual(x, -1.0, places=6)
        self.assertAlmostEqual(y, 1.0, places=6)
        x, y = pc.map_point(H, 320.0, 240.0)
        self.assertAlmostEqual(x, 0.0, places=6)
        self.assertAlmostEqual(y, 0.0, places=6)

    def test_rejects_wrong_order(self):
        with self.assertRaises(ValueError):
            pc.homography([SKEW[0], SKEW[1], SKEW[3], SKEW[2]])  # bow-tie

    def test_rejects_counter_clockwise(self):
        with self.assertRaises(ValueError):
            pc.homography(list(reversed(SKEW)))

    def test_rejects_non_convex(self):
        with self.assertRaises(ValueError):
            pc.homography([(100.0, 80.0), (540.0, 60.0), (300.0, 200.0), (80.0, 400.0)])

    def test_rejects_non_finite(self):
        for bad in (float("nan"), float("inf")):
            corners = [list(c) for c in SKEW]
            corners[2][0] = bad
            with self.assertRaises(ValueError):
                pc.validate_corners(corners)

    def test_rejects_wrong_count(self):
        with self.assertRaises(ValueError):
            pc.validate_corners(SKEW[:3])

    def test_save_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "calib.json")
            pc.save(path, SKEW, 640, 480, camera=0)
            corners = pc.load(path, 640, 480)
            self.assertEqual(corners, SKEW)
            np.testing.assert_allclose(pc.homography(corners), pc.homography(SKEW))

    def test_load_rejects_resolution_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "calib.json")
            pc.save(path, SKEW, 640, 480, camera=0)
            with self.assertRaises(ValueError):
                pc.load(path, 1280, 720)

    def test_load_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            pc.load(os.path.join(tempfile.gettempdir(), "no_such_calib_file.json"), 640, 480)

    def test_load_rejects_malformed_file(self):
        malformed = [
            {"version": 1, "width": 640, "height": 480},  # missing corners_px
            [1, 2, 3],  # JSON root is a list, not an object
        ]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "calib.json")
            for content in malformed:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(content, f)
                with self.assertRaises(ValueError):
                    pc.load(path, 640, 480)


if __name__ == "__main__":
    unittest.main()
