# Mức 2 – Tracker đứng trước màn chiếu + chế độ máy chiếu Unity: Kế hoạch triển khai

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Người diễn đứng trước tường (chưa có máy chiếu: khung băng dính 16:9) được webcam RGB theo dõi bằng MediaPipe Pose. Vị trí thân và hai tay khớp 1:1 với mép hình Unity; 4 động tác cánh tay (`v`, `open`, `two_cupped`, `swipe2`) điều khiển VFX sẵn có.

**Architecture:** Python (`PythonTracker_CPU`) thêm ba module thuần, không phụ thuộc MediaPipe nên test được: `projector_calib.py` (homography 4 góc), `body_engine.py` (đặc trưng chia theo bề rộng vai + luật YAML), và tracker `tracker_stage_projector.py` ghép chúng với MediaPipe Pose và OSC. Unity (`StageFlying`) thêm chế độ `-sfProjector`: `StageCoordinateMapper` ánh xạ `[-1, 1]` lên khung nhìn của `Cam_LED`, component `ProjectorMode` bật chế độ (ẩn avatar, khóa camera, tracker-only), và lưới căn `-sfProjectorGrid`. Hợp đồng OSC chỉ thêm quy ước `curl = -1` = không đo được.

**Tech Stack:** Python 3.13 (unittest, OpenCV 5.0, numpy, PyYAML) cho test; `.venv-mp` Python 3.11 + mediapipe 0.10.21 cho tracker; Unity 6000.3.10f1 HDRP 17.3, C#, NUnit EditMode (Unity Test Framework), OscJack.

**Spec:** [`../specs/2026-12-11-level2-projector-tracking-design.md`](../specs/2026-12-11-level2-projector-tracking-design.md). Người thực hiện đọc cả spec lẫn kế hoạch.

## Global Constraints

Các ràng buộc lấy từ `D:\StageFlying_PoC_Level_1\AGENTS.md` và spec; mọi task đều phải tuân thủ:

- **Hai repo git riêng:** `D:\StageFlying_PoC_Level_1\PythonTracker_CPU` (đang ở nhánh `level2/projector-tracking`) và `D:\StageFlying_PoC_Level_1\StageFlying`. Repo Unity hiện ở nhánh `feat/ocean-plunge-dive` (sạch); Task 5 tạo nhánh `level2/projector-tracking` từ đó. Thư mục gốc `D:\StageFlying_PoC_Level_1` (`docs/`, `report/`) **không** phải repo git: sửa file ở đó, không commit.
- **Ngôn ngữ:** tài liệu và báo cáo viết tiếng Việt; code và comment trong code viết tiếng Anh.
- **Hợp đồng OSC:** đổi quy ước phải sửa **đồng thời** `stage_osc.py`, `OscPerformerReceiver.cs` và `docs/SPEC.md` §5. Tọa độ gửi đi chuẩn hóa `[-1, 1]`; quy đổi ra mét chỉ làm ở `StageCoordinateMapper`.
- **Zero-alloc:** không cấp phát theo khung trong đường tracking/VFX Unity. **Không thêm hàm `OnGUI`** vào component.
- **Ngân sách GTX 1650:** GPU ≤ 14 ms/khung; VRAM ≤ 3,0 GB ở bản Build.
- **Mức 1 không đổi hành vi:** không có `-sfProjector` thì Unity chạy y như cũ. `tracker_mediapipe_hand.py`, `gesture_engine.py`, `gestures.yaml` **không sửa** (chỉ import `SwipeDetector` và `DIRECTIONS` từ `gesture_engine`).
- **Thay đổi lâu dài của scene** phải nằm trong `StageFlyingSetup.cs` (Run all ghi đè scene).
- **Layer:** nội dung lên màn LED đặt ở `StageWorld` (8). Near plane của `Cam_LED` = mặt phẳng bay + `backGap` (0,3 m).
- **Lưới căn và LatencyProbe không bao giờ bật khi diễn.**
- **Python:** test thuần chạy bằng Python hệ thống (`python`, 3.13, đã có cv2/numpy/yaml). Tracker chạy bằng `.venv-mp\Scripts\python` (không có pyyaml cho tới Task 1).
- **Unity qua MCP:** chỉ có tool Unity khi agent mở trong `D:\StageFlying_PoC_Level_1\StageFlying`. Sau khi sửa script: `refresh_unity` → `read_console` (0 lỗi). Test EditMode: `run_tests` (mode EditMode) hoặc Window → General → Test Runner. Thoát Play Mode trước khi biên dịch lại.
- Script C# mới sinh file `.meta` sau khi refresh: commit cả `.meta`.

## Bản đồ file

**PythonTracker_CPU**

| File | Loại | Trách nhiệm |
|---|---|---|
| `stage_osc.py` | Sửa | Thêm `CURL_UNKNOWN = -1.0` + mô tả trong docstring |
| `mock_performer_sender.py` | Sửa | Cờ `--curl-unknown` |
| `.gitignore` | Sửa | Bỏ qua `projector_calib.json` |
| `requirements.txt` | Sửa | Ghi chú pyyaml cho tracker mới |
| `projector_calib.py` | Mới | Kiểm tứ giác, homography, ánh xạ điểm, đọc/ghi JSON |
| `test_projector_calib.py` | Mới | unittest cho `projector_calib` |
| `body_engine.py` | Mới | `measure()` đặc trưng thân người, luật tư thế/sự kiện, tự nạp lại YAML |
| `body_gestures.yaml` | Mới | Luật 4 động tác |
| `test_body_engine.py` | Mới | unittest cho `body_engine` |
| `tracker_stage_projector.py` | Mới | Webcam + Pose + hiệu chỉnh + OSC + preview |
| `README.md` | Sửa | Bảng file + cách chạy |

**StageFlying** (đường dẫn từ `Assets/`)

| File | Loại | Trách nhiệm |
|---|---|---|
| `_StageCore/Network/OscPerformerReceiver.cs` | Sửa | Giữ `curl < 0` thành `CurlUnknown` |
| `_StageCore/Filters/HandsMotion.cs` | Sửa | `HandInfo.CurlKnown`, không lọc curl khi không biết |
| `_VFX/Scripts/AsteroidField.cs` | Sửa | Chỉ dùng curl khi `CurlKnown`; tay theo đường nhìn ở chế độ máy chiếu |
| `_StageCore/Filters/StageCoordinateMapper.cs` | Sửa | Ánh xạ màn (`projectorMode`) |
| `_StageCore/Cameras/StageCameraRig.cs` | Sửa | `RestingFlightPlaneDistance()` |
| `_StageCore/Cameras/ProjectorMode.cs` | Mới | Bật chế độ máy chiếu theo cờ `-sfProjector` |
| `_StageCore/Diagnostics/ProjectorGrid.cs` | Mới | Lưới căn `-sfProjectorGrid` vẽ lên RT_LED |
| `_StageCore/Editor/StageFlyingSetup.cs` | Sửa | Gắn `ProjectorMode` vào scene (Run all + menu 7) |
| `_StageCore/Editor/Tests/ProjectorModeTests.cs` | Mới | Test EditMode ánh xạ, ProjectorMode, curl không biết, chiếu tay |

**Thư mục gốc (không phải repo):** `docs/SPEC.md`, `docs/ARCHITECTURE.md`, `docs/USER_GUIDE.md`, `report/REPORT.md`, `report/L2_PHASE_1_LOG.md` (mới).

## Lệch so với spec phát hiện khi lập kế hoạch

Task 10 phải ghi các điểm này vào spec và log:

