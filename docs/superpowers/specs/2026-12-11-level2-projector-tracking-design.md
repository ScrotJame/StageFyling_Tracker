# Thiết kế Mức 2 – Phần A + D: Tracker đứng trước màn chiếu & chế độ máy chiếu Unity

- **Ngày:** 11/12/2026
- **Trạng thái:** đã triển khai phần A + D (11/12/2026); nghiệm thu #1, #6 đạt, #2–#5 chờ người
- **Tài liệu gốc:** [`../../level2_projector_setup_and_testing.md`](../../level2_projector_setup_and_testing.md), [`../../sensor_fusion_and_cue_timing.md`](../../sensor_fusion_and_cue_timing.md)
- **Repo bị ảnh hưởng:** `PythonTracker_CPU` (tracker, engine, test) và `StageFlying` (Unity: chế độ máy chiếu, test EditMode)

## 1. Mục tiêu và phạm vi

Mức 2 đích tới là **demo phòng máy chiếu**: người diễn đứng trước tường chiếu, cách camera 3–5 m, tương tác 1:1 với hình chiếu sau lưng. Phòng **chưa có máy chiếu**, nên phần này phải kiểm được toàn bộ khi chưa có máy chiếu (dùng khung băng dính trên tường và màn hình máy tính) rồi mới mang lên máy chiếu.

Phần cứng có: **chỉ webcam RGB** đang dùng ở mức 1.

Mức 2 được tách thành các phần, mỗi phần có spec riêng:

| Phần | Nội dung | Spec này? |
|---|---|---|
| A | Tracker đứng trước màn: hiệu chỉnh 4 góc + MediaPipe Pose + động tác cánh tay | **Có** |
| D | Unity: chế độ máy chiếu (`[-1, 1]` khớp mép hình, ẩn avatar) | **Có** |
| B | CueDirector: cửa sổ timecode, tự bắn khi trượt cue, vùng cấm, phím bắn tay | Không (spec sau) |
| C | Vòng IMU ESP32 | Không (không có phần cứng) |

**Ngoài phạm vi spec này:** CueDirector, mặt nạ tối quanh người diễn, test nhiễu ánh sáng ngược từ máy chiếu (Bước 4 tài liệu gốc), IMU, camera IR / độ sâu, trục z (tiến/lùi).

**Mức 1 không bị ảnh hưởng:** không có cờ `-sfProjector` thì Unity chạy y như cũ; `tracker_mediapipe_hand.py`, `gesture_engine.py`, `gestures.yaml` không sửa.

## 2. Kiến trúc và luồng dữ liệu

```
Webcam RGB (đặt SÁT chỗ máy chiếu sau này, nhìn trọn khung băng dính)
   │ 640×480, khóa phơi sáng tay
   ▼
tracker_stage_projector.py          (.venv-mp, Python 3.11 + mediapipe 0.10.21)
   ├─ MediaPipe Pose (ảnh KHÔNG lật gương)
   ├─ projector_calib.json ── homography pixel → [-1,1] mặt tường
   ├─ body_engine.py  ◄── body_gestures.yaml (tự nạp lại khi Save)
   └─ OSC 127.0.0.1:9000
        /stage/performer/pos      x y = tâm hai vai qua homography, z = 0
        /stage/performer/tracked
        /stage/hand/left|right    tracked, x, y, z = 0, curl = -1
        /stage/pose  s two_cupped | open | v | none
        /stage/event s swipe2 dx dy 0
   ▼
Unity  StageFlying.exe -sfProjector
   ├─ StageCoordinateMapper: (x,y) → điểm trên mặt phẳng nhìn từ Cam_LED, mép [-1,1] = mép hình
   ├─ ẩn avatar + CableRig, người bay chỉ theo tracker
   └─ Spout StageFlying_LED → OBS toàn màn hình (màn hình phụ bây giờ, máy chiếu sau này)
```

Quyết định:

1. **Camera đặt sát ống kính máy chiếu tương lai.** Homography ánh xạ lên mặt phẳng tường. Khi camera và máy chiếu cùng góc nhìn, điểm ảnh của tay trên camera trùng với "bóng" của tay trên tường, nên hiệu ứng rơi đúng chỗ kể cả khi người đứng cách tường 0,5–1 m. Giai đoạn chưa có máy chiếu: đặt camera ở chỗ dự định treo máy chiếu.
2. **Không lật gương.** Camera nhìn từ phía khán giả vào tường. Phải trong ảnh = phải trên tường = `+x` Unity. Nhãn `LEFT_*` của MediaPipe Pose là tay trái thật của người diễn (người quay mặt về camera), không cần sửa nhãn.
3. **z = 0** cho mọi điểm. Ở chế độ máy chiếu, Unity bỏ qua z.
4. **Tên động tác giữ như mức 1**, để binding Unity sẵn có dùng tiếp: `FishBoids` (`fist` → Gather, `v` → Orbit, `swipe2` → Swim), `AsteroidField` (`two_cupped`), `GestureTrigger`.
5. **Không lọc ở Python.** Unity đã lọc One-Euro (`PerformerMotion`, `HandsMotion`); giữ một chỗ lọc duy nhất.

### 2.1 Thay đổi hợp đồng OSC

Chỉ thêm một quy ước, không thêm địa chỉ:

- `/stage/hand/left|right`: đối số `curl` nhận thêm giá trị **`-1` = không đo được** (tracker thân người ở xa không đọc được ngón tay). Giá trị `0..1` giữ nghĩa cũ.

Theo quy tắc 2 của AGENTS.md, phải sửa **đồng thời**: `stage_osc.py` (comment + hằng `CURL_UNKNOWN = -1.0`), `OscPerformerReceiver.cs` / `HandsMotion.cs` / `AsteroidField.cs`, và `docs/SPEC.md` §5.

## 3. Phần A – Tracker (`PythonTracker_CPU`)

### 3.1 File mới

| File | Vai trò |
|---|---|
| `tracker_stage_projector.py` | Đọc webcam, chạy Pose, hiệu chỉnh, homography, gửi OSC, preview |
| `projector_calib.py` | Hàm thuần: kiểm tứ giác, tính homography, đọc/ghi `projector_calib.json`, ánh xạ điểm (tách riêng để test không cần camera) |
| `body_engine.py` | Đo đặc trưng thân người, áp luật `body_gestures.yaml`, sự kiện |
| `body_gestures.yaml` | Định nghĩa tư thế/sự kiện thân người (sửa + Save khi đang chạy là có hiệu lực) |
| `test_body_engine.py`, `test_projector_calib.py` | unittest |
| `projector_calib.json` | Sinh ra khi hiệu chỉnh, theo từng phòng; thêm vào `.gitignore` |

### 3.2 Hiệu chỉnh 4 góc

- Vào chế độ hiệu chỉnh bằng `--calibrate` hoặc phím `C` trong preview.
- Click lần lượt 4 góc khung băng dính: **Trên-trái → Trên-phải → Dưới-phải → Dưới-trái**. Preview vẽ điểm đã chọn kèm số thứ tự. `R` chọn lại, `Enter` lưu, `Esc` hủy.
- `projector_calib.json`: `{ "version": 1, "camera": <index>, "width": <px>, "height": <px>, "corners_px": [[u,v] ×4] }`.
- Ma trận: `cv2.getPerspectiveTransform(corners_px → [(-1,+1), (+1,+1), (+1,-1), (-1,-1)])`. Trục y hướng lên (`+1` = mép trên), đúng quy ước `[-1, 1]` hiện có.
- Từ chối lưu (báo lỗi trên preview) khi tứ giác không lồi, hoặc thứ tự 4 góc không theo chiều kim đồng hồ trong ảnh.
- Khi chạy, nếu độ phân giải camera khác `width`/`height` trong file thì báo lỗi và dừng.
- Không có file: chạy tiếp với ánh xạ cả khung hình, preview hiện cảnh báo đỏ **"CHƯA HIỆU CHỈNH"**.
- Điểm ngoài khung: gửi nguyên giá trị, giới hạn `[-1,5, 1,5]`. Không cấm vùng rìa ở tracker (việc của CueDirector, phần B).

**Ràng buộc khung:** khung băng dính phải **cùng tỉ lệ 16:9** với hình chiếu (ví dụ rộng 3,0 m × cao 1,69 m). Homography kéo mọi tứ giác về `[-1, 1]`; khác tỉ lệ thì hình bị giãn và hiệu ứng lệch khỏi tay. **[Lệch KH]** tài liệu gốc ví dụ 3 × 1,8 m (5:3).

