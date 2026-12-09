# Spec Thiết kế & Kiểm thử Bước 2: Khung Băng Dính 5 Điểm, Căn Góc Homography & Phòng Tối (Camera-Only)

- **Ngày:** 2026-12-09
- **Phạm vi:** Bước 2 trong lộ trình nâng cấp Demo Level 2 (`Có Camera, Chưa cần Máy chiếu, Chưa cần ESP32 IMU`) — xây dựng bộ tracker sân khấu cự ly 3.5–4m (`tracker_stage_projector.py`), hiệu chuẩn 4 góc Homography (`projector_calib.py`), động cơ cử chỉ toàn thân (`body_gesture_engine.py` + `body_gestures.yaml`), và bộ kiểm thử 2 cấp (tự động + thực địa) để nghiệm thu trước khi bước sang Bước 3 (Đo độ trễ) và Bước 4 (Bật máy chiếu thật).

---

## 1. Mục đích & Lý do (Intent & Why)

Ở Bước 1 ([`2026-12-09-step1-dry-run-spec.md`](./2026-12-09-step1-dry-run-spec.md)), hệ thống đã chứng minh kịch bản 60 giây trên `CueDirector` (`:9001 → :9000`) chạy chuẩn khi nguồn phát là dữ liệu giả lập. Tuy nhiên, khi chuyển sang **người diễn đứng thật trước tường ở cự ly `3.5m – 4m` trong phòng tối**, camera gặp 3 thách thức vật lý mà tracker bàn tay cận cảnh Level 1 ([`tracker_mediapipe_hand.py`](../../../tracker_mediapipe_hand.py)) không thể giải quyết:

1. **Lệch không gian & ngược chiều Trái–Phải:** Camera đặt phía khán giả (thường lệch góc hoặc nghiêng lên/xuống so với tường chiếu) tạo ra méo phối cảnh hình thang; đồng thời nếu lật gương kiểu selfie thì người bước sang phải lại kéo hiệu ứng sang trái. Cần chứng minh ánh xạ 1:1 khớp cả 5 điểm (4 góc + tâm) trước khi chiếu thật.
2. **Sụt FPS & nhòe chuyển động trong phòng tối:** Khi tắt đèn giống lúc chiếu máy chiếu, cơ chế Auto-Exposure của webcam tự kéo dài thời gian phơi sáng khiến FPS tụt từ `30 fps` xuống `10–15 fps` và cánh tay vung nhanh bị nhòe mất dấu. Cần khóa Manual Exposure và đo định lượng FPS thực tế.
3. **Bàn tay quá nhỏ để đo đốt ngón tay:** Ở cự ly 4m, cần chuyển sang nhận diện **khung người + 2 cánh tay** (MediaPipe Pose Lite) nhưng vẫn giữ nguyên hợp đồng tên cử chỉ đã chốt trong [`show_cues.yaml`](../../../show_cues.yaml), đảm bảo vung tay nhạy (`>= 9/10`) mà đi lại bình thường không nổ nhầm (`0` false positive).

Bước 2 cũng đóng vai trò **cổng quyết định phần cứng (Hardware Decision Gate)**: chỉ dùng Camera trước (Phương án A); nếu các chỉ số thực địa trong phòng tối đạt chuẩn thì đi thẳng sang Bước 3, còn nếu hụt ngưỡng mới có cơ sở định lượng để bổ sung đèn IR hoặc vòng đeo tay ESP32 IMU.

---

## 2. Mục tiêu, Phi mục tiêu & Điều cấm kỵ (Goals, Non-Goals, Anti-Goals)

### Goals (Mục tiêu cần đạt ở Bước 2)
- Xây dựng tracker sân khấu mới `tracker_stage_projector.py` chạy hoàn toàn trên CPU (MediaPipe Pose Lite) đạt **`>= 25–30 fps`** ở `640×480` trong phòng tối khi đã khóa Manual Exposure.
- Hiệu chuẩn **4 góc màn chiếu (4-Point Homography)** bằng click chuột lên 4 miếng băng dính trên tường, lưu vào `projector_calib.json` và tự quy đổi khi đổi độ phân giải camera.
- Xuất đúng hợp đồng OSC hiện có trong [`stage_osc.py`](../../../stage_osc.py) mà **không sửa bất kỳ dòng code C# nào bên Unity** và **không sửa `show_cues.yaml`**:
  - `/stage/performer/pos` (tâm ngực), `/stage/performer/tracked`
  - `/stage/hand/left`, `/stage/hand/right` (tâm bàn tay trái/phải thật của người diễn)
  - `/stage/pose` (`open`, `two_cupped`, `fist`, `v`, `none`)
  - `/stage/event` (`swipe2` kèm vector hướng đơn vị trong hệ trục sân khấu)
- Tách toàn bộ ngưỡng cử chỉ toàn thân ra file `body_gestures.yaml` hỗ trợ **hot-reload trong ~1 giây** (để kỹ thuật viên tinh chỉnh ngay trong phòng tối mà không phải khởi động lại tracker).
- Cung cấp **2 cấp kiểm thử**:
  - **Cấp 1 — Unit Test tự động (`test_step2_projector.py`):** Chạy `< 2 giây` không cần webcam hay Unity, xác minh toán học Homography, 4 pose toàn thân, `swipe2`, chống nổ nhầm khi đi bộ và logic chấm điểm.
  - **Cấp 2 — Kiểm thử thực địa có Camera (`--verify touch|fps|swipe|all`):** Hướng dẫn từng bước trên cửa sổ preview, tự động đo và xuất bảng **PASS / FAIL** (kèm file báo cáo JSON tùy chọn) cho Touch Test 5 điểm, Dark-room FPS, và 10x Swipe + Walk test.

### Non-Goals (Chưa làm ở Bước 2)
- **Chưa tích hợp vòng ESP32 IMU** (Phương án A: kiểm chứng giới hạn Camera thuần trước; kiến trúc vẫn tách sạch cổng `:9001` của `CueDirector` để ghép nguồn IMU về sau nếu cần).
- **Chưa bật máy chiếu thật** và chưa xử lý nhiễu ánh sáng chiếu ngược / Dark Body Mask trong Unity (thuộc Bước 4).
- **Chưa đo độ trễ toàn trình `OSC → Unity → Spout`** bằng `latency_probe.py` (thuộc Bước 3).
- **Chưa hiệu chuẩn méo cong ống kính nội tại (`camera_matrix` / `dist_coeffs`):** Với webcam chuẩn FOV `60°–78°` ở cự ly `3.5–4m`, phép chiếu phẳng Homography 4 góc là đủ chính xác cho tương tác sân khấu.