1. `OscPerformerReceiver.OnHand` đang `Mathf.Clamp01(curl)`, nên −1 bị nuốt thành 0. Phải sửa (Task 5).
2. `AsteroidField.MapHand` đặt lực tay theo hộp riêng (`handBoxCenter + Normalised × handBoxExtents`) và tính lực theo **khoảng cách 3D**, không qua `StageCoordinateMapper`. Ở chế độ máy chiếu, vị trí tay được chiếu dọc tia nhìn từ `Cam_LED` tới độ sâu của hộp tay (quy tắc 10 của AGENTS.md: tương tác theo đường nhìn). Thực hiện ở Task 7.
3. Preview OpenCV (font Hershey) không vẽ được dấu tiếng Việt, nên cảnh báo hiển thị là `NOT CALIBRATED - press C` thay cho "CHƯA HIỆU CHỈNH".
4. Tracker có thêm cờ `--max-seconds` để agent chạy thử tự động (smoke test).
5. Tracker mất hình camera ≥ 0,5 s: gửi untracked (tracked 0, hai tay 0, pose none) một lần, lặp lại mỗi giây trong lúc mất, reset engine; tiếp tục thử đọc (thêm khi review).
6. `projector_calib.load`: file hỏng cấu trúc -> `ValueError` (thêm khi review).
7. Hướng swipe tính trên ánh xạ không kẹp ±1,5 (vị trí gửi đi vẫn kẹp).
8. Task 8 Step 3: project Unity bật domain reload khi vào Play, nên `StageArgs.EditorOverride` đặt trước Play bị xóa. Chạy khô trong Editor: tick `forceInEditor` trên `ProjectorMode`, hoặc trong Play gọi `ProjectorMode.Apply()` rồi thêm component `ProjectorGrid` (đã làm cách này khi nghiệm thu #1). Bản Build không bị ảnh hưởng.
9. Task 8 Step 4: ô tay đúng chiều trục y (cyan ở góc trên-trái), không cần sửa `HandPixel`.

---

### Task 1: Hợp đồng `curl = -1`, mock `--curl-unknown`, chuẩn bị môi trường

**Files:**
- Modify: `PythonTracker_CPU/stage_osc.py` (docstring đoạn `/stage/hand/...` khoảng dòng 32–38; hằng số sau dòng 64)
- Modify: `PythonTracker_CPU/mock_performer_sender.py` (docstring dòng ~15–21, argparse dòng ~221–224, vòng gửi tay dòng ~276–279)
- Modify: `PythonTracker_CPU/.gitignore`, `PythonTracker_CPU/requirements.txt`

**Interfaces:**
- Produces: `stage_osc.CURL_UNKNOWN: float = -1.0` (Task 4 dùng); `mock_performer_sender.py --hands --curl-unknown` (Task 8 dùng).

- [ ] **Step 1: Thêm hằng số vào `stage_osc.py`**

Ngay sau dòng `HAND_ADDRESSES = {"left": ADDR_HAND_LEFT, "right": ADDR_HAND_RIGHT}` thêm:

```python
CURL_UNKNOWN = -1.0  # curl argument of /stage/hand/*: the tracker cannot measure finger curl
```

Trong docstring, ngay sau câu `... (gestures.yaml, section two_hand_poses).` thêm đoạn:

```text
curl = -1 (CURL_UNKNOWN) means "not measured": the body tracker (tracker_stage_projector.py)
sees only wrists from 3-5 m, not fingers. Unity then ignores the curl and relies on the named
pose (/stage/pose) alone; values 0..1 keep their meaning.
```

- [ ] **Step 2: Thêm cờ `--curl-unknown` vào mock**

Trong `main()` của `mock_performer_sender.py`, sau dòng `p.add_argument("--hands-period", ...)` thêm:

```python
    p.add_argument("--curl-unknown", action="store_true",
                   help="with --hands: send curl = -1 (CURL_UNKNOWN) like the projector body tracker")
```

Ngay sau dòng `args = p.parse_args()` thêm:

```python
    if args.curl_unknown and not args.hands:
        p.error("--curl-unknown needs --hands")
```

Sửa import đầu file: thêm `CURL_UNKNOWN` vào dòng `from stage_osc import ...` (giữ nguyên các tên đang import).

Trong vòng gửi tay, thay:

```python
                        osc.hand(side, True, clamp(hx + random.gauss(0, j)), clamp(hy + random.gauss(0, j)),
                                 clamp(hz + random.gauss(0, j)), clamp(c + random.gauss(0, j), 0.0, 1.0))
```

bằng:

```python
                        curl = CURL_UNKNOWN if args.curl_unknown else clamp(c + random.gauss(0, j), 0.0, 1.0)
                        osc.hand(side, True, clamp(hx + random.gauss(0, j)), clamp(hy + random.gauss(0, j)),
                                 clamp(hz + random.gauss(0, j)), curl)
```

Trong docstring đầu file, sau dòng `python mock_performer_sender.py --hands --hands-period 8 ...` thêm:

```text
    python mock_performer_sender.py --hands --curl-unknown      # curl = -1 like tracker_stage_projector.py
```

- [ ] **Step 3: `.gitignore` và `requirements.txt`**

Thêm vào cuối `.gitignore`:

```text
projector_calib.json
```

Trong `requirements.txt`, sửa dòng pyyaml thành:

```text
pyyaml>=6.0   # gestures.yaml / body_gestures.yaml (tracker_mediapipe_hand.py, tracker_stage_projector.py)
```

- [ ] **Step 4: Cài pyyaml vào `.venv-mp`** (hiện thiếu, `import yaml` lỗi)

Run: `cd D:\StageFlying_PoC_Level_1\PythonTracker_CPU; .venv-mp\Scripts\python -m pip install pyyaml`
rồi `.venv-mp\Scripts\python -c "import yaml, cv2, mediapipe; print('ok')"`
Expected: `ok`

- [ ] **Step 5: Kiểm**

Run: `python -m py_compile stage_osc.py mock_performer_sender.py; python -c "from stage_osc import CURL_UNKNOWN; assert CURL_UNKNOWN == -1.0; print('ok')"; python mock_performer_sender.py --curl-unknown`
Expected: `ok`, sau đó mock báo lỗi argparse `--curl-unknown needs --hands` (exit code 2).

- [ ] **Step 6: Commit**

```bash
git add stage_osc.py mock_performer_sender.py .gitignore requirements.txt
git commit -m "feat(osc): curl = -1 means unknown; mock --curl-unknown"
```

---

### Task 2: `projector_calib.py` – homography 4 góc

**Files:**
- Create: `PythonTracker_CPU/projector_calib.py`
- Test: `PythonTracker_CPU/test_projector_calib.py`

**Interfaces:**
- Produces (Task 4 dùng):
  - `CORNER_NAMES: tuple[str, ...]` = `("top-left", "top-right", "bottom-right", "bottom-left")`
  - `LIMIT = 1.5`
  - `validate_corners(corners) -> None` (ném `ValueError`)
  - `homography(corners) -> np.ndarray` (3×3 float64, pixel → wall)
  - `map_point(H, u, v, limit=LIMIT) -> tuple[float, float]`
  - `full_frame_corners(width, height) -> list[tuple[float, float]]`
  - `save(path, corners, width, height, camera) -> None`
  - `load(path, width, height) -> list[tuple[float, float]]` (ném `FileNotFoundError`, `ValueError`)

- [ ] **Step 1: Viết test (sẽ fail)**

`test_projector_calib.py`:

```python
"""Tests for projector_calib: 4-corner wall calibration (pure functions, no camera)."""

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


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Chạy test, xác nhận fail**

Run: `cd D:\StageFlying_PoC_Level_1\PythonTracker_CPU; python -m unittest test_projector_calib -v`
Expected: FAIL / ERROR `ModuleNotFoundError: No module named 'projector_calib'`

- [ ] **Step 3: Viết `projector_calib.py`**

```python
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
    if data.get("version") != VERSION:
        raise ValueError(f"{path}: unsupported version {data.get('version')!r}")
    made = (int(data["width"]), int(data["height"]))
    if made != (int(width), int(height)):
        raise ValueError(f"{path} was made at {made[0]}x{made[1]} but the camera runs at "
                         f"{width}x{height}: recalibrate (--calibrate or key C)")
    corners = [(float(c[0]), float(c[1])) for c in data["corners_px"]]
    validate_corners(corners)
    return corners
```

- [ ] **Step 4: Chạy test, xác nhận pass**

Run: `python -m unittest test_projector_calib -v`
Expected: 11 test `ok`.

- [ ] **Step 5: Commit**

```bash
git add projector_calib.py test_projector_calib.py
git commit -m "feat(level2): projector wall calibration (4-corner homography)"
```

---

### Task 3: `body_engine.py` + `body_gestures.yaml`

**Files:**
- Create: `PythonTracker_CPU/body_engine.py`, `PythonTracker_CPU/body_gestures.yaml`
- Test: `PythonTracker_CPU/test_body_engine.py`

**Interfaces:**
- Consumes: `gesture_engine.SwipeDetector(distance, window, rearm)` với `.update(t, x, y, scale) -> (dx, dy) | None` và `.reset()`; `gesture_engine.DIRECTIONS = {"right": 0.0, "up": 90.0, "left": 180.0, "down": -90.0}` (độ, hệ y hướng lên).
- Produces (Task 4 dùng):
  - `NONE = "none"`, `POINTS = ("nose", "left_shoulder", "right_shoulder", "left_wrist", "right_wrist")`, `FEATURES` (tuple tên đặc trưng)
  - `measure(points: dict) -> dict` (khóa = `FEATURES` + `"S"`; giá trị float / bool / None)
  - `class BodyEngine(path)` với `.update(t, points, to_wall=None) -> (pose: str, events: list[tuple[str, float, float]], feats: dict)`, `.check_reload() -> str | None`, `.summary() -> str`, `.reset()`
  - `points`: dict tên điểm → `(u, v)` pixel ảnh (y hướng xuống) hoặc `None`. `to_wall`: hàm `(u, v) -> (x, y)` hệ tường; mặc định `(u, -v)`.

- [ ] **Step 1: Viết test (sẽ fail)**

`test_body_engine.py`:

```python
"""Tests for body_engine: body features, pose rules, swipe/hold events, YAML reload."""

import os
import shutil
import tempfile
import unittest

from body_engine import NONE, BodyEngine, measure

HERE = os.path.dirname(os.path.abspath(__file__))
YAML_PATH = os.path.join(HERE, "body_gestures.yaml")
FPS = 60.0


def body(S=100.0, cx=320.0, cy=200.0, lw=None, rw=None):
    """Five Pose points (pixels, image y down) of a performer facing the camera.
    Wrist offsets are (right, up) in shoulder widths from the mid-shoulder point. The person's
    LEFT side appears on the image RIGHT (camera faces the performer, image not mirrored)."""
    def pt(off):
        return None if off is None else (cx + off[0] * S, cy - off[1] * S)
    return {"nose": (cx, cy - 0.8 * S), "left_shoulder": (cx + 0.5 * S, cy),
            "right_shoulder": (cx - 0.5 * S, cy), "left_wrist": pt(lw), "right_wrist": pt(rw)}


V = dict(lw=(1.1, 1.6), rw=(-1.1, 1.6))         # both hands above the head, apart
OPEN = dict(lw=(2.0, 0.0), rw=(-2.0, 0.0))      # arms spread at shoulder height
CUPPED = dict(lw=(0.2, -1.0), rw=(-0.2, -1.0))  # wrists together in front of the belly
REST = dict(lw=(0.6, -2.2), rw=(-0.6, -2.2))    # arms hanging


def settle(engine, pts, t0=0.0, frames=5):
    pose = None
    for i in range(frames):
        pose, _, _ = engine.update(t0 + i / FPS, pts)
    return pose


class MeasureTests(unittest.TestCase):
    def test_features(self):
        f = measure(body(**CUPPED))
        self.assertAlmostEqual(f["S"], 100.0)
        self.assertAlmostEqual(f["wrist_gap"], 0.4)
        self.assertAlmostEqual(f["spread"], 0.4)
        self.assertAlmostEqual(f["left_height"], -1.0)
        self.assertAlmostEqual(f["right_height"], -1.0)
        self.assertFalse(f["left_above_head"])
        self.assertTrue(measure(body(**V))["right_above_head"])

    def test_missing_wrist_gives_none(self):
        f = measure(body(lw=(0.2, -1.0), rw=None))
        self.assertIsNone(f["wrist_gap"])
        self.assertIsNone(f["right_height"])
        self.assertAlmostEqual(f["left_height"], -1.0)

    def test_missing_shoulders_gives_all_none(self):
        pts = body(**CUPPED)
        pts["left_shoulder"] = None
        f = measure(pts)
        self.assertIsNone(f["S"])
        self.assertIsNone(f["wrist_gap"])


class PoseTests(unittest.TestCase):
    def setUp(self):
        self.engine = BodyEngine(YAML_PATH)

    def test_each_pose(self):
        for pts, want in ((V, "v"), (OPEN, "open"), (CUPPED, "two_cupped"), (REST, NONE)):
            self.engine.reset()
            self.assertEqual(settle(self.engine, body(**pts)), want, want)

    def test_scale_invariant(self):
        for S in (40.0, 120.0):
            for pts, want in ((V, "v"), (OPEN, "open"), (CUPPED, "two_cupped"), (REST, NONE)):
                self.engine.reset()
                self.assertEqual(settle(self.engine, body(S=S, **pts)), want, f"{want} at S={S}")

    def test_body_lost_gives_none(self):
        settle(self.engine, body(**V))
        pts = body(**V)
        pts["left_shoulder"] = pts["right_shoulder"] = None
        self.assertEqual(settle(self.engine, pts, t0=1.0), NONE)

    def test_debounce(self):
        settle(self.engine, body(**REST))
        pose = None
        for i in range(2):  # debounce_frames = 3
            pose, _, _ = self.engine.update(1.0 + i / FPS, body(**V))
        self.assertEqual(pose, NONE)
        pose, _, _ = self.engine.update(1.0 + 2 / FPS, body(**V))
        self.assertEqual(pose, "v")


class SwipeTests(unittest.TestCase):
    def setUp(self):
        self.engine = BodyEngine(YAML_PATH)

    def run_frames(self, frames):
        events = []
        for i, pts in enumerate(frames):
            _, ev, _ = self.engine.update(i / FPS, pts)
            events.extend(ev)
        return events

    def test_arm_sweep_fires_with_direction(self):
        # right wrist sweeps 2 shoulder widths towards image +x in 0.2 s
        frames = [body(lw=REST["lw"], rw=(-1.5 + 2.0 * i / 12, -0.5)) for i in range(13)]
        events = self.run_frames(frames)
        self.assertEqual([e[0] for e in events], ["swipe2"])
        self.assertGreater(events[0][1], 0.9)  # dx (wall frame, default to_wall keeps x)

    def test_whole_body_translation_does_not_fire(self):
        frames = [body(cx=200.0 + 200.0 * i / 12, **REST) for i in range(13)]
        self.assertEqual(self.run_frames(frames), [])

    def test_to_wall_mirrors_direction(self):
        frames = [body(lw=REST["lw"], rw=(-1.5 + 2.0 * i / 12, -0.5)) for i in range(13)]
        events = []
        for i, pts in enumerate(frames):
            _, ev, _ = self.engine.update(i / FPS, pts, to_wall=lambda u, v: (-u, -v))
            events.extend(ev)
        self.assertLess(events[0][1], -0.9)


class YamlTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "body.yaml")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)

    def test_hold_event_fires_once(self):
        self.write("poses:\n  v: {when: {left_above_head: true, right_above_head: true}}\n"
                   "events:\n  v_hold: {type: hold, pose: v, seconds: 0.5}\n")
        engine = BodyEngine(self.path)
        names = []
        for i in range(90):  # 1.5 s holding "v"
            _, ev, _ = engine.update(i / FPS, body(**V))
            names += [e[0] for e in ev]
        self.assertEqual(names, ["v_hold"])

    def test_bad_yaml_keeps_rules(self):
        shutil.copy(YAML_PATH, self.path)
        engine = BodyEngine(self.path)
        self.write("poses: [broken")
        st = os.stat(self.path)
        os.utime(self.path, (st.st_atime, st.st_mtime + 10))
        msg = engine.check_reload()
        self.assertIn("NOT reloaded", msg)
        self.assertEqual(settle(engine, body(**V)), "v")

    def test_unknown_feature_rejected(self):
        self.write("poses:\n  bad: {when: {elbow: {min: 1}}}\n")
        with self.assertRaises(ValueError):
            BodyEngine(self.path)

    def test_reserved_name_rejected(self):
        self.write("poses:\n  none: {when: {spread: {min: 1}}}\n")
        with self.assertRaises(ValueError):
            BodyEngine(self.path)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Chạy test, xác nhận fail**

