# StageFlying Tracker (CPU)

Phần tracker Python của PoC StageFlying: đọc webcam trên CPU (ArUco 6-DoF / MediaPipe) và gửi tư thế người bay qua OSC/UDP `127.0.0.1:9000` sang Unity.

| File | Vai trò |
|---|---|
| `stage_osc.py` | Hợp đồng OSC: địa chỉ, quy ước trục/góc |
| `tracker_aruco_6dof.py` | Webcam + marker ArUco 5 cm (`--make-marker 0` để tạo marker in) |
| `tracker_mediapipe_lite.py` | MediaPipe Pose Lite (chỉ vị trí) |
| `tracker_mediapipe_hand.py` | Bàn tay (tối đa 2) điều khiển người bay; gửi từng tay `/stage/hand/left`, `/stage/hand/right`; động tác tay đọc từ `gestures.yaml` → `/stage/pose`, `/stage/event` |
| `gestures.yaml` | **Định nghĩa động tác** (tư thế + sự kiện). Sửa và Save khi tracker đang chạy là có hiệu lực |
| `gesture_engine.py` | Đo bàn tay và áp luật trong `gestures.yaml` |
| `tracker_stage_projector.py` | **Mức 2**: người đứng trước màn chiếu. MediaPipe Pose + hiệu chỉnh 4 góc → vị trí thân, hai tay (`curl = -1`), động tác từ `body_gestures.yaml` |
| `projector_calib.py` | Hiệu chỉnh 4 góc màn chiếu (homography), lưu `projector_calib.json` |
| `body_engine.py` | Đo thân người (chia theo bề rộng vai) và áp luật trong `body_gestures.yaml` |
| `body_gestures.yaml` | **Động tác cánh tay** mức 2 (`v`, `open`, `two_cupped`, `swipe2`); Save là có hiệu lực |
| `mock_performer_sender.py` | Giả lập người bay, không cần webcam (`--view`, `--speed 0`, `--pose cycle`, `--swipe-every 5`, `--hands`) |
| `mock_timecode_sender.py` | Giả lập OSC timecode cho show |
| `artnet_monitor.py` | Xem gói Art-Net |
| `latency_probe.py` | Đo độ trễ OSC → Spout |

## Cài đặt

```powershell
python -m pip install -r requirements.txt
python mock_performer_sender.py
```

- Không cài cùng lúc `opencv-python` và `opencv-contrib-python`.
- ArUco dùng `cv2.SOLVEPNP_SQPNP` (IPPE cho kết quả lật/NaN trên OpenCV 5.0.0).
- MediaPipe (tracker bàn tay) chạy trong venv Python 3.11 với `mediapipe==0.10.21`:

```powershell
py -3.11 -m venv .venv-mp
.venv-mp\Scripts\python -m pip install mediapipe==0.10.21 python-osc pyyaml
.venv-mp\Scripts\python tracker_mediapipe_hand.py
```

## Thêm / sửa động tác (không cần sửa code)

1. **Tracker:** mở `gestures.yaml`, thêm một tư thế dưới `poses:` (ngón nào duỗi/gập, khoảng cách
   giữa các đầu ngón) hoặc một sự kiện dưới `events:` (`swipe` = vuốt, `hold` = giữ tư thế N giây).
   Save → tracker tự nạp lại (file lỗi thì báo lỗi và giữ bản cũ). Cửa sổ preview hiện tên tư thế,
   các ngón đang duỗi (`TIMRP`) và giá trị `gap` để chỉnh ngưỡng.
2. **Unity**, chọn tên đó làm gì:
   - Cá: `FishBoids` → **Gesture bindings**: tên → một preset **Fish Behaviour** (kéo asset vào ô
     `Behaviour`) hoặc hành vi có sẵn `Gather` / `Orbit` / `Swim`. Tư thế: chạy khi đang giữ; sự kiện:
     chạy trong `Duration` giây.
   - Preset mới: Project → Create → StageFlying → Fish Behaviour. Hai kiểu: **Ring** (vòng quanh người
     biểu diễn: bán kính, độ dày, tốc độ, quay 1 chiều/2 chiều/ngược) và **Flow** (cả đàn bơi theo hướng
     sự kiện / hướng cố định / hướng người bay, hoặc tản ra / lao về người biểu diễn). Mẫu có sẵn trong
     `Assets/_VFX/FishBehaviours/` (Scatter, RushToPerformer, FollowFlight, WideSlowOrbit, ReverseOrbit).
   - Hiệu ứng khác: thêm component **GestureTrigger** vào GameObject bất kỳ, gõ tên động tác, kéo thả
     hành động vào `On Pose Start` / `On Pose End` / `On Weight` (0..1) / `On Event` / `On Event Direction`.
3. Thử không cần webcam: `python mock_performer_sender.py --pose <tên>` hoặc
   `--swipe-every 5 --swipe-event <tên>`.