### Anti-Goals (Những điều tuyệt đối tránh)
- **Tuyệt đối không lật gương (`cv2.flip`) khung hình camera sân khấu:** Camera đặt phía khán giả nhìn vào tường; nếu lật gương sẽ làm ngược hoàn toàn chiều Trái–Phải giữa người thật và hình chiếu.
- **Tuyệt đối không hoán đổi ngược tay Trái / tay Phải:** Khi không lật gương ảnh đưa vào MediaPipe Pose, `PoseLandmark.LEFT_WRIST` (15) đã là tay trái thật của người diễn và `PoseLandmark.RIGHT_WRIST` (16) đã là tay phải thật.
- **Không tính vận tốc vung tay bằng tọa độ tuyệt đối trên khung hình:** Nếu không trừ vận tốc thân người (tâm vai/ngực), người diễn bước nhanh ngang sân khấu sẽ kích hoạt nhầm `swipe2`.
- **Không chạy MediaPipe Hands hoặc Holistic ở Bước 2:** Quá nặng CPU và rớt đốt ngón tay ở khoảng cách 4m trong phòng tối.

---

## 3. Ràng buộc hệ thống hiện có (Constraints)

1. **Môi trường Python & Thư viện:** Chạy trên `.venv.3.11` (Python 3.11) với các gói đã cài sẵn trong [`requirements.txt`](../../../requirements.txt): `opencv-python>=4.8` (hiện `4.11.0`), `numpy>=1.24`, `mediapipe==0.10.21` (`mp.solutions.pose`), `PyYAML>=6.0`, `python-osc>=1.8`. Không thêm dependency mới.
2. **Độc quyền thiết bị Webcam trên Windows (`cv2.CAP_DSHOW`):** DirectShow chỉ cho phép **1 tiến trình duy nhất** mở một webcam tại một thời điểm. Vì vậy chế độ kiểm thử thực địa (`--verify`) phải chạy chung trong tiến trình `tracker_stage_projector.py` (gọi module chấm điểm thuần túy `step2_verifier.py`) trong khi vẫn phát song song gói OSC ra `--host:--port` để quan sát trên Unity.
3. **Điều khiển Manual Exposure trên DirectShow:** Áp dụng đúng cơ chế đã kiểm chứng ở [`tracker_aruco_6dof.py`](../../../tracker_aruco_6dof.py#L109-L111):
   - Khóa thủ công: `cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25)` rồi `cap.set(cv2.CAP_PROP_EXPOSURE, value)` (đơn vị `log2(giây)`, thường trong khoảng `-8.0` đến `-4.0` trên webcam USB Windows).
   - Bật lại tự động: `cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.75)`.
   - Ghi nhận: một số driver webcam bỏ qua `CAP_PROP_AUTO_EXPOSURE` hoặc cần chỉnh thêm `CAP_PROP_GAIN`; phần mềm phải đọc lại giá trị thực từ `cap.get(...)` và hiển thị rõ FPS thực tế trên HUD để người test nhận biết ngay nếu driver không nhận lệnh khóa exposure.
4. **Tương thích OSC 100% với Bước 1 và Unity:**
   - Khi chạy Touch Test 5 điểm hoặc test tự do với Unity: gửi trực tiếp `--port 9000` (mặc định của `stage_osc.py`).
   - Khi ghép thử bài diễn 60 giây với `cue_director.py`: chỉ cần đổi tham số `--port 9001`, mọi thông điệp `/stage/performer/*`, `/stage/hand/*`, `/stage/pose`, `/stage/event` tự động đi qua bộ lọc `show_cues.yaml`.

---

## 4. Các phương án kiến trúc & Lựa chọn (Approaches)

| Phương án | Mô tả | Đánh đổi | Quyết định |
| :--- | :--- | :--- | :--- |
| **Hướng 1: Tách lõi thuần túy + Tracker sân khấu + Bộ kiểm thử 2 cấp** | Tách `projector_calib.py`, `body_gesture_engine.py` (`body_gestures.yaml` hot-reload), `step2_verifier.py`, vỏ chạy `tracker_stage_projector.py`, và `test_step2_projector.py`. | Thêm 3 module lõi nhỏ so với viết dồn 1 file. Đổi lại: test tự động 100% logic không cần camera, chỉnh ngưỡng nóng trong phòng tối bằng YAML, chấm điểm thực địa khách quan bằng số liệu, tái sử dụng nguyên vẹn cho Bước 3 & 4. | **CHỌN** *(Người dùng đã chốt)* |
| **Hướng 2: Một script duy nhất + Test thủ công bằng mắt** | Nâng cấp thẳng `tracker_mediapipe_lite.py` thành 1 file hard-code ngưỡng và người test tự nhìn mắt đếm 5 điểm / 10 cú vung. | Ít file lúc đầu, nhưng phải sửa code & khởi động lại mỗi lần tinh chỉnh ngưỡng trong phòng tối; thiếu số liệu định lượng sai số/p5 FPS; khó viết unit test. | Loại |
| **Hướng 3: MediaPipe Holistic (Pose + Hand)** | Chạy cả khung người và bàn tay để giữ nguyên đo ngón tay như Level 1. | Quá nặng CPU (tụt `< 15 fps`) và bàn tay 25–40 px ở cự ly 4m trong phòng tối không đủ chi tiết để đo đốt ngón tay. | Loại |

---

## 5. Thiết kế chi tiết Hệ thống

### 5.1. Sơ đồ Luồng dữ liệu & Cấu trúc Module

```text
[ Webcam (CAP_DSHOW, Manual Exposure) ]
                 │ (BGR frame, KHÔNG lật gương)
                 ▼
    ┌───────────────────────────────────────────────────────┐
    │              tracker_stage_projector.py               │
    │  - MediaPipe Pose Lite (model_complexity=0, CPU)      │
    │  - Phím nóng: [C] Calib, [[ / ]] Exposure, [Space]    │
    │                                                       │
    │   ┌────────────────────┐   ┌───────────────────────┐  │
    │   │ projector_calib.py │   │ body_gesture_engine.py│  │
    │   │ (Homography 4 góc) │   │ (body_gestures.yaml)  │  │
    │   └─────────┬──────────┘   └──────────┬────────────┘  │
    │             └──────────┬──────────────┘               │
    │                        ▼                              │
    │              ┌───────────────────┐                    │
    │              │ step2_verifier.py │ (--verify mode)    │
    │              └───────────────────┘                    │
    └────────────────────────┬──────────────────────────────┘
                             │ StageOscSender (stage_osc.py)
                             ▼
     UDP 127.0.0.1:9000 (Unity trực tiếp khi Touch Test)
     HOẶC UDP 127.0.0.1:9001 (cue_director.py → :9000 Unity)
```

---

### 5.2. Đặc tả Hiệu chuẩn 4 Góc Homography (`projector_calib.py` & `projector_calib.json`)

#### Quy ước tọa độ & Thứ tự 4 góc
Camera nhìn từ phía khán giả vào mặt tường chiếu (không lật gương). Người dùng chọn lần lượt **4 miếng băng dính theo chiều kim đồng hồ bắt đầu từ Trái–Trên**:

| Thứ tự | Ký hiệu | Vị trí trên tường (nhìn từ khán giả) | Tọa độ đích Unity (`[-1, 1]`) |
| :---: | :---: | :--- | :---: |
| 1 | `TL` | Góc Trái – Trên | `(-1.0, +1.0)` |
| 2 | `TR` | Góc Phải – Trên | `(+1.0, +1.0)` |
| 3 | `BR` | Góc Phải – Dưới | `(+1.0, -1.0)` |
| 4 | `BL` | Góc Trái – Dưới | `(-1.0, -1.0)` |
| *(Tham chiếu)* | `CENTER` | Tâm khung (giao 2 đường chéo trên tường thật) | `(0.0, 0.0)` |

- **Ma trận biến đổi:** `H = cv2.getPerspectiveTransform(src_4pts_px, dst_stage)` (`float32`), với `dst_stage = [[-1, 1], [1, 1], [1, -1], [-1, -1]]`.
- **Hàm ánh xạ:** `map_pixel(u_px, v_px) -> (x_raw, y_raw, x_clamped, y_clamped, inside_quad)`:
  - Tính `cv2.perspectiveTransform` cho điểm `(u_px, v_px)` → `(x_raw, y_raw)`.
  - Nếu mẫu số đồng nhất `|w| < 1e-6` (điểm gần đường chân trời phối cảnh), coi là không hợp lệ và trả về giá trị đã kẹp an toàn.
  - `inside_quad = (-1.0 <= x_raw <= 1.0) and (-1.0 <= y_raw <= 1.0)`.
  - `x_clamped, y_clamped = clamp(x_raw, -1.0, 1.0), clamp(y_raw, -1.0, 1.0)` dùng để gửi OSC sang Unity.
- **Kiểm tra hợp lệ tứ giác trước khi lưu:**
  1. Đủ 4 điểm nằm trong khung hình `[0, width] × [0, height]`.
  2. Tứ giác phải **lồi** (`cv2.isContourConvex`) và có diện tích `>= 5%` diện tích khung hình.
  3. Thứ tự góc phải đúng chiều kim đồng hồ và đúng phương hướng: diện tích có dấu trong hệ tọa độ ảnh (`y` hướng xuống) phải dương, đồng thời `TL` ở bên trái `TR` (`TL.x < TR.x`), `BL` ở bên trái `BR` (`BL.x < BR.x`), cạnh trên nằm cao hơn cạnh dưới (`(TL.y + TR.y) < (BL.y + BR.y)`). Nếu vi phạm (ví dụ click nhầm hình đồng hồ cát hoặc click ngược chiều), từ chối lưu và hiển thị thông báo rõ lỗi trên HUD để click lại.

#### Định dạng `projector_calib.json` & Độc lập độ phân giải
```json
{
  "version": 1,
  "frame_size": [640, 480],
  "corners_px": [
    [110.0, 68.0],
    [532.0, 74.0],
    [554.0, 396.0],
    [92.0, 388.0]
  ],
  "corners_norm": [
    [0.171875, 0.141667],
    [0.831250, 0.154167],
    [0.865625, 0.825000],
    [0.143750, 0.808333]
  ],
  "wall_meters": [3.0, 1.8],
  "updated_at": "2026-12-09T16:45:00"
}
```
- Khi nạp file ở độ phân giải khác (`cur_w, cur_h != frame_size`): tự động tính lại `corners_px` từ `corners_norm * (cur_w, cur_h)` và in cảnh báo lên terminal nếu tỷ lệ khung hình (`aspect ratio`) thay đổi quá `2%`.
- Nếu chưa tồn tại `projector_calib.json`: khởi động ở trạng thái chưa hiệu chuẩn (dùng ánh xạ khung hình mặc định làm dự phòng tạm, đồng thời nhắc nổi bật trên HUD *"CHUA CALIB — Bam [C] chon 4 goc bang dinh"* và không cho phép chạy Touch Test `--verify touch` trước khi có calibration hợp lệ).

---

### 5.3. Đặc tả Động cơ Cử chỉ Toàn thân (`body_gesture_engine.py` & `body_gestures.yaml`)

#### Điểm đo & Chuẩn hóa bất biến theo khoảng cách
Từ 33 landmark của MediaPipe Pose Lite, trích xuất các khớp cốt lõi:
- Vai: `LEFT_SHOULDER (11)`, `RIGHT_SHOULDER (12)` → **Tâm ngực** `chest = (ls + rs) / 2`, **Bề rộng vai** `sw = hypot(ls_px - rs_px)` (tính bằng pixel trên khung hình có điểm ảnh vuông để tỷ lệ cơ thể không bị méo theo tỷ lệ `3.0m × 1.8m` của tường chiếu).
- Hông: `LEFT_HIP (23)`, `RIGHT_HIP (24)` → **Tâm hông** `hips = (lh + rh) / 2` (dùng để biết chiều dài thân khi nhìn thấy hông; nếu khung hình cắt ngang hông thì ước lượng độ cao bụng bằng `chest_y + 1.1 * sw`).
- Tay trái & tay phải: `LEFT_WRIST (15)`, `RIGHT_WRIST (16)`, `LEFT_INDEX (19)`, `RIGHT_INDEX (20)`.
  - **Điểm chạm bàn tay (`hand_pt`):** Nếu `INDEX` có `visibility >= min_hand_visibility` thì lấy **trung điểm `(WRIST + INDEX) / 2`** (trùng tâm lòng bàn tay, giúp Touch Test 5 điểm giảm sai số lệch ~8–10 cm so với cổ tay); nếu `INDEX` bị khuất thì rơi êm về `WRIST`.
- **Ước lượng độ sâu `z`:** Giữ đúng công thức của [`tracker_mediapipe_lite.py`](../../../tracker_mediapipe_lite.py#L128-L129): `z = remap(sw / frame_w, shoulder_near, shoulder_far)` (gần camera → `-1`, xa camera → `+1`).
- **Tín hiệu `curl` gửi kèm `/stage/hand/left`, `/stage/hand/right`:** Vì ở cự ly 4m không đo đốt ngón tay, tracker gửi giá trị `curl` ước lượng theo pose hiện tại (`two_cupped → 0.50`, `fist → 1.00`, `v / open / none → 0.00`) để các hiệu ứng Unity có đọc trường `curl` vẫn hoạt động nhất quán. *(Builder Call)*

#### Quy ước 4 Pose toàn thân tách biệt hoàn toàn (Khớp `show_cues.yaml`)
Các pose được kiểm tra theo thứ tự ưu tiên từ trên xuống (đặt cấu hình trong `body_gestures.yaml`, hot-reload mỗi `1.0s`). Điều kiện hình học được thiết kế để **4 tư thế không bao giờ chồng lấn nhau** và khán giả nhìn rõ từ xa:

| Ưu tiên | Tên OSC (`/stage/pose`) | Tác dụng trên Unity (`TL_Show_60s`) | Động tác hình thể sân khấu (cự ly 3.5–4m) | Điều kiện toán học (chuẩn hóa theo `sw`) |
| :---: | :---: | :--- | :--- | :--- |
| 1 | **`v`** | Ocean — Orbit (đàn cá xoay quanh người) | **Giơ cao 2 cánh tay mở hình chữ V qua đầu/vai** | Cả 2 cổ tay đều cao hơn đường vai `>= 0.35 * sw` (`(chest_y - wrist_y) / sw >= 0.35`) **VÀ** khoảng cách 2 cổ tay `>= 1.10 * sw`. |
| 2 | **`fist`** | Ocean — Gather (đàn cá tụ về người) | **Bắt chéo / ôm thu 2 tay sát trước ngực** *(hình chữ X)* | Cả 2 cổ tay nằm trong vùng ngực (`-0.30 <= (chest_y - wrist_y)/sw <= 0.45`) **VÀ** 2 cổ tay **bắt chéo qua nhau** theo trục ngang trên ảnh (với camera nhìn đối diện ngực người diễn: cổ tay trái vốn ở bên phải ảnh có `x_L_px > x_R_px`, khi bắt chéo sẽ đảo dấu `x_L_px < x_R_px - cross_margin * sw` với `cross_margin = 0.05` — hoặc khoảng cách bắt chéo rõ rệt). |
| 3 | **`two_cupped`** | Space — Nâng thiên thạch lơ lửng | **Hai bàn tay khum nâng song song trước bụng/ngực/mặt** *(như ôm quả cầu năng lượng, không bắt chéo)* | Không bắt chéo (`x_L_px >= x_R_px`), khoảng cách 2 cổ tay `<= 0.95 * sw`, 2 tay xấp xỉ ngang tầm (`|wrist_L_y - wrist_R_y| / sw <= 0.45`), độ cao nằm trong khoảng từ bụng tới ngang đầu (`-0.85 <= (chest_y - mid_wrist_y)/sw <= 0.65`). |
| 4 | **`open`** | Mặc định (Free / nhả hiệu ứng) | **Mọi tư thế tự nhiên khác** (buông tay hai bên, đi bộ, dang ngang tự do) | Dự phòng khi không khớp 3 pose trên. |

> **Lưu ý chiều trái/phải của ảnh không lật gương khi kiểm tra bắt chéo (`fist`):** Khi người diễn đứng mặt hướng về phía camera (phía khán giả), vai trái của người diễn (`LEFT_SHOULDER`) nằm ở **bên phải** ảnh camera (`ls.x > rs.x`), còn vai phải (`RIGHT_SHOULDER`) nằm ở **bên trái** ảnh (`rs.x < ls.x`). Do đó ta định nghĩa dấu hướng mặt `facing_sign = +1 if ls.x >= rs.x else -1`, và độ tách ngang có dấu của 2 cổ tay là `signed_sep = (lw.x - rw.x) * facing_sign / sw`:
> - `signed_sep > 0`: 2 tay mở bình thường (không bắt chéo).
> - `signed_sep < -cross_margin`: 2 cổ tay đã **bắt chéo nhau** (kể cả khi người diễn quay lưng lại camera thì dấu `facing_sign` vẫn tự động đúng!).

- **Chống rung (Debounce):** Một pose mới phải khớp liên tục `debounce_frames` frame (mặc định `3` frame ≈ `100 ms` ở `30 fps`) mới đổi trạng thái `/stage/pose`.
- **Giữ trạng thái khi tay khuất ngắn (`hand_grace_sec: 0.20`):** Nếu 1 cổ tay mất visibility dưới `0.20s`, giữ pose hiện tại để tránh chớp về `open`.

#### Cơ chế phát hiện `swipe2` (Vung cánh tay — Khử chuyển động đi bộ)
Đo độc lập trên **cả 2 tay** (tay trái và tay phải); tay nào thỏa điều kiện trước sẽ bắn `/stage/event swipe2 dx dy 0.0`:

1. **Tọa độ tương đối theo thân người:** Ở mỗi frame có `sw >= min_shoulder_px` (mặc định `25 px`) và tay đủ visibility, tính:
   - `rel_x = (hand_px_x - chest_px_x) / sw`
   - `rel_y = -(hand_px_y - chest_px_y) / sw` *(dương hướng lên)*
   - Lưu bộ đệm trượt `(t, rel_x, rel_y, stage_x, stage_y)` trong cửa sổ `window_sec` (mặc định `0.25s`).
2. **Bốn điều kiện đồng thời để bắn `swipe2`:**
   - **Quãng đường tương đối:** Tìm mẫu cũ nhất trong cửa sổ `window_sec` có độ dịch chuyển lớn nhất: `disp = hypot(rel_x_now - rel_x_old, rel_y_now - rel_y_old) >= min_rel_distance` (mặc định `1.10` bề rộng vai).
   - **Vận tốc tương đối:** `speed = disp / dt >= min_rel_speed` (mặc định `4.0 sw/s`, với `dt >= 0.05s` để tránh chia cho khoảng thời gian quá nhỏ gây nhiễu).
   - **Độ thẳng quỹ đạo (Chống nhiễu giật khung xương phòng tối):** Tổng chiều dài đường đi `path_len = sum(hypot(d_rel_x, d_rel_y))` giữa các mẫu trong cửa sổ phải thỏa `disp / path_len >= min_straightness` (mặc định `0.72`). Landmark nhảy giật qua lại 1–2 frame sẽ có `disp / path_len` rất thấp và bị loại hoàn toàn.
   - **Hồi chiêu & chống giật tay về (Rearm):** Sau khi bắn `swipe2`, khóa phát lại tối thiểu `rearm_sec` (mặc định `0.50s`) **và** yêu cầu vận tốc tương đối của tay đó đã hạ dưới `rearm_max_speed` (mặc định `1.5 sw/s`) ít nhất `1` frame trước khi nạp lại (tránh cú thu tay về sau khi vung bắn thêm 1 phát ngược chiều!).
3. **Tính vector hướng đầu ra `(dx, dy, 0.0)`:**
   - Lấy vector dịch chuyển trên mặt phẳng màn chiếu đã qua Homography: `vx = stage_x_now - stage_x_old`, `vy = stage_y_now - stage_y_old`, rồi chuẩn hóa đơn vị. (Nếu biên độ trong stage quá nhỏ `< 1e-4`, dùng `(rel_x_now - rel_x_old, rel_y_now - rel_y_old)` chuẩn hóa).

#### File Cấu hình Mặc định `body_gestures.yaml`
```yaml
settings:
  debounce_frames: 3          # số frame liên tiếp giữ pose trước khi phát (~100ms ở 30fps)
  hand_grace_sec: 0.20        # giữ pose qua mất visibility tay ngắn
  min_visibility: 0.50        # ngưỡng visibility tối thiểu cho vai/cổ tay
  min_shoulder_px: 25.0       # bề rộng vai tối thiểu (pixel) để tin tưởng cử chỉ ở cự ly xa
  smoothing_alpha: 0.35       # lọc EMA nhẹ cho tọa độ gửi Unity (1.0 = tắt lọc, 0.35 = mượt ít trễ)

poses:
  v:
    min_above_shoulder_sw: 0.35   # cả 2 cổ tay cao hơn đường vai >= 0.35 * bề rộng vai
    min_wrists_dist_sw: 1.10      # 2 cổ tay mở rộng chữ V >= 1.10 * bề rộng vai
  fist:
    cross_margin_sw: 0.05         # 2 cổ tay bắt chéo qua nhau trước ngực
    y_min_sw: -0.35               # (chest_y - wrist_y)/sw >= -0.35 (không quá thấp dưới ngực)
    y_max_sw: 0.45                # (chest_y - wrist_y)/sw <= 0.45
  two_cupped:
    max_wrists_dist_sw: 0.95      # 2 cổ tay khép gần nhau <= 0.95 * bề rộng vai (không bắt chéo)
    max_y_diff_sw: 0.45           # độ lệch cao độ 2 tay <= 0.45 * bề rộng vai
    y_min_sw: -0.85               # từ ngang bụng dưới ...
    y_max_sw: 0.65                # ... tới nâng cao trước mặt/trên vai

swipe:
  event_name: swipe2
  window_sec: 0.25                # cửa sổ trượt đo cú vung tay
  min_dt_sec: 0.05                # khoảng thời gian tối thiểu của 1 cú vung
  min_rel_distance_sw: 1.10       # quãng đường tương đối so với tâm ngực (tính theo bề rộng vai)
  min_rel_speed_sw: 4.0           # vận tốc tương đối tối thiểu (bề rộng vai / giây)
  min_straightness: 0.72          # disp / path_len (loại bỏ nhiễu giật khung xương)
  rearm_sec: 0.50                 # thời gian khóa sau mỗi cú vung
  rearm_max_speed_sw: 1.50        # tốc độ phải hạ dưới ngưỡng này mới mở nạp lại (chống bắn đúp khi thu tay)
```

---

### 5.4. Đặc tả `tracker_stage_projector.py` (CLI, Exposure & Preview HUD)

#### Tham số dòng lệnh
- `--camera <int>` (mặc định `0`), `--width 640`, `--height 480`, `--fps 30`
- `--exposure <float>` (mặc định `None` = giữ auto; ví dụ `--exposure -6` để khóa Manual Exposure DirectShow ngay khi khởi động)
- `--gain <float>` (mặc định `None`; tùy chọn nâng gain phần cứng nếu camera hỗ trợ)
- `--calib <path>` (mặc định `projector_calib.json`)
- `--gestures <path>` (mặc định `body_gestures.yaml`)
- `--model-complexity <0|1>` (mặc định `0` — Pose Lite)
- `--min-visibility 0.50`, `--shoulder-near 0.35`, `--shoulder-far 0.10`
- `--host 127.0.0.1`, `--port 9000` (truyền `--port 9001` khi chạy qua `cue_director.py`)
- `--verify <none|touch|fps|swipe|all>` (mặc định `none`)
- `--solo` (bật chế độ đếm ngược `5.0s` tự thu mẫu ở từng điểm trong `--verify touch` để 1 người tự test được ở cự ly 4m không cần người bấm máy)
- `--report <path>` (tùy chọn lưu kết quả kiểm thử Bước 2 ra file JSON, ví dụ `step2_report.json`)
- `--no-preview` (chạy không cửa sổ OpenCV — chỉ dùng khi đã có `projector_calib.json` và không ở chế độ `--verify touch`)

#### Phím tắt trực tiếp trên cửa sổ Preview OpenCV
- `C`: Vào chế độ hiệu chuẩn 4 góc (click chuột trái lần lượt `TL → TR → BR → BL`; chuột phải hoàn tác 1 điểm; `Esc` hủy; tự lưu `projector_calib.json` sau điểm thứ 4).
- `[` / `]`: Giảm / tăng Manual Exposure `1.0` bước ngay trong phòng tối (tự động tắt Auto-Exposure và hiển thị giá trị `EXP` đọc lại từ driver + `FPS` tức thời lên góc màn hình).
- `A`: Bật lại Auto-Exposure (để so sánh trước/sau).
- `G`: Bật/tắt lớp phủ lưới kiểm tra 5 điểm (`TL, TR, BR, BL, Center`) và khung `global_safe_zone` (`|x| <= 0.85`).
- `Space`: Bắt đầu / chốt bước (hoặc nhảy nhanh qua cửa sổ `REST`) trong chế độ `--verify`.
- `Enter`: Chuyển sang bài test kế tiếp trong chế độ `--verify all` sau khi xem kết quả bài hiện tại.
- `Q` / `Esc`: Thoát an toàn (gửi `tracked 0`, `pose "none"`, giải phóng camera).

#### Thông tin tối thiểu trên Preview HUD
- Dòng 1: `FPS: 29.8` (màu xanh khi `>= 25`, vàng `20–25`, đỏ `< 20`) | `EXP: -6.0 (MAN)` | `CALIB: OK / MISSING`
- Dòng 2: `POSE: two_cupped` | `L: (+0.12, +0.34)` | `R: (-0.15, +0.31)` | `SW: 68px` | `REL_V: 1.2/4.0` (thanh báo vận tốc cổ tay tương đối theo ngưỡng `swipe2` để dễ căn lực vung tay trong phòng tối).
- Khung hình: Vẽ tứ giác xanh nối 4 góc băng dính đã hiệu chuẩn, 5 vòng tròn tham chiếu (`TL, TR, BR, BL, C`), khung xương thân + 2 tay, và nháy màu tím trong `0.5s` kèm mũi tên hướng mỗi khi `swipe2` kích hoạt.

---

## 6. Đặc tả Kiểm thử Bước 2 (2-Tier Verification Suite)

### 6.1. Cấp 1 — Kiểm thử Tự động không cần Camera (`test_step2_projector.py`, chạy `< 2 giây`)

Bộ `unittest` chạy trực tiếp trên `projector_calib.py`, `body_gesture_engine.py`, `step2_verifier.py` và kiểm tra đầu ra OSC với `CueEngine`:

1. **TC1 — Homography 4 góc méo phối cảnh & Chiều Trái–Phải (`TestProjectorCalibration`):**
   - Tạo tứ giác méo hình thang mô phỏng camera đặt lệch sang trái và nhìn chếch lên tường.
   - Kiểm tra 4 góc ánh xạ về đúng `(-1,+1)`, `(+1,+1)`, `(+1,-1)`, `(-1,-1)` với sai số `< 1e-4`; giao điểm 2 đường chéo trên tường thật ánh xạ về `(0.0, 0.0)`.
   - Kiểm tra chiều Trái–Phải: điểm dịch sang phải trên khung hình ảnh (`u` tăng) cho `x_stage` tăng từ `-1` sang `+1` (không ngược gương).
   - Kiểm tra lưu & nạp `projector_calib.json` ở độ phân giải khác (`640×480` → `1280×720`) giữ nguyên tọa độ ánh xạ sai số `< 1e-3`.
   - Kiểm tra từ chối tứ giác không hợp lệ: click chéo hình đồng hồ cát, click ngược chiều kim đồng hồ, hoặc diện tích `< 5%`.

2. **TC2 — Nhận diện 4 Pose toàn thân & Bất biến khoảng cách (`TestBodyGesturePoses`):**
   - Bơm khung xương tổng hợp ở 2 cự ly (`sw = 45 px` ở ~4.5m và `sw = 150 px` ở ~1.5m) cho từng tư thế: `v`, `fist` (bắt chéo), `two_cupped` (nâng song song), `open`.
   - Kiểm tra cả 2 cự ly đều nhận diện chính xác đúng pose, không chồng lấn chéo; kiểm tra `debounce_frames = 3` chặn được xung nhiễu 1–2 frame; kiểm tra hot-reload `body_gestures.yaml` bị lỗi cú pháp vẫn giữ nguyên bộ luật cũ không crash.

3. **TC3 — Phát hiện `swipe2` & Chống nổ nhầm khi đi bộ nhanh (`TestSwipeAndWalkRejection`):**
   - **Bài đi bộ nhanh (Walk Negative):** Tịnh tiến toàn bộ thân người từ trái sang phải qua toàn bộ khung hình trong `2.0s` (kèm 2 tay đung đưa tự nhiên biên độ `±0.35 sw`) → **0** sự kiện `swipe2`.
   - **Bài nhiễu phòng tối (Jitter Negative):** Cho cổ tay rung lắc ngẫu nhiên qua lại biên độ lớn 1–2 frame (`straightness < 0.72`) → **0** sự kiện `swipe2`.
   - **Bài vung tay chuẩn (Swipe Positive):** Vung tay phải sang phải trên (`+0.8, +0.6`) và tay trái sang trái (`-1.0, 0.0`) → phát đúng `swipe2`, góc lệch hướng `< 10°`; thu tay về ngay sau đó không bắn đúp nhờ cơ chế `rearm_sec` + `rearm_max_speed_sw`.

4. **TC4 — Bộ chấm điểm thực địa `Step2Verifier` (`TestStep2VerifierGrading`):**
   - Kiểm tra kịch bản `PASS` toàn bộ: 5 điểm chạm sai số `<= 0.10` đúng dấu, FPS trung bình `29.2` / `p5` theo cửa sổ `0.5s` đạt `24.5` / `tracked_ratio 98%`, Walk `0` false positive, Swipe `9/10` đúng hướng (`<= 45°`) và `double_fires == 0`.
   - Kiểm tra các kịch bản `FAIL` độc lập: (a) ngược dấu Trái–Phải ở `TL`/`TR`, (b) 1 góc lệch `> 0.15`, (c) FPS cửa sổ `0.5s` tụt `14.0 fps` do Auto-Exposure (đồng thời xác nhận nhiễu đơn lẻ 1 frame USB jitter không làm FAIL oan `p5`), (d) Walk bị `1` lần nổ nhầm, (e) Swipe chỉ đạt `8/10`, lệch hướng `> 45°`, hoặc có `double_fires >= 1` khi thu tay về → xác nhận hệ thống báo đúng nguyên nhân lỗi và gợi ý khắc phục tương ứng.

5. **TC5 — Tích hợp OSC End-to-End với `CueEngine` (`TestOscIntegrationWithStep1`):**
   - Xác nhận gói tin phát ra từ đường ống Bước 2 (`/stage/performer/pos`, `/stage/hand/left`, `/stage/hand/right`, `/stage/pose`, `/stage/event`) kích hoạt thành công cả 3 Cue (`two_cupped` ở Space, `v`/`fist` ở Ocean, `swipe2` ở Ocean climax) trong `show_cues.yaml` khi qua `CueDirector` (`:9001 → :9000`).

---

### 6.2. Cấp 2 — Quy trình & Công cụ Kiểm thử Thực địa Bước 2 (`--verify`, Có Camera, Chưa cần Máy chiếu)

#### Chuẩn bị vật lý (Khung băng dính trên tường)
1. Dán **4 miếng băng dính tương phản cao** đánh dấu 4 góc màn chiếu dự kiến (mẫu: rộng `3.0m × cao 1.8m`, mép dưới cách sàn `40cm`) và **1 miếng băng dính nhỏ ở đúng tâm khung** (`1.5m` ngang × `1.3m` cách sàn).
2. Đặt camera trên chân máy cách tường **`3.5m – 4.0m`** (cùng phía khán giả), căn góc sao cho thấy trọn 4 miếng băng dính + toàn thân người diễn (dư lề tối thiểu `~10%`).
3. Chạy `.\.venv.3.11\Scripts\python.exe tracker_stage_projector.py --verify all --report step2_report.json` (mở song song Unity nhận cổng `9000` ở chế độ tự do / `Free Plunge` để quan sát trực tiếp).
4. Bấm **`C`** và click lần lượt 4 miếng băng dính `TL → TR → BR → BL` để lưu `projector_calib.json`.

#### Bài test 2A — Touch Test 5 Điểm (`--verify touch`)
- HUD lần lượt yêu cầu người diễn bước tới đặt tay lên từng miếng băng dính theo thứ tự: `TL (-1,+1)` → `TR (+1,+1)` → `BR (+1,-1)` → `BL (-1,-1)` → `CENTER (0,0)`.
- Ở mỗi điểm, khi tay đã áp lên băng dính, kỹ thuật viên nhấn **`Space`** để hệ thống thu mẫu trong `0.6 giây` (~15–18 frame) của bàn tay gần điểm mục tiêu nhất đang `tracked=1`, lấy giá trị trung vị (median) để loại nhiễu đơn frame rồi tính sai số Euclid `err = hypot(x_med - tx, y_med - ty)`. *(Nếu chỉ có 1 người tự test cách máy tính 4m: thêm tùy chọn `--solo` — nhấn `Space` một lần, hệ thống tự đếm ngược `5.0 giây` kèm tiếng bíp cho mỗi điểm để người diễn kịp bước tới áp tay rồi tự động thu mẫu `0.6 giây` — Builder Call).*
- **Tiêu chí PASS 2A:**
  - Cả 4 góc đều **đúng dấu** `sign(x)` và `sign(y)` (xác nhận 100% đúng chiều Trái–Phải và Trên–Dưới).
  - Sai số mỗi điểm **`err <= 0.15`** (tương đương lệch `<= ~22 cm` trên chiều ngang `3m`, bao gồm sai lệch tự nhiên từ đầu ngón chạm băng dính tới tâm bàn tay; mức tốt là `<= 0.10`).
  - Quan sát bằng mắt trên màn hình Unity song song: tay/nhân vật di chuyển trùng góc và cùng chiều khi người diễn bước Trái ↔ Phải.

#### Bài test 2B — Độ ổn định FPS & Tracking trong Phòng tối (`--verify fps`)
- **Tắt toàn bộ đèn chiếu sáng phòng**, chỉ giữ đúng cấu hình ánh sáng dự kiến khi chiếu máy chiếu (ví dụ: đèn rọi xiên cánh gà Mức 1 hoặc đèn IR 850nm Mức 2).
- Dùng phím **`[`** / **`]`** khóa Manual Exposure sao cho khung xương người rõ nét, tay vẫy không bị nhòe bóng ma.
- Nhấn **`Space`** để bắt đầu ghi log trong **`20 giây`** (trong lúc đó người diễn đi bộ qua lại giữa khung và giơ/vẫy tay ở tốc độ biểu diễn thật).
- **Cách tổng hợp FPS *(Builder Call)*:** Chia đoạn đo `20 giây` thành `40` cửa sổ không chồng lấn mỗi cửa sổ **`0.5 giây`** (đếm `frames_in_bucket / 0.5`), rồi tính `avg_fps` trên toàn bộ `20 giây` và `p5_fps` là phân vị thứ 5 trên `40` cửa sổ đó. Dùng cửa sổ `0.5 giây` thay vì `1 / dt` từng frame đơn lẻ giúp không bị FAIL oan bởi nhiễu lập lịch USB 1 frame trên Windows DirectShow, nhưng vẫn bắt chính xác mọi hiện tượng tụt FPS kéo dài cục bộ (`>= 0.5s`).
- **Tiêu chí PASS 2B:**
  - `avg_fps >= 25.0 fps` (mục tiêu lý tưởng `28–30 fps`).
  - `p5_fps >= 20.0 fps` (tính trên các cửa sổ `0.5s`, không bị khựng kéo dài cục bộ).
  - `tracked_ratio >= 95%` (tỷ lệ số frame giữ vững khung xương khi người đứng hoàn toàn trong khung).

#### Bài test 2C — 10 Cú Vung Tay & Chống Nổ Nhầm khi Đi Bộ (`--verify swipe`)
Thực hiện ngay trong điều kiện phòng tối vừa khóa exposure ở Bài 2B:
1. **Pha 1 — Walk Negative Test (`15 giây`):** Nhấn `Space` (kèm đếm ngược `3.0 giây` chuẩn bị), người diễn đi bộ bình thường từ trái sang phải, quay đầu, nâng hạ tay tự nhiên (không vung mạnh) trong `15 giây`.
   - **Tiêu chí PASS Pha 1:** `walk_false_positives == 0`.
2. **Pha 2 — 10x Swipe Test (`10 lượt có nhịp cố định`, *Builder Call*):**
   - Nhấn `Space` một lần để chạy chuỗi **`10` lượt liên tiếp theo nhịp** (mỗi lượt gồm `2.5 giây` cửa sổ `ACTIVE` để vung 1 cú + `1.5 giây` cửa sổ `REST` để hạ/thu tay; tổng ~40 giây, vừa chạy được một mình ở cự ly 4m như nhịp nhạc, vừa cho phép kỹ thuật viên bấm `Space` nhảy nhanh sang lượt kế nếu đứng cạnh máy).
   - Ở mỗi lượt `1..10`, HUD hiển thị rõ mũi tên hướng mục tiêu luân phiên theo chu kỳ cố định (`Phải (+1,0)` → `Trái (-1,0)` → `Chéo lên Phải (+0.71,+0.71)` → `Chéo lên Trái (-0.71,+0.71)`, lặp lại đủ 10 lượt) để `Step2Verifier` **tự động chấm hướng** khách quan:
     - **Lượt đạt (`hit`):** Nhận đúng `1` sự kiện `swipe2` trong cửa sổ `ACTIVE` (`2.5s`) có góc lệch với vector mục tiêu **`<= 45°`** (`dot >= 0.707`).
     - **Bắn đúp (`double_fire`):** Nếu trong cùng cửa sổ `ACTIVE` xuất hiện sự kiện `swipe2` thứ 2 trở đi, **hoặc** trong cửa sổ `REST` (`1.5s`) ngay sau đó phát sinh thêm `swipe2` do thu tay về → cộng vào `double_fires`.
   - **Tiêu chí PASS Pha 2:**
     - `swipe_hits >= 9 / 10` (`>= 90%`, đã bao gồm điều kiện đúng hướng `<= 45°`).
     - `double_fires == 0` (điều kiện cứng để tránh bắn đúp vào Unity khi thu tay về).

#### Cổng quyết định sau Bước 2 (Hardware Decision Gate)
Cuối `--verify all`, hệ thống tự in bảng tổng kết và lưu `step2_report.json` với kết luận định hướng rõ ràng:
- **ALL PASS (2A + 2B + 2C đều đạt):** Camera thuần đủ tiêu chuẩn cho Demo Level 2 → chuyển thẳng sang **Bước 3 (Đo độ trễ `latency_probe.py`)**.
- **2B FAIL (`FPS < 25` hoặc `tracked_ratio < 95%`):** Auto-Exposure chưa khóa được / phòng quá tối → tăng đèn rọi xiên cánh gà (Mức 1) hoặc chuyển sang Camera NoIR + lọc IR-Pass 850nm + đèn IR 850nm (Mức 2).
- **2B PASS nhưng 2C FAIL (`Swipe < 9/10` hoặc `walk_false_positives > 0`):** Trước tiên tinh chỉnh `min_rel_distance_sw` / `min_rel_speed_sw` trong `body_gestures.yaml` và test lại; nếu vẫn `< 9/10` do vung quá nhanh bị motion blur trong phòng tối → kích hoạt phương án bổ sung **vòng đeo cổ tay ESP32 + IMU**.

---

### 6.3. Checklist Nghiệm thu Bước 2 (Trước khi sang Bước 3)
Bước 2 được coi là **HOÀN TẤT (PASS)** khi thỏa toàn bộ 6 mục sau:
- [ ] `.\.venv.3.11\Scripts\python.exe -m unittest test_step2_projector.py -v` báo **100% Test Cases PASS**.
- [ ] File `projector_calib.json` đã được tạo bằng click 4 miếng băng dính thực tế tại đúng cự ly camera `3.5m – 4m`.
- [ ] **Bài test 2A (Touch 5 điểm):** PASS cả 5 điểm (`err <= 0.15`, đúng dấu 4 góc) và quan sát trực tiếp trên Unity thấy đúng chiều Trái–Phải.
- [ ] **Bài test 2B (Phòng tối FPS):** PASS trong phòng tối với Manual Exposure (`avg FPS >= 25`, `p5 FPS >= 20`, `tracked_ratio >= 95%`).
- [ ] **Bài test 2C (10x Swipe + Walk):** PASS (`walk_false_positives == 0` trong 15s đi bộ và `>= 9/10` cú vung tay nhận đúng hướng).
- [ ] **Chạy thử liên thông Bước 1 + Bước 2:** Chạy `cue_director.py` (`:9001 → :9000`) + `tracker_stage_projector.py --port 9001` và kiểm chứng người diễn thật đứng cách camera 4m kích hoạt mượt cả 3 Cue (`two_cupped`, `v`/`fist`, `swipe2`) theo kịch bản 60 giây trên Unity.

---

## 7. Những phần để ngỏ cho người lập trình (What's Left to the Builder)

- Cách tổ chức chi tiết các lớp/hàm bên trong `projector_calib.py`, `body_gesture_engine.py`, `step2_verifier.py` (miễn giữ đúng ranh giới tách logic thuần túy khỏi OpenCV/Camera I/O để `test_step2_projector.py` không cần thiết bị thật).
- Giao diện trực quan (màu sắc, kích thước font, bố cục thanh đo `REL_V` và hướng dẫn từng bước trên cửa sổ OpenCV preview của `tracker_stage_projector.py`).
- Chi tiết cấu trúc nội bộ file báo cáo `step2_report.json` (miễn ghi đủ ngày giờ, độ phân giải, giá trị exposure, sai số 5 điểm, thống kê FPS `avg`/`p5`/`tracked_ratio`, số liệu `walk_false_positives` & `swipe_hits/10`, và kết quả `PASS/FAIL` từng mục).
- Cơ chế thử fallback giữa `CAP_PROP_AUTO_EXPOSURE = 0.25` và `1.0` nếu phát hiện webcam đang chạy backend khác ngoài DirectShow.