Run: `python -m unittest test_body_engine -v`
Expected: ERROR `ModuleNotFoundError: No module named 'body_engine'`

- [ ] **Step 3: Viết `body_gestures.yaml`** (ngưỡng đúng như spec §3.4)

```yaml
# Động tác THÂN NGƯỜI cho tracker_stage_projector.py (đọc bởi body_engine.py).
# Sửa file này rồi Save: tracker tự nạp lại trong ~1 giây (file lỗi thì giữ bản cũ).
#
# Tracker gửi sang Unity bằng TÊN (giữ tên của mức 1 để Unity không phải sửa binding):
#   /stage/pose  s <tên tư thế>              ("none" = không có)
#   /stage/event s <tên sự kiện> f dx dy dz   (hướng trên mặt tường, 0 0 0 nếu không có)
#
# Đặc trưng (preview hiện giá trị để chỉnh ngưỡng). S = bề rộng vai trong ảnh, mọi khoảng cách
# chia cho S nên không phụ thuộc người đứng xa / gần camera:
#   wrist_gap         khoảng cách hai cổ tay / S
#   spread            khoảng cách NGANG hai cổ tay / S
#   left_height       (y vai trái - y cổ tay trái) / S; dương = cổ tay cao hơn vai
#   right_height      tương tự bên phải
#   left_above_head   cổ tay trái cao hơn mũi (true / false)
#   right_above_head  tương tự bên phải
# Trái / phải = tay thật của người diễn.
#
# Tư thế: xét từ trên xuống, tư thế ĐẦU TIÊN khớp được chọn.
#   when: {đặc_trưng: {min: .., max: ..}}   (có thể bỏ một đầu)   hoặc   {đặc_trưng: true/false}

settings:
  debounce_frames: 3   # số khung liên tiếp một tư thế phải giữ trước khi được tính
  unmatched: none      # không khớp tư thế nào: none = gửi "none", keep = giữ tư thế trước

poses:
  v:            # hai tay giơ cao chữ V qua đầu -> cá xoay quanh (FishBoids "v" = Orbit)
    when: {left_above_head: true, right_above_head: true, wrist_gap: {min: 1.8}}

  open:         # dang rộng hai cánh tay ngang vai
    when: {spread: {min: 2.6}, left_height: {min: -0.6, max: 0.8}, right_height: {min: -0.6, max: 0.8}}

  two_cupped:   # hai cổ tay khép lại trước ngực / bụng -> thiên thạch (AsteroidField tự kiểm việc nâng lên)
    when: {wrist_gap: {max: 0.8}, left_height: {min: -2.5, max: 0.5}, right_height: {min: -2.5, max: 0.5}}

# Sự kiện một lần.
#   type: swipe  -> cổ tay vung nhanh (đo SO VỚI tâm vai: đi lại / bước ngang không tính)
#       hand:      any | left | right
#       distance:  quãng đường tối thiểu (tính theo S) ...
#       window:    ... trong khoảng thời gian này (giây)
#       rearm:     sau một lần vung phải giữ yên tay chừng này giây mới vung tiếp
#       direction: any | left | right | up | down  (lệch tối đa "cone" độ, mặc định 45)
#       pose:      (tùy chọn) chỉ nhận khi đang giữ tư thế này
#   type: hold   -> giữ tư thế "pose" đủ "seconds" giây (bắn một lần mỗi lần vào tư thế)
events:
  swipe2:       # vung nhanh cả cánh tay ngang người -> cá phóng theo hướng vung
    type: swipe
    hand: any
    distance: 1.5
    window: 0.3
    rearm: 0.5
    direction: any
```

- [ ] **Step 4: Viết `body_engine.py`**

```python
"""Config-driven BODY gestures for the projector tracker (tracker_stage_projector.py).

Reads body_gestures.yaml and turns five MediaPipe Pose points (nose, both shoulders, both
wrists; camera pixels, image y down) into a named POSE (held, debounced) and named one-shot
EVENTS (swipe, hold). Every distance is divided by the shoulder width S, so the rules do not
depend on how far the performer stands from the camera.

Features (None when a needed point is missing):
    wrist_gap           distance between the wrists / S
    spread              horizontal distance between the wrists / S
    left_height         (left shoulder y - left wrist y) / S, + = wrist above the shoulder
    right_height        same, right side
    left_above_head     left wrist above the nose (bool)
    right_above_head    same, right side
"Left" / "right" are the performer's real sides (MediaPipe Pose labels on an unmirrored image).

    engine = BodyEngine("body_gestures.yaml")
    pose, events, feats = engine.update(t, points, to_wall)
    # points: {"nose", "left_shoulder", "right_shoulder", "left_wrist", "right_wrist"} -> (u, v) or None
    # to_wall: (u, v) -> (x, y) in the normalised wall frame (default: (u, -v));
    # events: [(name, dx, dy)], (dx, dy) a unit direction in that frame, or (0, 0)

Swipes reuse gesture_engine.SwipeDetector on the wrist position RELATIVE to the mid-shoulder
point, so walking or stepping sideways does not count as a swipe.
"""

import math
import os

import yaml

from gesture_engine import DIRECTIONS, SwipeDetector

NONE = "none"
POINTS = ("nose", "left_shoulder", "right_shoulder", "left_wrist", "right_wrist")
RANGE_FEATURES = ("wrist_gap", "spread", "left_height", "right_height")
BOOL_FEATURES = ("left_above_head", "right_above_head")
FEATURES = RANGE_FEATURES + BOOL_FEATURES
SIDES = ("left", "right")
DEFAULT_SETTINGS = {"debounce_frames": 3, "unmatched": "none"}


def measure(points):
    """Feature dict (see module doc) plus "S" (shoulder width, px). All None without both shoulders."""
    feats = {name: None for name in FEATURES}
    feats["S"] = None
    ls, rs = points.get("left_shoulder"), points.get("right_shoulder")
    if ls is None or rs is None:
        return feats
    s = math.hypot(ls[0] - rs[0], ls[1] - rs[1])
    if s < 1.0:
        return feats
    feats["S"] = s
    lw, rw, nose = points.get("left_wrist"), points.get("right_wrist"), points.get("nose")
    if lw is not None and rw is not None:
        feats["wrist_gap"] = math.hypot(lw[0] - rw[0], lw[1] - rw[1]) / s
        feats["spread"] = abs(lw[0] - rw[0]) / s
    for side, wrist, shoulder in (("left", lw, ls), ("right", rw, rs)):
        if wrist is None:
            continue
        feats[f"{side}_height"] = (shoulder[1] - wrist[1]) / s
        if nose is not None:
            feats[f"{side}_above_head"] = wrist[1] < nose[1]
    return feats


def _image_to_up(u, v):
    return u, -v


def _in_cone(dx, dy, direction, cone):
    if direction == "any":
        return True
    ang = math.degrees(math.atan2(dy, dx))
    diff = (ang - DIRECTIONS[direction] + 180.0) % 360.0 - 180.0
    return abs(diff) <= cone


class BodyPoseRule:
    def __init__(self, name, spec):
        self.name = name
        if not isinstance(spec, dict) or not isinstance(spec.get("when"), dict) or not spec["when"]:
            raise ValueError(f"poses.{name}: needs a non-empty 'when:' map")
        self.conds = []
        for feat, cond in spec["when"].items():
            where = f"poses.{name}.when.{feat}"
            if feat in BOOL_FEATURES:
                if not isinstance(cond, bool):
                    raise ValueError(f"{where}: use true / false")
                self.conds.append((feat, cond))
            elif feat in RANGE_FEATURES:
                if not isinstance(cond, dict) or not cond or not set(cond) <= {"min", "max"}:
                    raise ValueError(f"{where}: use {{min: .., max: ..}}")
                lo = float(cond["min"]) if "min" in cond else None
                hi = float(cond["max"]) if "max" in cond else None
                self.conds.append((feat, (lo, hi)))
            else:
                raise ValueError(f"{where}: unknown feature (use one of {', '.join(FEATURES)})")

    def match(self, feats):
        for feat, cond in self.conds:
            v = feats.get(feat)
            if v is None:
                return False
            if isinstance(cond, bool):
                if v != cond:
                    return False
            else:
                lo, hi = cond
                if (lo is not None and v < lo) or (hi is not None and v > hi):
                    return False
        return True


class BodyEventRule:
    def __init__(self, name, spec, pose_names):
        self.name = name
        if not isinstance(spec, dict):
            raise ValueError(f"events.{name}: expected a map")
        self.type = str(spec.get("type", "")).lower()
        self.pose = spec.get("pose")
        if self.pose is not None and self.pose not in pose_names:
            raise ValueError(f"events.{name}.pose: unknown pose '{self.pose}'")
        if self.type == "swipe":
            self.hand = str(spec.get("hand", "any")).lower()
            if self.hand not in ("any",) + SIDES:
                raise ValueError(f"events.{name}.hand: use any / left / right")
            self.direction = str(spec.get("direction", "any")).lower()
            if self.direction != "any" and self.direction not in DIRECTIONS:
                raise ValueError(f"events.{name}.direction: use any / left / right / up / down")
            self.cone = float(spec.get("cone", 45.0))
            if "distance" not in spec or "window" not in spec:
                raise ValueError(f"events.{name}: swipe needs distance and window")
            distance, window = float(spec["distance"]), float(spec["window"])
            rearm = float(spec.get("rearm", 0.4))
            self.detectors = {side: SwipeDetector(distance, window, rearm) for side in SIDES}
        elif self.type == "hold":
            if self.pose is None or "seconds" not in spec:
                raise ValueError(f"events.{name}: hold needs pose and seconds")
            self.seconds = float(spec["seconds"])
            self.fired = False
        else:
            raise ValueError(f"events.{name}.type: use swipe / hold")

    def reset(self):
        if self.type == "swipe":
            for d in self.detectors.values():
                d.reset()
        else:
            self.fired = False


class BodyEngine:
    def __init__(self, path):
        self.path = path
        self._mtime = None
        self._load()
        self.reset()

    # ---- config ----

    def _load(self):
        with open(self.path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if not isinstance(data, dict):
            raise ValueError("top level must be a map (settings / poses / events)")
        settings = dict(DEFAULT_SETTINGS)
        settings.update(data.get("settings") or {})
        settings["debounce_frames"] = max(1, int(settings["debounce_frames"]))
        settings["unmatched"] = str(settings["unmatched"]).lower()
        if settings["unmatched"] not in ("keep", "none"):
            raise ValueError("settings.unmatched: use keep / none")
        poses = [BodyPoseRule(n, s) for n, s in (data.get("poses") or {}).items()]
        names = {p.name for p in poses}
        if NONE in names:
            raise ValueError(f"poses: '{NONE}' is reserved (no pose)")
        events = [BodyEventRule(n, s, names) for n, s in (data.get("events") or {}).items()]
        self.settings, self.poses, self.events = settings, poses, events
        self._mtime = os.path.getmtime(self.path)

    def check_reload(self):
        """Reload the YAML if it changed. Returns a message to print, or None."""
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            return None
        if m == self._mtime:
            return None
        try:
            self._load()
        except Exception as exc:  # keep running with the previous definitions
            self._mtime = m
            return f"body gestures: NOT reloaded, error in {os.path.basename(self.path)}: {exc}"
        self.reset()
        return f"body gestures: reloaded {self.summary()}"

    def summary(self):
        return (f"{len(self.poses)} poses ({', '.join(p.name for p in self.poses) or '-'}), "
                f"{len(self.events)} events ({', '.join(e.name for e in self.events) or '-'})")

    # ---- runtime ----

    def reset(self):
        self.pose = NONE
        self.pose_since = None
        self._candidate, self._count = None, 0
        for e in self.events:
            e.reset()

    def classify(self, feats):
        for p in self.poses:
            if p.match(feats):
                return p.name
        return None

    def update(self, t, points, to_wall=None):
        """One frame. Returns (pose, events, feats); see the module doc."""
        to_wall = to_wall or _image_to_up
        feats = measure(points)
        if feats["S"] is None:
            raw = NONE  # body lost
        else:
            raw = self.classify(feats)
            if raw is None:
                raw = NONE if self.settings["unmatched"] == "none" else self.pose
        if raw == self._candidate:
            self._count += 1
        else:
            self._candidate, self._count = raw, 1
        if self._count >= self.settings["debounce_frames"] and raw != self.pose:
            self.pose, self.pose_since = raw, t
            for e in self.events:
                if e.type == "hold":
                    e.fired = False
        events = []
        for e in self.events:
            ev = self._hold(e, t) if e.type == "hold" else self._swipe(e, t, points, feats, to_wall)
            if ev is not None:
                events.append(ev)
        return self.pose, events, feats

    def _hold(self, e, t):
        if e.fired or self.pose != e.pose or self.pose_since is None:
            return None
        if t - self.pose_since >= e.seconds:
            e.fired = True
            return e.name, 0.0, 0.0
        return None

    def _swipe(self, e, t, points, feats, to_wall):
        if feats["S"] is None or (e.pose is not None and self.pose != e.pose):
            e.reset()
            return None
        ls, rs = points["left_shoulder"], points["right_shoulder"]
        cx, cy = (ls[0] + rs[0]) / 2.0, (ls[1] + rs[1]) / 2.0
        fired = None
        for side in SIDES:
            det = e.detectors[side]
            wrist = points.get(f"{side}_wrist")
            if wrist is None or (e.hand != "any" and e.hand != side):
                det.reset()
                continue
            d = det.update(t, wrist[0] - cx, wrist[1] - cy, feats["S"])
            if d is None or fired is not None:
                continue
            # Direction on the wall: the image displacement d that ends at the wrist's current spot.
            x1, y1 = to_wall(wrist[0], wrist[1])
            x0, y0 = to_wall(wrist[0] - d[0], wrist[1] - d[1])
            dx, dy = x1 - x0, y1 - y0
            n = math.hypot(dx, dy)
            if n < 1e-9 or not _in_cone(dx, dy, e.direction, e.cone):
                continue
            fired = (e.name, dx / n, dy / n)
        return fired
```