### 3.3 Tracker

- MediaPipe Pose qua API `solutions` (giống `tracker_mediapipe_lite.py`), chạy trong `.venv-mp`.
- Cờ:
  - `--camera`, `--width 640`, `--height 480`
  - `--model 1` (0 nếu FPS < 25)
  - `--exposure` (khóa phơi sáng tay, giống `tracker_aruco_6dof.py`)
  - `--min-visibility 0.5`
  - `--calib projector_calib.json`, `--calibrate`
  - `--gestures body_gestures.yaml`
  - `--host`, `--port`, `--no-preview`
- Điểm gửi đi, tất cả qua homography:
  - **Người** = trung điểm hai vai (landmark 11, 12) → `/stage/performer/pos x y 0`.
  - **Tay** = trung bình cổ tay + đốt ngón trỏ + đốt ngón út: trái 15/17/19, phải 16/18/20 → `/stage/hand/<bên> 1 x y 0 -1`.
- Một tay có `visibility` trung bình < ngưỡng thì coi là mất tay đó. Vai không thấy thì coi là mất người.
- Mất tay/người: gửi `tracked 0` một lần, rồi lặp lại trạng thái cuối mỗi giây (giống `tracker_mediapipe_hand.py`).
- `/stage/pose` gửi khi đổi và mỗi giây; `/stage/event` gửi một lần.
- Terminal in FPS camera và thời gian xử lý mỗi khung (ms) mỗi giây.
- Preview hiện:
  - khung tứ giác hiệu chỉnh + lưới
  - khung xương Pose
  - chữ to `L (x, y)` / `R (x, y)` theo tọa độ tường, để làm bài test chạm ngay trên máy tính
  - tên tư thế hiện tại
  - giá trị mọi đặc trưng của `body_engine` (để chỉnh ngưỡng)

### 3.4 `body_engine.py` và `body_gestures.yaml`

**Đặc trưng.** Đo trong tọa độ ảnh, y hướng lên, mọi khoảng cách chia cho **bề rộng vai S** (pixel giữa landmark 11 và 12), nên không phụ thuộc khoảng cách người–camera:

| Tên | Ý nghĩa |
|---|---|
| `wrist_gap` | khoảng cách hai cổ tay / S |
| `spread` | khoảng cách ngang hai cổ tay / S |
| `left_height`, `right_height` | (y cổ tay − y vai cùng bên) / S; dương = cao hơn vai |
| `left_above_head`, `right_above_head` | cổ tay cao hơn mũi (landmark 0), kiểu bool |

Một tay mất thì các đặc trưng phụ thuộc tay đó không có giá trị, và luật dùng đặc trưng đó không khớp.

**Luật tư thế.** `poses:` xét từ trên xuống, tư thế đầu tiên khớp được chọn. Mỗi tư thế có `when:` gồm điều kiện trên các đặc trưng: khoảng `{min, max}` (có thể thiếu một đầu) hoặc `true/false` cho đặc trưng bool. Tư thế phải khớp `debounce_frames` khung liên tiếp mới được tính. Không khớp gì: `unmatched: none` gửi `none`, `keep` giữ tư thế trước.

**Sự kiện:**
- `type: swipe` dùng lại `SwipeDetector` của `gesture_engine.py` (import, không sửa file đó). Đầu vào là **vị trí cổ tay trừ tâm hai vai**, đo theo S, nên cả người bước ngang không sinh vận tốc tương đối. Cổ tay đo là tay ghi ở `hand: left|right|any` (`any` = tay nào vượt ngưỡng trước). Hướng `dx dy` gửi đi tính trong tọa độ tường (qua homography), chuẩn hóa độ dài 1, `dz = 0`.
- `type: hold` giữ tư thế `pose` đủ `seconds` giây thì bắn một lần mỗi lần vào tư thế, như mức 1.

**Tự nạp lại:** kiểm `mtime` mỗi ~1 s. File lỗi thì in lỗi, hiện trên preview và giữ bản cũ.

**Nội dung khởi đầu** (ngưỡng sẽ chỉnh lại theo phòng thật):