OSC: `/stage/pose s <tên>` (gửi khi đổi + mỗi giây, `none` = không có) và
`/stage/event s <tên> f dx f dy f dz`. Unity vẫn nhận các message cũ `/stage/performer/gesture`
và `/stage/performer/swipe` (tương ứng `open`/`fist`/`v` và `swipe2`).

## Hai bàn tay, độ cong và động tác "hai tay cong" (thiên thạch không trọng lực)

Tracker bàn tay theo dõi tối đa **2 tay**. Trái / phải là tay thật của người (ảnh đã lật kiểu
gương trước khi đưa vào MediaPipe nên nhãn tay đúng; hai tay cùng nhãn thì tay nằm bên phải ảnh
là tay phải).

- **Một tay** trong khung: điều khiển người bay như cũ.
- **Hai tay**: người bay theo **trung điểm** hai tay (x, y, z lấy trung bình); hướng thân theo tay
  chọn bằng `--hand` (`any` = tay phải). `--two-hands primary` = chỉ tay `--hand` điều khiển (như cũ).
- Tư thế một tay và sự kiện (vuốt / giữ) đo trên tay chính (`--hand`; `any` + hai tay = tay phải).

OSC mỗi tay (gửi mỗi frame khi thấy tay; mất tay gửi `tracked 0` một lần, rồi lặp lại trạng thái
cuối mỗi giây):

```
/stage/hand/left   i tracked, f x, f y, f z, f curl
/stage/hand/right  i tracked, f x, f y, f z, f curl
```

x, y, z chuẩn hoá [-1, 1] giống hệt `/stage/performer/pos` (tâm lòng bàn tay; cỡ lòng bàn tay
→ z, cùng `--margin`, `--size-near`, `--size-far`). **curl** = độ cong bàn tay: 0 = duỗi phẳng,
1 = nắm chặt. Đo bằng góc gập 3 khớp (gốc, giữa, đầu ngón) của 4 ngón trỏ..út trên landmark 3D,
nên không đổi khi xoay tay hay đưa tay xa / gần: mỗi ngón `(tổng góc - curl_flat_deg) /
(curl_fist_deg - curl_flat_deg)` (mặc định 20° → 0, 250° → 1), rồi lấy trung bình 4 ngón.

Động tác mới trong `gestures.yaml`:

| Tên | Loại | Điều kiện |
|---|---|---|
| `cupped` | tư thế một tay | **bàn tay cong** (khum, như ôm quả bóng): `curl` 0.30..0.65, 4 ngón cong đều (`curl_spread` ≤ 0.5). Đặt trước `fist` |
| `fist` | tư thế một tay | 4 ngón gập (tay cong vừa đã thành `cupped`) |
| `two_cupped` | tư thế **hai tay** (`two_hand_poses:`) | cả hai tay `cupped` → gửi `/stage/pose two_cupped`: **thiên thạch bay lên lơ lửng như không trọng lực** |

Mục `two_hand_poses:` (mỗi mục `left: <tư thế>`, `right: <tư thế>`, `any` = sao cũng được) được xét
**trước** các tư thế một tay khi thấy cả hai tay, cùng cơ chế chống rung (`debounce_frames`).
Preview ghi `L 0.45` / `R 0.47` (độ cong) cạnh mỗi tay và `TWO HANDS: two_cupped` khi khớp.
Ngưỡng `curl` trong `gestures.yaml` cần chỉnh lại theo webcam / tay thật.

Thử không cần webcam (Unity nhận cả hai tay, độ cong và tư thế):

```powershell
python mock_performer_sender.py --hands                    # chu kỳ 12 s: xòe -> hai tay cong (two_cupped) -> nắm tay phải -> xòe
python mock_performer_sender.py --hands --hands-period 8   # nhanh hơn
```

## Mức 2: đứng trước màn chiếu

1. Dán khung băng dính **đúng tỉ lệ 16:9** (ví dụ 3,0 × 1,69 m) lên tường. Đặt webcam **ở chỗ sẽ treo máy chiếu**, nhìn trọn khung.
2. Hiệu chỉnh: `.venv-mp\Scripts\python tracker_stage_projector.py --calibrate`, click 4 góc theo thứ tự trên-trái → trên-phải → dưới-phải → dưới-trái, Enter để lưu.
3. Chạy: `.venv-mp\Scripts\python tracker_stage_projector.py` (phòng tối: thêm `--exposure -6`; dưới 25 fps: `--model 0`).
4. Unity: `StageFlying.exe -sfProjector` (thêm `-sfProjectorGrid` để hiện dấu góc và chấm tay khi test). (có sau khi làm Task 5–8 phía Unity)
5. Chỉnh ngưỡng động tác trong `body_gestures.yaml` theo giá trị hiện trên preview.

Test không cần camera: `python -m unittest test_body_engine test_projector_calib -v`.