- [ ] **Step 5: Chạy test, xác nhận pass**

Run: `python -m unittest test_body_engine test_projector_calib test_two_cupped -v`
Expected: tất cả `ok` (`test_two_cupped` của mức 1 vẫn pass, chứng tỏ `gesture_engine` không bị ảnh hưởng).

- [ ] **Step 6: Commit**

```bash
git add body_engine.py body_gestures.yaml test_body_engine.py
git commit -m "feat(level2): body gesture engine (shoulder-width features, YAML rules, swipe/hold)"
```

---

### Task 4: `tracker_stage_projector.py`

**Files:**
- Create: `PythonTracker_CPU/tracker_stage_projector.py`
- Modify: `PythonTracker_CPU/README.md` (bảng file + mục "Mức 2: đứng trước màn chiếu")

**Interfaces:**
- Consumes: Task 1 `CURL_UNKNOWN`; Task 2 `projector_calib.*`; Task 3 `BodyEngine`, `POINTS`; `stage_osc.StageOscSender` (`pos`, `tracked`, `hand(side, tracked, x, y, z, curl)`, `pose`, `event`, `keep_alive`), `stage_osc.POSE_NONE`.
- Produces: tiến trình gửi OSC theo spec §2 (Task 8 và nghiệm thu thủ công dùng).

- [ ] **Step 1: Viết tracker**

```python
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


def draw_preview(frame, H, corners, calibrated, landmarks, hands_px, wall_hands, pose_name, feats, fps, ms):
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
    with mp_pose.Pose(model_complexity=args.model, smooth_landmarks=False, enable_segmentation=False,
                      min_detection_confidence=0.5, min_tracking_confidence=0.5) as pose_model:
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    continue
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

                pose_name, events, feats = engine.update(t, points, to_wall)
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
                if args.max_seconds and now - t0 >= args.max_seconds:
                    break
                if args.no_preview:
                    continue

                draw_preview(frame, H, corners, calibrated, res.pose_landmarks, hands_px, wall_hands,
                             pose_name, feats, fps, ms)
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
                        except ValueError as exc:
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
```

- [ ] **Step 2: Kiểm cú pháp và `--help`**

Run: `.venv-mp\Scripts\python -m py_compile tracker_stage_projector.py; .venv-mp\Scripts\python tracker_stage_projector.py --help`
Expected: in docstring + danh sách cờ, không lỗi import.

- [ ] **Step 3: Smoke test với webcam** (bỏ qua nếu không có webcam; ghi lại lý do)

Run: `.venv-mp\Scripts\python tracker_stage_projector.py --no-preview --max-seconds 6`
Expected: dòng `WARNING: projector_calib.json not found ...`, rồi mỗi giây một dòng `xx.x fps  yy.y ms/frame  body=...`, tự thoát sau ~6 s. Ghi số FPS (model 1) để đưa vào log Task 10. Nếu < 25 fps, chạy lại với `--model 0` và ghi cả hai số.

- [ ] **Step 4: Cập nhật `README.md`**

Thêm 4 dòng vào bảng file:

```markdown
| `tracker_stage_projector.py` | **Mức 2**: người đứng trước màn chiếu. MediaPipe Pose + hiệu chỉnh 4 góc → vị trí thân, hai tay (`curl = -1`), động tác từ `body_gestures.yaml` |
| `projector_calib.py` | Hiệu chỉnh 4 góc màn chiếu (homography), lưu `projector_calib.json` |
| `body_engine.py` | Đo thân người (chia theo bề rộng vai) và áp luật trong `body_gestures.yaml` |
| `body_gestures.yaml` | **Động tác cánh tay** mức 2 (`v`, `open`, `two_cupped`, `swipe2`); Save là có hiệu lực |
```

Thêm mục cuối file:

````markdown
## Mức 2: đứng trước màn chiếu

1. Dán khung băng dính **đúng tỉ lệ 16:9** (ví dụ 3,0 × 1,69 m) lên tường. Đặt webcam **ở chỗ sẽ treo máy chiếu**, nhìn trọn khung.
2. Hiệu chỉnh: `.venv-mp\Scripts\python tracker_stage_projector.py --calibrate`, click 4 góc theo thứ tự trên-trái → trên-phải → dưới-phải → dưới-trái, Enter để lưu.
3. Chạy: `.venv-mp\Scripts\python tracker_stage_projector.py` (phòng tối: thêm `--exposure -6`; dưới 25 fps: `--model 0`).
4. Unity: `StageFlying.exe -sfProjector` (thêm `-sfProjectorGrid` để hiện dấu góc và chấm tay khi test).
5. Chỉnh ngưỡng động tác trong `body_gestures.yaml` theo giá trị hiện trên preview.

Test không cần camera: `python -m unittest test_body_engine test_projector_calib -v`.
````

- [ ] **Step 5: Commit**

```bash
git add tracker_stage_projector.py README.md
git commit -m "feat(level2): projector body tracker (Pose + wall calibration + body gestures)"
```

---

### Task 5: Unity – nhận `curl = -1` (receiver, HandsMotion, AsteroidField)

**Files:**
- Modify: `StageFlying/Assets/_StageCore/Network/OscPerformerReceiver.cs` (comment đầu file dòng ~10; `HandSample.curl` dòng ~34; hằng số sau dòng 60; `OnHand` dòng ~352–362)
- Modify: `StageFlying/Assets/_StageCore/Filters/HandsMotion.cs` (`HandInfo` dòng ~16–25; lớp `Hand` dòng ~71–89; `Step` dòng ~148–190)
- Modify: `StageFlying/Assets/_VFX/Scripts/AsteroidField.cs` (`UpdateLevitation` dòng ~505; `MapHand` dòng ~670–679)
- Test: `StageFlying/Assets/_StageCore/Editor/Tests/ProjectorModeTests.cs` (tạo mới; các task sau thêm test vào)

**Interfaces:**
- Produces: `OscPerformerReceiver.CurlUnknown = -1f`; `HandInfo.CurlKnown: bool` (Task 7, 8 dùng). `HandSample.curl` = −1 khi tracker gửi giá trị âm.

- [ ] **Step 1: Tạo nhánh trong repo Unity**

Run: `git -C D:/StageFlying_PoC_Level_1/StageFlying status --short; git -C D:/StageFlying_PoC_Level_1/StageFlying checkout -b level2/projector-tracking`
Expected: status trống; `Switched to a new branch 'level2/projector-tracking'` (tạo từ `feat/ocean-plunge-dive`).

- [ ] **Step 2: Viết test (sẽ fail biên dịch vì chưa có `CurlKnown`)**

`Assets/_StageCore/Editor/Tests/ProjectorModeTests.cs`:

```csharp
using NUnit.Framework;
using StageFlying;
using StageFlying.VFX;
using UnityEngine;

namespace StageFlying.EditorTools.Tests
{
    public sealed class ProjectorModeTests
    {
        static void SetRaisingHands(float y, float vy, bool curlKnown, float curl)
        {
            HandsState.Valid = true;
            HandsState.Left = new HandInfo
            {
                Tracked = true, CurlKnown = curlKnown, Curl = curl,
                Normalised = new Vector3(-0.2f, y, 0f), NormalisedVelocity = new Vector3(0f, vy, 0f),
            };
            HandsState.Right = new HandInfo
            {
                Tracked = true, CurlKnown = curlKnown, Curl = curl,
                Normalised = new Vector3(0.2f, y, 0f), NormalisedVelocity = new Vector3(0f, vy, 0f),
            };
        }

        static void RaiseHands(AsteroidField field, bool curlKnown, float curl)
        {
            const float dt = 1f / 60f;
            float y = -0.4f;
            for (int i = 0; i < 40; i++)
            {
                y += 0.6f * dt;
                SetRaisingHands(y, 0.6f, curlKnown, curl);
                field.UpdateLevitation(dt);
            }
        }

        [TearDown]
        public void TearDown()
        {
            GestureBus.SetPose("");
            HandsState.Valid = false;
            HandsState.Left = default;
            HandsState.Right = default;
        }

        [Test]
        public void CurlUnknown_TwoCuppedPose_StillLiftsRocks()
        {
            var go = new GameObject("PM_Test_AsteroidPose");
            try
            {
                var field = go.AddComponent<AsteroidField>();
                GestureBus.SetPose("two_cupped");
                RaiseHands(field, curlKnown: false, curl: 0f);
                Assert.IsTrue(field.GestureActive, "two_cupped pose + raised hands must lift rocks without curl");
            }
            finally { Object.DestroyImmediate(go); }
        }

        [Test]
        public void CurlUnknown_NoPose_IgnoresCurlValue()
        {
            var go = new GameObject("PM_Test_AsteroidNoPose");
            try
            {
                var field = go.AddComponent<AsteroidField>();
                // A stale "cupped-looking" curl must not count when the tracker says it cannot measure curl.
                RaiseHands(field, curlKnown: false, curl: 0.5f);
                Assert.IsFalse(field.GestureActive);
            }
            finally { Object.DestroyImmediate(go); }
        }
    }
}
```

- [ ] **Step 3: Refresh + đọc console, xác nhận lỗi biên dịch**

Run (MCP): `refresh_unity`, rồi `read_console` (types: error)
Expected: lỗi `'HandInfo' does not contain a definition for 'CurlKnown'`.

- [ ] **Step 4: Sửa `OscPerformerReceiver.cs`**

Sau dòng `public const double HandTimeout = 0.5;` thêm:

```csharp
        /// <summary>Curl value meaning "not measured" (body tracker sends -1); kept as is, not clamped.</summary>
        public const float CurlUnknown = -1f;
```

Sửa comment của trường `HandSample.curl`:

```csharp
        public float curl;           // 0 = flat open hand .. 1 = tight fist; CurlUnknown (-1) = not measured
```

Trong `OnHand`, thay `if (hasCurl) h.curl = Mathf.Clamp01(curl);` bằng:

```csharp
                if (hasCurl) h.curl = curl < 0f ? CurlUnknown : Mathf.Clamp01(curl);
```