```yaml
settings:
  debounce_frames: 3
  unmatched: none

poses:
  v:            # hai tay giơ cao chữ V qua đầu -> cá xoay quanh (FishBoids "v" = Orbit)
    when: {left_above_head: true, right_above_head: true, wrist_gap: {min: 1.8}}
  open:         # dang rộng hai cánh tay ngang vai
    when: {spread: {min: 2.6}, left_height: {min: -0.6, max: 0.8}, right_height: {min: -0.6, max: 0.8}}
  two_cupped:   # hai cổ tay khép lại trước ngực/bụng -> thiên thạch (AsteroidField tự kiểm việc nâng lên)
    when: {wrist_gap: {max: 0.8}, left_height: {min: -2.5, max: 0.5}, right_height: {min: -2.5, max: 0.5}}

events:
  swipe2:       # vung nhanh cả cánh tay ngang người -> cá phóng theo hướng vung
    type: swipe
    hand: any
    distance: 1.5   # tính theo bề rộng vai
    window: 0.3
    rearm: 0.5
    direction: any
```

`two_cupped` ở tracker chỉ nghĩa là "hai cổ tay khép trước thân". Điều kiện "nâng lên" do `AsteroidField` kiểm từ vị trí tay (`requirePullUp`), không làm lặp ở Python. Không có tư thế một tay riêng (YAGNI).

### 3.5 `mock_performer_sender.py`

Thêm cờ `--curl-unknown`: kèm `--hands` thì gửi `curl = -1`, để thử Unity ở chế độ máy chiếu không cần camera.

## 4. Phần D – Chế độ máy chiếu Unity (`StageFlying`)

### 4.1 `ProjectorMode` (mới, `Assets/_StageCore/Cameras/ProjectorMode.cs`)

- `StageFlyingSetup` (Run all) gắn component vào scene, nối sẵn tham chiếu (`StageCoordinateMapper`, `StageCameraRig`, `PerformerMotion`, renderer avatar, `CableRig`).
- Bật khi `StageArgs.Has("-sfProjector")`. Trong Editor bật bằng `StageArgs.EditorOverride` hoặc ô `forceInEditor`.
- Khi bật, áp dụng một lần lúc khởi động:
  1. `StageCoordinateMapper` chuyển sang **ánh xạ màn** (mục 4.2).
  2. `StageCameraRig.FollowPerformerDepth = false`: camera cố định, nếu không ánh xạ phụ thuộc vào chính nó.
  3. Tắt renderer của avatar người bay và GameObject `CableRig`. Vị trí vô hình (`PerformerState`) vẫn cập nhật để VFX bám theo.
  4. `PerformerMotion` chỉ theo tracker, không dùng `MathFlightPilot`. Mất tín hiệu thì giữ vị trí cuối (quy tắc 6).
- Không bật thì không làm gì; mọi hành vi mức 1 giữ nguyên.

### 4.2 Ánh xạ màn trong `StageCoordinateMapper`

- Trường mới: `projectorMode` (bool), `projectorCamera` (Camera = `Cam_LED`), `projectorDepth` (float, mét theo trục nhìn của camera).
- `projectorDepth` = khoảng cách mặt phẳng bay (`StageCameraRig.FlightPlaneDistance`) + 0,5 m, để điểm nằm sau near plane (`z ≈ +0,3 m`, quy tắc 10).
- Khi `projectorMode`: `x, y` giới hạn `[-1,1; 1,1]`, z bỏ qua; `world = projectorCamera.ViewportToWorldPoint(new Vector3(x*0.5f+0.5f, y*0.5f+0.5f, projectorDepth))`; `NormalisedToLocal` trả `transform.InverseTransformPoint(world)`.
- `PerformerMotion` và `HandsMotion` đều gọi `NormalisedToWorld`, nên vị trí, vận tốc (`WorldVelocity`) và tương tác theo đường nhìn từ `Cam_LED` (`StageProjection.hlsl`) tự khớp, không sửa VFX.
- Zero-alloc: chỉ tính toán trên tham chiếu đã cache.

### 4.3 `curl = -1`

- `OscPerformerReceiver` chuyển nguyên giá trị.
- `HandInfo` thêm `CurlKnown` (`curl >= 0`). Khi không biết curl: không đưa giá trị vào bộ lọc curl và đặt `Curl = 0`.
- Shader global `_HandLeft/_HandRight.w`: `-1` vẫn **chỉ** nghĩa là tay không tracking. Tay đang tracking mà không biết curl thì `w = 0` (coi như xòe).
- `AsteroidField`: khi tay `!CurlKnown`, bỏ nhánh `acceptCuppedHands`, chỉ dựa vào tư thế `two_cupped` từ `GestureBus` (vẫn giữ `requirePullUp` theo vị trí tay).