Ở comment đầu file, ngay sau dòng mô tả `/stage/hand/left and /stage/hand/right ...` thêm dòng:

```csharp
// curl = -1 (CurlUnknown): the tracker cannot measure curl (projector body tracker); HandsMotion then reports CurlKnown = false.
```

- [ ] **Step 5: Sửa `HandsMotion.cs`**

Trong `struct HandInfo`, sau dòng `public float Curl;` thêm:

```csharp
        public bool CurlKnown;             // false: the tracker sent curl = -1 (cannot measure it); Curl is then 0
```

Trong lớp `Hand`, sau `public bool HasSample;` thêm `public bool CurlKnown;`, và trong `Reset()` thêm `CurlKnown = false;`.

Trong `Step`, thay:

```csharp
                    h.Pos.Filter(s.position, dt, positionFilter);
                    h.Curl.Filter(s.curl, dt, curlFilter);
```

bằng:

```csharp
                    h.Pos.Filter(s.position, dt, positionFilter);
                    h.CurlKnown = s.curl >= 0f;
                    if (h.CurlKnown) h.Curl.Filter(s.curl, dt, curlFilter);
                    else h.Curl.Reset(); // a later measured curl starts fresh instead of blending from -1
```

và thay `info.Curl = Mathf.Clamp01(h.Curl.Value);` bằng:

```csharp
                info.CurlKnown = h.CurlKnown;
                info.Curl = h.CurlKnown ? Mathf.Clamp01(h.Curl.Value) : 0f;
```

Cập nhật comment đầu file (dòng `(xyz world metres, w curl 0 open .. 1 fist, w = -1 while the hand is untracked).`) thành:

```csharp
// (xyz world metres, w curl 0 open .. 1 fist, w = -1 while the hand is untracked; a tracked hand
// whose curl the tracker cannot measure (curl = -1 on OSC, CurlKnown = false) gets w = 0).
```

`SetGlobal` giữ nguyên: `info.Curl` đã là 0 khi không biết, nên `w = -1` vẫn chỉ mang nghĩa không tracking.

- [ ] **Step 6: Sửa `AsteroidField.cs`**

Trong `UpdateLevitation`, thay:

```csharp
            bool handsCupped = handsTracked && IsCupped(HandsState.Left.Curl) && IsCupped(HandsState.Right.Curl);
```

bằng:

```csharp
            // Curl-based cupping only when the tracker measures curl (the projector body tracker sends -1).
            bool curlKnown = HandsState.Left.CurlKnown && HandsState.Right.CurlKnown;
            bool handsCupped = handsTracked && curlKnown && IsCupped(HandsState.Left.Curl) && IsCupped(HandsState.Right.Curl);
```

Trong `MapHand`, thay:

```csharp
            float curl = Mathf.SmoothStep(0f, 1f, Mathf.InverseLerp(0.1f, 0.55f, info.Curl));
```

bằng:

```csharp
            // Unknown curl (body tracker): treat the hands as cupped while the levitate pose is held.
            float c = info.CurlKnown ? info.Curl : (GestureBus.IsPose(levitatePose) ? 0.5f : 0f);
            float curl = Mathf.SmoothStep(0f, 1f, Mathf.InverseLerp(0.1f, 0.55f, c));
```

- [ ] **Step 7: Sửa test mức 1 bị ảnh hưởng**

`AsteroidLevitationTests.SetHands` tạo `HandInfo` không có `CurlKnown` (mặc định `false`), nên các test dựa vào curl sẽ sai. Trong `SetHands` của `Assets/_StageCore/Editor/Tests/AsteroidLevitationTests.cs`, thêm `CurlKnown = true,` vào cả hai khởi tạo `HandInfo` (sau `Tracked = leftTracked,` và `Tracked = rightTracked,`). Tìm thêm các `new HandInfo` khác trong `Assets/_StageCore/Editor/Tests/` có đặt `Curl` và thêm `CurlKnown = true` tương tự:

Run: `grep -rn "new HandInfo" D:/StageFlying_PoC_Level_1/StageFlying/Assets --include=*.cs`

- [ ] **Step 8: Refresh, console 0 lỗi, chạy test**

Run (MCP): `refresh_unity` → `read_console` (0 error) → `run_tests` mode EditMode (cả bộ).
Expected: 2 test mới pass; toàn bộ `AsteroidLevitationTests` và `OceanPlungeTests` vẫn pass.

- [ ] **Step 9: Commit**

```bash
git -C D:/StageFlying_PoC_Level_1/StageFlying add Assets/_StageCore/Network/OscPerformerReceiver.cs Assets/_StageCore/Filters/HandsMotion.cs Assets/_VFX/Scripts/AsteroidField.cs Assets/_StageCore/Editor/Tests/ProjectorModeTests.cs Assets/_StageCore/Editor/Tests/ProjectorModeTests.cs.meta Assets/_StageCore/Editor/Tests/AsteroidLevitationTests.cs
git -C D:/StageFlying_PoC_Level_1/StageFlying commit -m "feat(osc): hand curl -1 = unknown (CurlKnown); asteroids use the pose then"
```

---

### Task 6: Unity – ánh xạ màn trong `StageCoordinateMapper` + khoảng cách mặt phẳng bay

**Files:**
- Modify: `StageFlying/Assets/_StageCore/Filters/StageCoordinateMapper.cs` (trường sau dòng 20; `NormalisedToLocal`/`NormalisedToWorld` dòng 28–38)
- Modify: `StageFlying/Assets/_StageCore/Cameras/StageCameraRig.cs` (`LateUpdate` dòng ~66–73)
- Test: `StageFlying/Assets/_StageCore/Editor/Tests/ProjectorModeTests.cs`

**Interfaces:**
- Produces (Task 7, 8 dùng):
  - `StageCoordinateMapper.projectorMode: bool`, `.projectorCamera: Camera`, `.projectorDepth: float`, `const float ProjectorLimit = 1.1f`
  - `StageCameraRig.RestingFlightPlaneDistance() -> float` (m, dọc trục nhìn tới mặt phẳng bay ở `planeZ`)

- [ ] **Step 1: Thêm test (sẽ fail biên dịch)**

Thêm vào class `ProjectorModeTests`:

```csharp
        static Camera MakeCamera(out GameObject go)
        {
            go = new GameObject("PM_Test_Cam");
            go.transform.position = new Vector3(0f, 4f, -12f);
            var cam = go.AddComponent<Camera>();
            cam.fieldOfView = 40f;
            cam.aspect = 16f / 9f;
            return cam;
        }

        [Test]
        public void ProjectorMapping_EdgesLandOnViewportEdges()
        {
            var stageGo = new GameObject("PM_Test_Stage");
            var cam = MakeCamera(out var camGo);
            try
            {
                var mapper = stageGo.AddComponent<StageCoordinateMapper>();
                mapper.projectorCamera = cam;
                mapper.projectorDepth = 12.5f;
                mapper.projectorMode = true;
                foreach (var n in new[] { new Vector2(-1, 1), new Vector2(1, 1), new Vector2(1, -1), new Vector2(-1, -1), Vector2.zero })
                {
                    Vector3 v = cam.WorldToViewportPoint(mapper.NormalisedToWorld(new Vector3(n.x, n.y, 0.7f)));
                    Assert.AreEqual(n.x * 0.5f + 0.5f, v.x, 0.005f, $"x for {n}");
                    Assert.AreEqual(n.y * 0.5f + 0.5f, v.y, 0.005f, $"y for {n}");
                    Assert.AreEqual(12.5f, v.z, 0.01f, "depth ignores normalised z");
                }
                Vector3 local = mapper.NormalisedToLocal(new Vector3(1f, 1f, 0f));
                Assert.That(Vector3.Distance(stageGo.transform.TransformPoint(local),
                                             mapper.NormalisedToWorld(new Vector3(1f, 1f, 0f))), Is.LessThan(1e-3f));
            }
            finally { Object.DestroyImmediate(stageGo); Object.DestroyImmediate(camGo); }
        }

        [Test]
        public void ProjectorMapping_ClampsAtProjectorLimit()
        {
            var stageGo = new GameObject("PM_Test_Stage");
            var cam = MakeCamera(out var camGo);
            try
            {
                var mapper = stageGo.AddComponent<StageCoordinateMapper>();
                mapper.projectorCamera = cam;
                mapper.projectorDepth = 12.5f;
                mapper.projectorMode = true;
                Vector3 v = cam.WorldToViewportPoint(mapper.NormalisedToWorld(new Vector3(1.5f, -1.5f, 0f)));
                Assert.AreEqual(StageCoordinateMapper.ProjectorLimit * 0.5f + 0.5f, v.x, 0.005f);
                Assert.AreEqual(-StageCoordinateMapper.ProjectorLimit * 0.5f + 0.5f, v.y, 0.005f);
            }
            finally { Object.DestroyImmediate(stageGo); Object.DestroyImmediate(camGo); }
        }

        [Test]
        public void ProjectorModeOff_KeepsStageFormula()
        {
            var stageGo = new GameObject("PM_Test_Stage");
            try
            {
                var mapper = stageGo.AddComponent<StageCoordinateMapper>(); // 12 x 8 x 6 m, margin 0.5
                Assert.That(Vector3.Distance(mapper.NormalisedToLocal(new Vector3(1f, 1f, 1f)), new Vector3(5.5f, 7.5f, 2.5f)), Is.LessThan(1e-4f));
                Assert.That(Vector3.Distance(mapper.NormalisedToLocal(new Vector3(-1f, -1f, -1f)), new Vector3(-5.5f, 0.5f, -2.5f)), Is.LessThan(1e-4f));
                Assert.That(Vector3.Distance(mapper.NormalisedToLocal(Vector3.zero), new Vector3(0f, 4f, 0f)), Is.LessThan(1e-4f));
            }
            finally { Object.DestroyImmediate(stageGo); }
        }
```

- [ ] **Step 2: Refresh + console**

Expected: lỗi biên dịch `'StageCoordinateMapper' does not contain a definition for 'projectorCamera'`.

- [ ] **Step 3: Sửa `StageCoordinateMapper.cs`**

Sau trường `rotationOffset` thêm:

```csharp
        [Header("Projector mode (Level 2, set by ProjectorMode at runtime)")]
        [Tooltip("Map normalised x, y onto projectorCamera's view (-1 / +1 = image edges) on a plane projectorDepth ahead; z is ignored.")]
        public bool projectorMode;
        public Camera projectorCamera;
        [Tooltip("Distance (m) along projectorCamera's forward axis of the plane the points are placed on.")]
        public float projectorDepth = 10f;

        /// <summary>Normalised x, y are clamped to +-this in projector mode (slightly past the image edge).</summary>
        public const float ProjectorLimit = 1.1f;

        bool Projecting => projectorMode && projectorCamera;
```

Thay hai hàm `NormalisedToLocal` / `NormalisedToWorld` bằng:

```csharp
        public Vector3 NormalisedToLocal(Vector3 n)
        {
            if (Projecting) return transform.InverseTransformPoint(ProjectorWorld(n));
            n = Vector3.Scale(n, axisGain);
            n.x = Mathf.Clamp(n.x, -1f, 1f);
            n.y = Mathf.Clamp(n.y, -1f, 1f);
            n.z = Mathf.Clamp(n.z, -1f, 1f);
            Vector3 half = stageSize * 0.5f - Vector3.one * margin;
            return new Vector3(n.x * half.x, margin + (n.y * 0.5f + 0.5f) * (stageSize.y - 2f * margin), n.z * half.z);
        }

        public Vector3 NormalisedToWorld(Vector3 n) =>
            Projecting ? ProjectorWorld(n) : transform.TransformPoint(NormalisedToLocal(n));

        /// <summary>Projector mode: normalised (x, y) -> the world point seen at that spot of projectorCamera's image.</summary>
        Vector3 ProjectorWorld(Vector3 n)
        {
            float x = Mathf.Clamp(n.x * axisGain.x, -ProjectorLimit, ProjectorLimit);
            float y = Mathf.Clamp(n.y * axisGain.y, -ProjectorLimit, ProjectorLimit);
            return projectorCamera.ViewportToWorldPoint(new Vector3(x * 0.5f + 0.5f, y * 0.5f + 0.5f, projectorDepth));
        }
```

Thêm vào comment đầu file (hoặc tạo comment nếu chưa có) dòng: `// Projector mode (Level 2): see ProjectorMode; the same mapping feeds PerformerMotion and HandsMotion.`

- [ ] **Step 4: Sửa `StageCameraRig.cs`**

Trong `LateUpdate`, thay đoạn từ `Vector3 planePoint = ...` tới hết `FlightPlaneDistance = d;` bằng:

```csharp
            float d = DistanceToPlane(_planeDepth);
            FlightPlaneDistance = d;
```

Thêm hai hàm vào class (sau `LateUpdate`):

```csharp
        /// <summary>Distance (m) along Cam_LED's forward axis to the flight plane at its resting depth (planeZ), ignoring followPerformerDepth.</summary>
        public float RestingFlightPlaneDistance() => ledCamera ? DistanceToPlane(planeZ) : 0f;

        float DistanceToPlane(float planeDepth)
        {
            Vector3 planePoint = stage ? stage.TransformPoint(new Vector3(0f, 0f, planeDepth)) : new Vector3(0f, 0f, planeDepth);
            Vector3 planeNormal = stage ? stage.forward : Vector3.forward;
            Transform t = ledCamera.transform;
            float denom = Vector3.Dot(t.forward, planeNormal);
            return Mathf.Abs(denom) > 1e-3f
                ? Vector3.Dot(planePoint - t.position, planeNormal) / denom
                : Vector3.Dot(planePoint - t.position, t.forward);
        }
```

- [ ] **Step 5: Refresh, console 0 lỗi, chạy test**

Run (MCP): `refresh_unity` → `read_console` → `run_tests` EditMode.
Expected: 3 test mới pass, mọi test cũ pass.

- [ ] **Step 6: Commit**

```bash
git -C D:/StageFlying_PoC_Level_1/StageFlying add Assets/_StageCore/Filters/StageCoordinateMapper.cs Assets/_StageCore/Cameras/StageCameraRig.cs Assets/_StageCore/Editor/Tests/ProjectorModeTests.cs
git -C D:/StageFlying_PoC_Level_1/StageFlying commit -m "feat(projector): screen mapping in StageCoordinateMapper; rig resting plane distance"
```

---

### Task 7: Unity – component `ProjectorMode`, tay thiên thạch theo đường nhìn, gắn vào scene

**Files:**
- Create: `StageFlying/Assets/_StageCore/Cameras/ProjectorMode.cs`
- Modify: `StageFlying/Assets/_VFX/Scripts/AsteroidField.cs` (trường mục `[Header("Hands")]` dòng ~112; `MapHand`)
- Modify: `StageFlying/Assets/_StageCore/Editor/StageFlyingSetup.cs` (trước `EditorSceneManager.SaveScene(scene, ScenePath);` dòng ~942; menu mới cuối class)
- Test: `StageFlying/Assets/_StageCore/Editor/Tests/ProjectorModeTests.cs`

**Interfaces:**
- Consumes: Task 6 `projectorMode/projectorCamera/projectorDepth`, `RestingFlightPlaneDistance()`; `StageCameraRig.LedCamera`, `.BackGap`, `.FollowPerformerDepth`; `PerformerMotion.Source` (`FlightSource.TrackerOnly`), `.AttitudeMode` (`Attitude.Upright`).
- Produces:
  - `ProjectorMode.Flag = "-sfProjector"`, `static bool ProjectorMode.Active`, `void Configure(StageCoordinateMapper, StageCameraRig, PerformerMotion, Renderer[], GameObject[], AsteroidField)`, `void Apply()`, `void Revert()`
  - `AsteroidField.UseViewRayHands: bool`, `static Vector3 AsteroidField.ProjectAlongView(Vector3 eye, Vector3 forward, Vector3 point, float depth)`

- [ ] **Step 1: Thêm test (sẽ fail biên dịch)**

Thêm `using StageFlying.Cameras;` và `using UnityEditor;` vào đầu `ProjectorModeTests.cs`, rồi thêm vào class:

```csharp
        [Test]
        public void ProjectAlongView_ScalesPointOntoDepth()
        {
            Vector3 p = AsteroidField.ProjectAlongView(Vector3.zero, Vector3.forward, new Vector3(1f, 2f, 10f), 20f);
            Assert.That(Vector3.Distance(p, new Vector3(2f, 4f, 20f)), Is.LessThan(1e-4f));
        }

        [Test]
        public void Apply_SwitchesMapperRigPerformerAndHidesProxy()
        {
            var root = new GameObject("PM_Test_Root");
            var cam = MakeCamera(out var camGo);
            camGo.transform.SetParent(root.transform, true);
            camGo.transform.position = new Vector3(0f, 0f, -12f); // looks +Z at the stage plane z = 0
            try
            {
                var stage = new GameObject("Stage");
                stage.transform.SetParent(root.transform, false);
                var mapper = stage.AddComponent<StageCoordinateMapper>();

                var rig = new GameObject("Rig").AddComponent<StageCameraRig>();
                rig.transform.SetParent(root.transform, false);
                var rso = new SerializedObject(rig);
                rso.FindProperty("ledCamera").objectReferenceValue = cam;
                rso.FindProperty("stage").objectReferenceValue = stage.transform;
                rso.ApplyModifiedPropertiesWithoutUndo();
                rig.FollowPerformerDepth = true;

                var performer = new GameObject("Performer").AddComponent<PerformerMotion>();
                performer.transform.SetParent(root.transform, false);
                var proxy = GameObject.CreatePrimitive(PrimitiveType.Capsule);
                proxy.transform.SetParent(root.transform, false);
                var cable = new GameObject("CableRig");
                cable.transform.SetParent(root.transform, false);
                var asteroids = new GameObject("Asteroids").AddComponent<AsteroidField>();
                asteroids.transform.SetParent(root.transform, false);

                var pm = root.AddComponent<ProjectorMode>();
                pm.Configure(mapper, rig, performer, new[] { proxy.GetComponent<Renderer>() }, new[] { cable }, asteroids);
                pm.Apply();
                try
                {
                    Assert.IsTrue(ProjectorMode.Active);
                    Assert.IsTrue(mapper.projectorMode);
                    Assert.AreSame(cam, mapper.projectorCamera);
                    Assert.AreEqual(12.5f, mapper.projectorDepth, 0.01f, "flight plane (12 m) + 0.5 m");
                    Assert.IsFalse(rig.FollowPerformerDepth);
                    Assert.AreEqual(PerformerMotion.FlightSource.TrackerOnly, performer.Source);
                    Assert.IsFalse(proxy.GetComponent<Renderer>().enabled);
                    Assert.IsFalse(cable.activeSelf);
                    Assert.IsTrue(asteroids.UseViewRayHands);
                }
                finally { pm.Revert(); }
                Assert.IsFalse(ProjectorMode.Active);
                Assert.IsFalse(mapper.projectorMode);
                Assert.IsTrue(proxy.GetComponent<Renderer>().enabled);
                Assert.IsTrue(cable.activeSelf);
            }
            finally { Object.DestroyImmediate(root); }
        }
```

- [ ] **Step 2: Refresh + console**

Expected: lỗi biên dịch: thiếu `ProjectorMode`, `AsteroidField.ProjectAlongView`, `UseViewRayHands`.

- [ ] **Step 3: Sửa `AsteroidField.cs`**

Trong mục `[Header("Hands")]`, sau trường `handBoxExtents` thêm:

```csharp
        [SerializeField, Tooltip("Projector mode: hand force fields sit where Cam_LED (viewer) sees the hands, at the hand box depth, instead of the hand box mapping.")]
        bool useViewRayHands;
        public bool UseViewRayHands { get => useViewRayHands; set => useViewRayHands = value; }
```

Thêm hàm tĩnh vào class (gần `IsCupped`):

```csharp
        /// <summary>The point on the ray eye -> point whose distance along forward is depth (point itself if behind the eye).</summary>
        public static Vector3 ProjectAlongView(Vector3 eye, Vector3 forward, Vector3 point, float depth)
        {
            Vector3 dir = point - eye;
            float along = Vector3.Dot(dir, forward);
            return along > 1e-3f ? eye + dir * (depth / along) : point;
        }
```

Trong `MapHand`, thay hai dòng:

```csharp
            f.Pos = transform.position + handBoxCenter + Vector3.Scale(info.Normalised, handBoxExtents);
            f.Vel = Vector3.Scale(info.NormalisedVelocity, handBoxExtents);
```

bằng:

```csharp
            if (useViewRayHands && viewer)
            {
                // Projector mode: the rocks must react where the audience sees the hand on the wall,
                // i.e. along Cam_LED's line of sight, at the depth the rocks live at (the hand box).
                Vector3 eye = viewer.position, fwd = viewer.forward;
                float depth = Vector3.Dot(transform.position + handBoxCenter - eye, fwd);
                f.Pos = ProjectAlongView(eye, fwd, info.Position, depth);
                f.Vel = info.Velocity * (depth / Mathf.Max(1e-3f, Vector3.Dot(info.Position - eye, fwd)));
            }
            else
            {
                f.Pos = transform.position + handBoxCenter + Vector3.Scale(info.Normalised, handBoxExtents);
                f.Vel = Vector3.Scale(info.NormalisedVelocity, handBoxExtents);
            }
```

- [ ] **Step 4: Tạo `ProjectorMode.cs`**

```csharp
// Projector demo mode (Level 2):  StageFlying.exe -sfProjector
// The real performer stands in front of the projection wall, tracked by
// PythonTracker_CPU/tracker_stage_projector.py, whose normalised [-1, 1] coordinates are the
// edges of the projected image. When the flag is set this component, once at start:
//   - switches StageCoordinateMapper to the screen mapping (x, y -> Cam_LED viewport, on a plane
//     just behind the flight plane / near clip), so PerformerMotion and HandsMotion line up 1:1
//   - keeps Cam_LED's clip plane fixed (followPerformerDepth off: the mapping depends on it)
//   - hides the virtual flyer (proxy renderers) and the cable rig; the invisible performer
//     position still drives the VFX
//   - makes PerformerMotion follow the tracker only (no MathFlightPilot), upright
//   - makes the asteroid hand fields follow Cam_LED's line of sight
// Without the flag nothing changes (Level 1 behaviour). Editor: tick forceInEditor or put the
// flag in StageArgs.EditorOverride.
using StageFlying.VFX;
using UnityEngine;

namespace StageFlying.Cameras
{
    [DefaultExecutionOrder(-120)] // before OscPerformerReceiver (-100), HandsMotion (-45), PerformerMotion
    public sealed class ProjectorMode : MonoBehaviour
    {
        public const string Flag = "-sfProjector";

        [SerializeField] bool forceInEditor;
        [SerializeField] StageCoordinateMapper mapper;
        [SerializeField] StageCameraRig rig;
        [SerializeField] PerformerMotion performer;
        [SerializeField, Tooltip("Renderers of the virtual flyer, hidden in projector mode.")]
        Renderer[] hideRenderers = new Renderer[0];
        [SerializeField, Tooltip("Objects deactivated in projector mode (CableRig).")]
        GameObject[] hideObjects = new GameObject[0];
        [SerializeField] AsteroidField asteroids;
        [SerializeField, Tooltip("Mapping plane distance behind the flight plane (m). Must exceed the rig's back gap (near plane).")]
        float depthBehindFlightPlane = 0.5f;

        /// <summary>True while projector mode is applied.</summary>
        public static bool Active { get; private set; }

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)]
        static void ResetStatics() => Active = false;

        public void Configure(StageCoordinateMapper mapper, StageCameraRig rig, PerformerMotion performer,
                              Renderer[] hideRenderers, GameObject[] hideObjects, AsteroidField asteroids)
        {
            this.mapper = mapper;
            this.rig = rig;
            this.performer = performer;
            this.hideRenderers = hideRenderers ?? new Renderer[0];
            this.hideObjects = hideObjects ?? new GameObject[0];
            this.asteroids = asteroids;
        }

        void Awake()
        {
            if (StageArgs.Has(Flag) || (Application.isEditor && forceInEditor)) Apply();
        }

        void OnDestroy()
        {
            if (Active) Revert();
        }

        public void Apply()
        {
            if (!mapper || !rig || !rig.LedCamera)
            {
                Debug.LogError("[StageFlying] ProjectorMode: mapper / camera rig / Cam_LED missing, projector mode NOT applied");
                return;
            }
            rig.FollowPerformerDepth = false;
            mapper.projectorCamera = rig.LedCamera;
            mapper.projectorDepth = rig.RestingFlightPlaneDistance() + Mathf.Max(depthBehindFlightPlane, rig.BackGap + 0.05f);
            mapper.projectorMode = true;
            if (performer)
            {
                performer.Source = PerformerMotion.FlightSource.TrackerOnly;
                performer.AttitudeMode = PerformerMotion.Attitude.Upright;
            }
            foreach (var r in hideRenderers) if (r) r.enabled = false;
            foreach (var go in hideObjects) if (go) go.SetActive(false);
            if (asteroids) asteroids.UseViewRayHands = true;
            Active = true;
            Debug.Log($"[StageFlying] Projector mode on: mapping plane {mapper.projectorDepth:F2} m from Cam_LED");
        }

        /// <summary>Undo Apply (tests, or the component being destroyed).</summary>
        public void Revert()
        {
            if (mapper) mapper.projectorMode = false;
            foreach (var r in hideRenderers) if (r) r.enabled = true;
            foreach (var go in hideObjects) if (go) go.SetActive(true);
            if (asteroids) asteroids.UseViewRayHands = false;
            Active = false;
        }
    }
}
```