### 4.4 Lưới căn chỉnh `-sfProjectorGrid`

- Chỉ dùng khi test, **không bao giờ bật khi diễn** (giống `LatencyProbe`). Chỉ có hiệu lực khi đang ở chế độ máy chiếu.
- Vẽ lên luồng LED (RT_LED):
  - dấu thập ở 4 góc `(±1, ±1)` và tâm `(0, 0)`
  - 2 chấm màu khác nhau tại vị trí tay L/R, qua đúng phép ánh xạ ở 4.2
- Dùng cho bài test chạm 5 điểm trên hình Unity, và sau này để căn máy chiếu trùng 4 miếng băng dính.
- Cách vẽ theo `LatencyProbe` (không dùng `OnGUI` trực tiếp, quy tắc 3).

### 4.5 Ngân sách

Không thêm pass render mới; ẩn avatar còn giảm tải. Đo lại một lần bằng bản Build `-sfProjector -sfPerfLog`: GPU ≤ 14 ms/khung, VRAM ≤ 3,0 GB.

## 5. Kiểm thử

### 5.1 Tự động

`test_body_engine.py` (unittest, landmark tổng hợp):
- `v`, `open`, `two_cupped`, `none` khớp đúng.
- Cùng tư thế ở S = 40 px và S = 120 px cho cùng kết quả.
- `swipe2` bắn khi một cổ tay vung 1,5 S trong 0,3 s; **không** bắn khi toàn thân (vai + cổ tay) dịch ngang cùng tốc độ.
- Debounce: tư thế giữ ít hơn `debounce_frames` khung không được tính.
- YAML lỗi: giữ luật cũ.

`test_projector_calib.py`:
- Tứ giác xiên: 4 góc → đúng `(±1, ±1)` và giao điểm hai đường chéo → `(0, 0)` (sai số < 1e-6; tâm hình học thì không về `(0, 0)` dưới phép phối cảnh, nên không dùng làm điểm kiểm).
- Từ chối: sai thứ tự, tứ giác không lồi, độ phân giải không khớp.
- Ghi rồi đọc lại `projector_calib.json` cho cùng ma trận.

Unity EditMode `ProjectorModeTests.cs`:
- `NormalisedToWorld(±1, ±1)` qua `Cam_LED.WorldToViewportPoint` → góc viewport (sai số < 0,005); `(0, 0)` → `(0,5; 0,5)`.
- Tắt `projectorMode`: kết quả giống công thức cũ (chống hồi quy mức 1).
- `CurlKnown = false` + tư thế `two_cupped` + tay nâng lên: thiên thạch bay (độ nâng `L` tăng).

### 5.2 Nghiệm thu thủ công (chưa có máy chiếu)

| # | Bài test | Đạt khi | Ai làm |
|---|---|---|---|
| 1 | Chạy khô: Unity `-sfProjector -sfProjectorGrid` + `mock_performer_sender.py --hands --curl-unknown` | Chấm tay nằm đúng dấu thập góc/tâm khi mock gửi ±1 / 0 | Agent |
| 2 | Khung băng dính 16:9, camera ở chỗ máy chiếu tương lai, cách tường 3,5–4 m; hiệu chỉnh; chạm 4 góc + tâm | Preview đọc trong ±0,1 so với giá trị đích; chấm trên hình Unity nằm trong dấu thập | Người |
| 3 | Phòng tối, khóa phơi sáng | ≥ 25 FPS | Người |
| 4 | Mỗi động tác (`v`, `open`, `two_cupped`, `swipe2`) 10 lần ở 4 m | ≥ 9/10 mỗi động tác | Người |
| 5 | Đi lại, vẫy chào tự do 60 s | Ghi số lần bắn nhầm (không chặn nghiệm thu; là đầu vào cho phần B) | Người |
| 6 | Bản Build `-sfProjector -sfPerfLog`; `latency_probe.py` | GPU ≤ 14 ms; OSC → Spout ~17 ms như mức 1 | Agent |