Lưu ý: `Revert()` không trả `FollowPerformerDepth` và `PerformerMotion.Source` về giá trị cũ. Trong Play Mode, giá trị serialized tự khôi phục khi thoát Play. Trong test, các object bị hủy ngay sau đó.

- [ ] **Step 5: Gắn vào scene trong `StageFlyingSetup.cs`**

Ngay trước dòng `EditorSceneManager.SaveScene(scene, ScenePath);` trong `BuildScene()` thêm:

```csharp
            AddProjectorMode(systems, mapper, rig, motion, new[] { body.GetComponent<Renderer>(), head.GetComponent<Renderer>() }, cableGo, asteroids);
```

Thêm vào class (trước menu 6 hoặc cuối class):

```csharp
        /// <summary>Level 2 projector mode: inactive unless StageFlying.exe -sfProjector (see ProjectorMode).</summary>
        static void AddProjectorMode(GameObject systems, StageCoordinateMapper mapper, StageCameraRig rig, PerformerMotion motion,
                                     Renderer[] proxy, GameObject cable, AsteroidField asteroids)
        {
            var pm = GetOrAddComponent<ProjectorMode>(systems);
            pm.Configure(mapper, rig, motion, proxy, cable ? new[] { cable } : new GameObject[0], asteroids);
            EditorUtility.SetDirty(pm);
        }

        [MenuItem("StageFlying/Setup/7. Add Projector Mode to open scene", priority = 17)]
        public static void AddProjectorModeToOpenScene()
        {
            const FindObjectsInactive inc = FindObjectsInactive.Include;
            var receiver = Object.FindFirstObjectByType<OscPerformerReceiver>(inc);
            var mapper = Object.FindFirstObjectByType<StageCoordinateMapper>(inc);
            var rig = Object.FindFirstObjectByType<StageCameraRig>(inc);
            var motion = Object.FindFirstObjectByType<PerformerMotion>(inc);
            var asteroids = Object.FindFirstObjectByType<AsteroidField>(inc);
            if (!receiver || !mapper || !rig || !motion)
            {
                Debug.LogError("[StageFlying] Open scene is missing OscPerformerReceiver, StageCoordinateMapper, StageCameraRig or PerformerMotion.");
                return;
            }
            var proxy = new System.Collections.Generic.List<Renderer>();
            foreach (var n in new[] { "ProxyBody", "ProxyHead" })
            {
                var t = motion.transform.Find(n);
                if (t && t.TryGetComponent(out Renderer r)) proxy.Add(r);
            }
            var cable = Object.FindFirstObjectByType<CableRig>(inc);
            AddProjectorMode(receiver.gameObject, mapper, rig, motion, proxy.ToArray(), cable ? cable.gameObject : null, asteroids);
            var scene = mapper.gameObject.scene;
            EditorSceneManager.MarkSceneDirty(scene);
            if (!string.IsNullOrEmpty(scene.path)) EditorSceneManager.SaveScene(scene);
            Debug.Log($"[StageFlying] ProjectorMode wired ({proxy.Count} proxy renderers, cable={(cable ? "yes" : "no")}) and saved in {scene.name}");
        }
```

Thêm `using StageFlying.Cameras;` vào đầu `StageFlyingSetup.cs` nếu chưa có (đã dùng `StageCameraRig` nên có thể đã có; kiểm bằng grep). `CableRig` nằm trong namespace `StageFlying.VFX` (kiểm `using StageFlying.VFX;` đã có).

- [ ] **Step 6: Refresh, console 0 lỗi, chạy test**

Run (MCP): `refresh_unity` → `read_console` → `run_tests` EditMode.
Expected: 2 test mới pass, mọi test cũ pass.

- [ ] **Step 7: Gắn vào scene hiện tại (không chạy Run all)**

Run all ghi đè scene và mất chỉnh tay, nên dùng menu 7. Kiểm scene không dirty (`mcpforunity://editor/state`), rồi gọi menu **StageFlying → Setup → 7. Add Projector Mode to open scene** (MCP `execute_menu_item` hoặc `execute_code` gọi `StageFlyingSetup.AddProjectorModeToOpenScene()`).
Expected (console): `ProjectorMode wired (2 proxy renderers, cable=yes) and saved in Main_StageFlying_PoC_HDRP`.

- [ ] **Step 8: Commit**

```bash
git -C D:/StageFlying_PoC_Level_1/StageFlying add Assets/_StageCore/Cameras/ProjectorMode.cs Assets/_StageCore/Cameras/ProjectorMode.cs.meta Assets/_VFX/Scripts/AsteroidField.cs Assets/_StageCore/Editor/StageFlyingSetup.cs Assets/_StageCore/Editor/Tests/ProjectorModeTests.cs Assets/_Scenes/Main_StageFlying_PoC_HDRP.unity
git -C D:/StageFlying_PoC_Level_1/StageFlying commit -m "feat(projector): ProjectorMode (-sfProjector), view-ray asteroid hands, scene wiring"
```

---

### Task 8: Unity – lưới căn `-sfProjectorGrid` + nghiệm thu #1 (chạy khô)

**Files:**
- Create: `StageFlying/Assets/_StageCore/Diagnostics/ProjectorGrid.cs`

**Interfaces:**
- Consumes: `ProjectorMode.Active`; `HandsState.Left/Right` (`Tracked`, `Position`), `HandsState.Valid`; `StageArgs.Has`.
- Produces: cờ `-sfProjectorGrid` (Task 9, 10, người dùng).

- [ ] **Step 1: Tạo `ProjectorGrid.cs`**

```csharp
// Opt-in projector alignment grid (Level 2):  StageFlying.exe -sfProjector -sfProjectorGrid
// After Cam_LED has rendered, marks are copied into RT_LED so they travel the real output path
// (RT_LED -> Spout -> OBS -> projector):
//   white L-shaped marks in the four image corners (normalised (+-1, +-1)), a white cross at (0, 0)
//   a cyan square at the left hand, a magenta square at the right hand (through the same
//   StageCoordinateMapper projector mapping the VFX use)
// Use: 5-point touch test (hands on the tape corners -> squares inside the marks) and aiming the
// projector at the tape frame. Never enable for a show: the marks are on the wall.
// Same drawing technique as LatencyProbe (CopyTexture after the frame, no OnGUI, no per-frame allocation).
using System.Collections.Generic;
using StageFlying.Cameras;
using UnityEngine;
using UnityEngine.Rendering;

namespace StageFlying.Diagnostics
{
    public sealed class ProjectorGrid : MonoBehaviour
    {
        public const string Flag = "-sfProjectorGrid";
        const int Len = 48, Thick = 4, Dot = 20;

        Camera _led;
        Texture2D _white, _cyan, _magenta;
        Vector2Int _left, _right;
        bool _hasLeft, _hasRight;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Bootstrap()
        {
            if (!StageArgs.Has(Flag)) return;
            if (!ProjectorMode.Active)
            {
                Debug.LogWarning("[StageFlying] -sfProjectorGrid needs -sfProjector: grid off");
                return;
            }
            var go = new GameObject("_ProjectorGrid");
            DontDestroyOnLoad(go);
            go.AddComponent<ProjectorGrid>();
        }

        void Start()
        {
            foreach (var c in FindObjectsByType<Camera>(FindObjectsSortMode.None))
                if (c.name == "Cam_LED") _led = c;
            _white = MakeTexture(Color.white, Len);
            _cyan = MakeTexture(Color.cyan, Dot);
            _magenta = MakeTexture(Color.magenta, Dot);
            RenderPipelineManager.endContextRendering += OnEndContext;
            Debug.Log($"[StageFlying] ProjectorGrid on (Cam_LED={(_led && _led.targetTexture ? _led.targetTexture.name : "missing")})");
        }

        void OnDestroy()
        {
            RenderPipelineManager.endContextRendering -= OnEndContext;
            Destroy(_white);
            Destroy(_cyan);
            Destroy(_magenta);
        }

        static Texture2D MakeTexture(Color c, int size)
        {
            // Linear RGBA32 = R8G8B8A8_UNorm, the same format as RT_LED (CopyTexture needs a match).
            var t = new Texture2D(size, size, TextureFormat.RGBA32, false, true);
            var px = new Color32[size * size];
            Color32 c32 = c;
            for (int i = 0; i < px.Length; i++) px[i] = c32;
            t.SetPixels32(px);
            t.Apply(false, true);
            return t;
        }

        void LateUpdate()
        {
            var rt = _led ? _led.targetTexture : null;
            if (!rt) return;
            _hasLeft = HandPixel(HandsState.Left, rt, out _left);
            _hasRight = HandPixel(HandsState.Right, rt, out _right);
        }

        bool HandPixel(in HandInfo h, RenderTexture rt, out Vector2Int px)
        {
            px = default;
            if (!HandsState.Valid || !h.Tracked) return false;
            Vector3 v = _led.WorldToViewportPoint(h.Position);
            if (v.z <= 0f) return false;
            px = new Vector2Int(Mathf.RoundToInt(v.x * rt.width) - Dot / 2, Mathf.RoundToInt(v.y * rt.height) - Dot / 2);
            return true;
        }

        void OnEndContext(ScriptableRenderContext ctx, List<Camera> cams)
        {
            if (!_led || !cams.Contains(_led)) return;
            var rt = _led.targetTexture;
            if (!rt) return;
            int w = rt.width, h = rt.height;
            var cmd = CommandBufferPool.Get("ProjectorGrid");
            // Corners: one horizontal and one vertical bar each, pointing inwards (y = 0 is the bottom row, as in LatencyProbe).
            Bar(cmd, rt, 0, 0, Len, Thick);              Bar(cmd, rt, 0, 0, Thick, Len);
            Bar(cmd, rt, w - Len, 0, Len, Thick);        Bar(cmd, rt, w - Thick, 0, Thick, Len);
            Bar(cmd, rt, 0, h - Thick, Len, Thick);      Bar(cmd, rt, 0, h - Len, Thick, Len);
            Bar(cmd, rt, w - Len, h - Thick, Len, Thick); Bar(cmd, rt, w - Thick, h - Len, Thick, Len);
            // Centre cross.
            Bar(cmd, rt, w / 2 - Len / 2, h / 2 - Thick / 2, Len, Thick);
            Bar(cmd, rt, w / 2 - Thick / 2, h / 2 - Len / 2, Thick, Len);
            if (_hasLeft) Square(cmd, rt, _cyan, _left);
            if (_hasRight) Square(cmd, rt, _magenta, _right);
            ctx.ExecuteCommandBuffer(cmd);
            CommandBufferPool.Release(cmd);
            ctx.Submit();
        }

        void Bar(CommandBuffer cmd, RenderTexture rt, int x, int y, int bw, int bh) =>
            cmd.CopyTexture(_white, 0, 0, 0, 0, bw, bh, rt, 0, 0, x, y);

        static void Square(CommandBuffer cmd, RenderTexture rt, Texture2D tex, Vector2Int p)
        {
            int x = Mathf.Clamp(p.x, 0, rt.width - Dot), y = Mathf.Clamp(p.y, 0, rt.height - Dot);
            cmd.CopyTexture(tex, 0, 0, 0, 0, Dot, Dot, rt, 0, 0, x, y);
        }
    }
}
```

- [ ] **Step 2: Refresh, console 0 lỗi**

Run (MCP): `refresh_unity` → `read_console`.

- [ ] **Step 3: Nghiệm thu #1, chạy khô trong Editor**

1. MCP `execute_code`: `StageFlying.StageArgs.EditorOverride = new[] { "-sfProjector", "-sfProjectorGrid" };`
2. Vào Play Mode (mất kết nối vài giây: thử lại).
3. Terminal: `cd D:\StageFlying_PoC_Level_1\PythonTracker_CPU; python mock_performer_sender.py --hands --curl-unknown --hands-period 8`
4. Console Unity phải có `Projector mode on: mapping plane ... m from Cam_LED` và `ProjectorGrid on (Cam_LED=RT_LED)`.
5. Chụp RT_LED (đọc ngược RT, ảnh lưu `Temp/Screenshots`, xem AGENTS.md mục MCP). Kiểm: 4 dấu góc + dấu tâm hiện; **không thấy avatar/dây cáp**; hai ô cyan/magenta nằm hai bên vị trí người bay.

Expected: đạt cả 5 điểm.

- [ ] **Step 4: Kiểm chiều trục y của ô tay**

Dừng mock. Gửi một tay đứng yên ở góc trên-trái bằng Python một dòng:

```powershell
python -c "import time; from stage_osc import StageOscSender; o=StageOscSender(); [ (o.hand('left', True, -0.95, 0.95, 0.0, -1.0), time.sleep(1/30)) for _ in range(90) ]"
```

Chụp RT_LED trong lúc gửi. Expected: ô **cyan nằm ở góc trên-trái**, ngay trong dấu góc.
Nếu ô nằm ở góc **dưới**-trái (trục y của CopyTexture bị ngược trên D3D), sửa `HandPixel`: thay `Mathf.RoundToInt(v.y * rt.height)` bằng `Mathf.RoundToInt((1f - v.y) * rt.height)`, rồi refresh và kiểm lại (ô góc đối xứng nên không cần sửa).

- [ ] **Step 5: Thoát Play, xóa override**

MCP `execute_code`: `StageFlying.StageArgs.EditorOverride = new string[0];` rồi thoát Play.

- [ ] **Step 6: Commit**

```bash
git -C D:/StageFlying_PoC_Level_1/StageFlying add Assets/_StageCore/Diagnostics/ProjectorGrid.cs Assets/_StageCore/Diagnostics/ProjectorGrid.cs.meta
git -C D:/StageFlying_PoC_Level_1/StageFlying commit -m "feat(projector): -sfProjectorGrid alignment marks on the LED stream"
```

---

### Task 9: Bản Build + nghiệm thu #6 (GPU, VRAM, độ trễ)

**Files:** không sửa code. Sinh ra `D:\StageFlying_PoC_Level_1\Build\StageFlying.exe` và CSV số đo trong `D:\StageFlying_PoC_Level_1\report\data\`.

- [ ] **Step 1: Kiểm GPU rảnh**

Run: `nvidia-smi`
Expected: không có game/ứng dụng nặng chiếm GPU. Nếu có, dừng và nhờ người dùng đóng (AGENTS.md).

- [ ] **Step 2: Build**

MCP `execute_code` (Editor không ở Play, scene đã lưu):

```csharp
var report = UnityEditor.BuildPipeline.BuildPlayer(
    new[] { "Assets/_Scenes/Main_StageFlying_PoC_HDRP.unity" },
    "D:/StageFlying_PoC_Level_1/Build/StageFlying.exe",
    UnityEditor.BuildTarget.StandaloneWindows64, UnityEditor.BuildOptions.None);
return report.summary.result.ToString() + " " + report.summary.totalErrors;
```

Expected: `Succeeded 0`.

- [ ] **Step 3: Đo GPU ở chế độ máy chiếu**

Tắt `StageCameraRig/Spout_LED` trong Editor (tránh trùng tên Spout). Rồi chạy:

```powershell
cd D:\StageFlying_PoC_Level_1\PythonTracker_CPU
Start-Process python -ArgumentList "mock_performer_sender.py --hands --curl-unknown"
cd ..\Build
.\StageFlying.exe -screen-fullscreen 0 -screen-width 1280 -screen-height 720 -sfProjector -sfPerfLog -sfPerfSeconds 60 -sfPerfQuit
```

Chép `%USERPROFILE%\AppData\LocalLow\DefaultCompany\StageFlying\frame_timing.csv` thành `D:\StageFlying_PoC_Level_1\report\data\l2_projector_frame_timing.csv`. Dừng tiến trình mock (theo PID đã khởi động).
Expected: GPU median ≤ 14 ms. Ghi median / p90 / max vào log Task 10. Nếu Editor đang mở thì VRAM đo không đại diện cho bản Build: ghi rõ điều đó.

- [ ] **Step 4: Đo độ trễ OSC → Spout** (theo USER_GUIDE)

```powershell
cd D:\StageFlying_PoC_Level_1\Build
.\StageFlying.exe -force-d3d11 -screen-fullscreen 0 -screen-width 1280 -screen-height 720 -sfProjector -sfLatencyProbe
cd ..\PythonTracker_CPU
$env:PYTHONHOME = "B:\Python\Python313"
..\tools\gpu_python\python_nv.exe latency_probe.py --steps 60
```

Expected: trễ đường ống (patch 0) ~17 ms như mức 1 (Phase 5). Patch 1 phụ thuộc bộ lọc: ghi lại, không so ngưỡng. Đóng exe sau khi đo.

- [ ] **Step 5: Bật lại `Spout_LED` trong Editor.** Không có gì để commit (Build/ và report/ không thuộc repo).

---

### Task 10: Tài liệu, báo cáo, bàn giao nghiệm thu cho người

**Files:**
- Modify: `D:\StageFlying_PoC_Level_1\docs\SPEC.md` (§5 OSC + bảng cờ dòng lệnh), `docs\ARCHITECTURE.md`, `docs\USER_GUIDE.md`
- Modify: `D:\StageFlying_PoC_Level_1\report\REPORT.md`; Create: `report\L2_PHASE_1_LOG.md`
- Modify: `PythonTracker_CPU/docs/superpowers/specs/2026-12-11-level2-projector-tracking-design.md` (ghi 4 điểm lệch ở đầu kế hoạch)
- Modify: `D:\StageFlying_PoC_Level_1\AGENTS.md` (trạng thái + cấu trúc file mới)

- [ ] **Step 1: `docs/SPEC.md` §5**

Trong bảng `/stage/hand/left|right`, mô tả `curl` thành: `0 = duỗi .. 1 = nắm; -1 = không đo được (tracker thân người mức 2); Unity khi đó bỏ qua curl, dùng tư thế`. Thêm vào bảng cờ dòng lệnh: `-sfProjector` (chế độ máy chiếu: `[-1, 1]` = mép hình `Cam_LED`, ẩn avatar + dây cáp, chỉ theo tracker) và `-sfProjectorGrid` (dấu góc/tâm + ô tay lên luồng LED; **không dùng khi diễn**).

- [ ] **Step 2: `docs/ARCHITECTURE.md`**

Thêm mục "Mức 2: chế độ máy chiếu":
- sơ đồ luồng dữ liệu (chép từ spec §2)
- `ProjectorMode` (bật gì, thứ tự thực thi −120)
- ánh xạ màn trong `StageCoordinateMapper` (`ViewportToWorldPoint`, độ sâu = mặt phẳng bay + 0,5 m)
- `AsteroidField.useViewRayHands` (lực tay theo đường nhìn)
- `HandInfo.CurlKnown`
- `ProjectorGrid`
- module Python `projector_calib` / `body_engine` / `tracker_stage_projector`

- [ ] **Step 3: `docs/USER_GUIDE.md`**

Thêm mục "Mức 2: đứng trước màn chiếu (chưa có máy chiếu)":
- dán khung **16:9** (ví dụ 3,0 × 1,69 m)
- đặt webcam ở chỗ sẽ treo máy chiếu, cách tường 3,5–4 m
- hiệu chỉnh (`--calibrate`, thứ tự click, Enter)
- chạy tracker (`--exposure`, `--model 0`)
- chạy Unity `-sfProjector -sfProjectorGrid`
- chỉnh `body_gestures.yaml` theo số trên preview
- xử lý sự cố: lệch tay → hiệu chỉnh lại hoặc camera không đặt ở chỗ máy chiếu; FPS thấp → khóa phơi sáng / `--model 0`; báo lỗi độ phân giải → hiệu chỉnh lại

- [ ] **Step 4: `report/L2_PHASE_1_LOG.md`**

Theo mẫu AGENTS.md, gồm:
- việc đã làm (Task 1–9)
- kiểm thử + số đo: số test Python/Unity pass, FPS tracker model 1/0, GPU median/p90, trễ OSC → Spout
- lỗi + cách sửa phát sinh khi làm
- nghiệm thu so với spec §5.2: #1 và #6 do agent làm, có kết quả; #2–#5 ghi **chưa test, cần người**
- **[Lệch KH]**: khung 16:9 thay 3 × 1,8 m; bỏ IMU; `orbit` gửi tên `v`; 4 điểm lệch ở đầu kế hoạch này
- tồn đọng: phần B CueDirector; mặt nạ tối quanh người; Bước 4 nhiễu ánh sáng máy chiếu

- [ ] **Step 5: `report/REPORT.md` và `AGENTS.md`**

`REPORT.md`: thêm mục "Mức 2" (bảng tiến độ A+D, số liệu, rủi ro theo spec §7, bước tiếp: nghiệm thu người #2–#5, rồi spec phần B).
`AGENTS.md`:
- dòng trạng thái: thêm "11/12/2026: Mức 2 phần A+D (tracker đứng trước màn chiếu + `-sfProjector`), xem `report/L2_PHASE_1_LOG.md`"
- cây cấu trúc: thêm `tracker_stage_projector.py`, `projector_calib.py`, `body_engine.py`, `body_gestures.yaml`, `Cameras/ProjectorMode`, `Diagnostics/ProjectorGrid`
- bảng cờ Build: thêm `-sfProjector`, `-sfProjectorGrid`

- [ ] **Step 6: Cập nhật spec**

Trong spec, thêm mục "8. Điều chỉnh khi lập kế hoạch" liệt kê 4 điểm lệch ở đầu kế hoạch này (clamp curl ở receiver, lực tay `AsteroidField` theo đường nhìn, chữ ASCII trên preview, `--max-seconds`).

- [ ] **Step 7: Commit phần thuộc repo Python**

```bash
git add docs/superpowers/specs/2026-12-11-level2-projector-tracking-design.md
git commit -m "docs(level2): record plan-time adjustments in the spec"
```

(Các file ở `D:\StageFlying_PoC_Level_1\docs`, `report`, `AGENTS.md` không thuộc repo git nào: không commit.)

- [ ] **Step 8: Bàn giao cho người** (báo trong tin nhắn cuối, không tự làm được)

Danh sách nghiệm thu cần người (spec §5.2):
- **#2** dán khung 16:9, hiệu chỉnh, chạm 4 góc + tâm: preview trong ±0,1, ô tay nằm trong dấu
- **#3** phòng tối ≥ 25 FPS
- **#4** mỗi động tác 10 lần ở 4 m, đạt ≥ 9/10
- **#5** đi lại / vẫy chào 60 s, đếm số lần bắn nhầm

Kèm lệnh chạy từ README mục "Mức 2".