## 6. Tài liệu và báo cáo

- `report/L2_PHASE_1_LOG.md` (việc đã làm, kiểm thử + số đo, lỗi + cách sửa, nghiệm thu, tồn đọng); thêm mục "Mức 2" trong `report/REPORT.md`.
- `docs/SPEC.md` §5: `curl = -1`, cờ `-sfProjector`, `-sfProjectorGrid`.
- `docs/ARCHITECTURE.md`: `ProjectorMode`, ánh xạ màn, tracker thân người.
- `docs/USER_GUIDE.md`: dán khung 16:9, đặt camera, hiệu chỉnh, chỉnh `body_gestures.yaml`.
- `README.md` của `PythonTracker_CPU`: bảng file + cách chạy tracker mới.
- **[Lệch KH]** so với tài liệu mức 2: khung 16:9 thay cho 3 × 1,8 m; bỏ IMU (chỉ có webcam); `orbit` gửi dưới tên `v` để dùng binding sẵn có.

## 7. Rủi ro

| Rủi ro | Ảnh hưởng | Cách xử lý |
|---|---|---|
| Pose model 1 không đạt 25 FPS trên CPU | Trễ, hụt swipe | `--model 0`; ghi số đo vào log |
| Người ở 4 m quá nhỏ trong 640×480 | Landmark cổ tay rung, sai động tác | Thử 1280×720 nếu FPS cho phép; đặt camera để khung băng dính chiếm phần lớn ảnh |
| Phòng tối làm webcam tự tăng phơi sáng, tụt FPS | Nhòe khi vung tay | `--exposure` khóa tay + đèn rọi xiên từ cánh gà |
| Camera không đặt đúng chỗ máy chiếu sau này | Hiệu ứng lệch khỏi tay khi người đứng xa tường | Ghi rõ trong USER_GUIDE; hiệu chỉnh lại khi lắp máy chiếu |
| `swipe2` bắn nhầm khi vẫy chào | Cướp cò | Đo ở bài test 5; xử lý bằng CueDirector (phần B) |

## 8. Điều chỉnh khi lập kế hoạch và triển khai

Ghi lại các điểm khác với mục 1–7 (chi tiết trong kế hoạch, mục "Lệch so với spec"):

1. **Clamp curl ở receiver.** `OscPerformerReceiver.OnHand` từng `Mathf.Clamp01(curl)`, nên −1 bị nuốt thành 0. Đã sửa: giá trị âm giữ thành `CurlUnknown = -1`.
2. **Lực tay `AsteroidField` theo đường nhìn.** `AsteroidField.MapHand` đặt lực tay theo hộp riêng (`handBoxCenter + Normalised × handBoxExtents`), không qua `StageCoordinateMapper`. Ở chế độ máy chiếu (`useViewRayHands`), vị trí tay được chiếu dọc tia nhìn từ `Cam_LED` tới độ sâu của hộp tay.
3. **Chữ ASCII trên preview.** Font Hershey của OpenCV không vẽ được dấu tiếng Việt, nên cảnh báo là `NOT CALIBRATED - press C` thay cho "CHƯA HIỆU CHỈNH".
4. **`--max-seconds`.** Tracker có thêm cờ này để chạy thử tự động (smoke test).
5. **Mất hình camera ≥ 0,5 s:** tracker gửi untracked một lần, lặp lại mỗi giây, reset engine và tiếp tục thử đọc (thêm khi review).
6. **`projector_calib.load`:** file hỏng cấu trúc báo `ValueError` (thêm khi review).
7. **Hướng swipe** tính trên ánh xạ không kẹp ±1,5; vị trí gửi đi vẫn kẹp.
8. **Độ sâu ánh xạ** dùng `StageCameraRig.RestingFlightPlaneDistance()` (mặt phẳng bay ở `planeZ`) + `max(0,5; backGap + 0,05)` m, thay cho `FlightPlaneDistance` lúc chạy (giá trị này đổi theo `followPerformerDepth`). Scene hiện tại: 13,50 m.
9. **Chạy khô trong Editor:** project bật domain reload khi vào Play, nên `StageArgs.EditorOverride` đặt trước Play bị xóa. Dùng ô `forceInEditor` trên `ProjectorMode`. Bản Build không bị ảnh hưởng.
