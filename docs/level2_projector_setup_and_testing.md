# Kế hoạch Demo Level 2: Người diễn đứng trực tiếp trước màn chiếu & Quy trình Test

Tài liệu hướng dẫn nâng cấp từ **Level 1 (điều khiển bàn tay cận cảnh trước webcam)** lên **Demo Level 2 (người diễn đứng trực tiếp trước màn chiếu, tương tác 1:1 với hình ảnh chiếu sau lưng, kết hợp cảm biến nếu cần)**.

---

## 1. Khác biệt cốt lõi khi chuyển lên Level 2 (Đứng trước màn chiếu)

Ở khoảng cách đứng trước màn chiếu (`3m – 5m` so với camera) trong phòng tối:
- **Bàn tay quá nhỏ trên khung hình webcam:** [`tracker_mediapipe_hand.py`](../tracker_mediapipe_hand.py) không thể đo ổn định đốt ngón tay (`curl`, chữ `V`, `two_together`) và dễ bị nhòe (motion blur) khi vung tay nhanh.
- **Tương tác không gian thật 1:1:** Khi người diễn đưa tay tới đâu trên tường, hiệu ứng (đàn cá, thiên thạch) trên màn chiếu phải khớp đúng vị trí thật đó, không bị lệch góc hay ngược chiều Trái - Phải.
- **Ánh sáng máy chiếu gây nhiễu ngược vào camera:** Các vệt sáng VFX chiếu lên tường và người diễn có thể làm webcam RGB nhận nhầm hiệu ứng là người/tay.

---

## 2. Sơ đồ bố trí Phần cứng (Máy chiếu + Camera + Cảm biến)

### 2.1. Vị trí đặt Máy chiếu (Tránh bóng đen đè hình chiếu)
- **Treo cao chiếu chúc xuống** (trên kệ/trần cao `> 2m`, chỉnh vuông hình Keystone/Corner Pin) hoặc dùng **máy chiếu cự ly gần (Short-throw)**.
- Tránh đặt máy chiếu thấp ngang tầm ngực chiếu thẳng vì bóng đen của người diễn sẽ in to lên chính giữa màn chiếu và làm chói mắt người diễn.
- **Cài đặt máy chiếu:** Luôn bật **Game Mode / Fast Mode / Low Latency** (giảm độ trễ xử lý hình từ `~100ms` xuống `< 40ms`). Xuất hình từ Unity Fullscreen ra màn phụ hoặc qua luồng Spout `StageFlying_LED` (OBS / MadMapper / Resolume).

### 2.2. Camera & Giải pháp chống nhiễu ánh sáng máy chiếu
Đặt camera cùng phía khán giả/máy chiếu, nhìn bao trọn khung màn chiếu. Có 3 mức cấu hình:

| Mức | Cấu hình | Ưu / Nhược điểm |
| :--- | :--- | :--- |
| **Mức 1 (0đ - Test nhanh)** | Webcam RGB sẵn có + 1–2 đèn LED rọi xiên từ hai bên cánh gà vào người diễn (tránh rọi vào màn chiếu) + khóa cứng Manual Exposure | Dễ thử ngay; cần giữ nền VFX quanh người dịu sáng (Dark Vignette/Mask trong Unity) để tránh lóa camera. |
| **Mức 2 (Khuyên dùng, tiết kiệm)** | Camera USB bỏ lọc hồng ngoại (NoIR) + Kính lọc **IR-Pass 850nm** + Đèn pha hồng ngoại **IR 850nm** rọi vào người | Mắt người không thấy tia IR; màn chiếu máy chiếu biến mất 100% trên hình camera (đen tuyền), người diễn sáng rõ nét tuyệt đối. |
| **Mức 3 (Chuyên nghiệp)** | Camera độ sâu (**Kinect v2 / Azure / Orbbec / RealSense**) | Cắt ngưỡng chiều sâu `depth < khoảng_cách_tường - 20cm` → loại bỏ mặt tường chiếu 100% và đo được tọa độ `Z` thật khi tiến/lùi. |

### 2.3. Khi nào cần thêm Cảm biến đeo tay?
- Khi đứng cách camera `3m – 5m` trong phòng tối, nếu muốn bắt **cú vung tay cực nhạy (`< 10ms`)** hoặc động tác xoay/lắc cổ tay mà không sợ khuất bóng người hay nhòe khung hình:
  - Dùng **1–2 vòng đeo cổ tay nhỏ gọn (ESP32 + IMU MPU6050 / BNO085)** gửi thẳng gói OSC qua Wi-Fi UDP vào cổng `9000`.
  - **Phân vai:** Camera lấy tọa độ vị trí `(x, y)` của người & 2 tay trên màn chiếu; vòng IMU đeo cổ tay bắt chính xác thời điểm phát lực vung tay (`accel_peak > 2.2g`) hoặc góc xoay cổ tay.

---

## 3. Ba nâng cấp Phần mềm cần thực hiện trên Repo

Giữ nguyên hợp đồng OSC trong [`stage_osc.py`](../stage_osc.py) để **không phải sửa lại phía Unity**, và xây dựng script mới (ví dụ `tracker_stage_projector.py` nâng cấp từ [`tracker_mediapipe_lite.py`](../tracker_mediapipe_lite.py)):

1. **Căn chỉnh 4 góc màn chiếu (4-Point Homography Calibration):**
   - Cho phép click chuột chọn **4 góc vùng sáng màn chiếu** ngay trên cửa sổ preview của camera (lưu vào `projector_calib.json`).
   - Dùng `cv2.getPerspectiveTransform` ánh xạ tọa độ pixel `(u, v)` của camera sang đúng khung `[-1, 1]` của Unity.
   - **Khóa đúng chiều Trái - Phải:** Khi camera nhìn từ phía khán giả vào màn chiếu, không lật gương kiểu selfie (tương đương `--no-mirror`); phép biến đổi Homography 4 góc (Trái-Trên, Phải-Trên, Phải-Dưới, Trái-Dưới) sẽ tự động đảm bảo người bước sang phải thì hiệu ứng bám đúng sang phải.

2. **Chuyển từ "Đo ngón tay" sang "Đo khung người + 2 Cánh tay" (Body & Arm Gestures):**
   - Xuất đồng thời từ MediaPipe Pose:
     - Tâm ngực/vai → `/stage/performer/pos`
     - Cổ tay trái & phải → `/stage/hand/left` và `/stage/hand/right`
   - Chuyển sang bộ động tác hình thể sân khấu lớn (khán giả dễ thấy, camera ở xa 4–5m bắt ổn định):
     - **`two_cupped` (nâng thiên thạch):** Hai cổ tay khép gần nhau trước ngực/bụng rồi nâng dần lên cao.
     - **`swipe2` (đàn cá phóng theo hướng chỉ):** Vung nhanh cả cánh tay ngang qua người (tính vận tốc cổ tay chuẩn hóa theo bề rộng vai, hoặc nhận xung từ IMU đeo tay).
     - **`open` / `orbit`:** Dang rộng hai cánh tay sang hai bên hoặc giơ cao hai tay chữ V qua đầu.

3. **Bộ điều khiển Kịch bản Demo (`cue_director.py`):**
   - Chạy nhạc nền ~60–90 giây đồng bộ `/show/timecode`.
   - Khóa vùng rìa màn chiếu (`|x| > 0.85` — Mute Zone khi người diễn bước ra/vào cánh gà).
   - Áp dụng cửa sổ kích hoạt (`ARMED` / `FALLBACK`) theo [`sensor_fusion_and_cue_timing.md`](./sensor_fusion_and_cue_timing.md) + phím tắt bàn phím (`1, 2, 3, Space`) để kích hoạt tay dự phòng khi demo.

---

## 4. Quy trình Test 4 Bước TRƯỚC KHI chiếu thật lên máy chiếu

Thực hiện tuần tự từng bước để cô lập lỗi nhanh nhất trước khi lắp máy chiếu:

### Bước 1: Test "Khô" Kịch bản & Nhạc trên bàn (0% Camera, 0% Máy chiếu)
- Chạy [`mock_timecode_sender.py`](../mock_timecode_sender.py) + [`mock_performer_sender.py`](../mock_performer_sender.py) với Unity.
- **Tiêu chí đạt:**
  - Hiệu ứng mở/khóa đúng giây theo bài nhạc.
  - Gửi thử event ngoài khung giờ → hệ thống chặn hoàn toàn (không cướp cò).
  - Tắt gửi event ở đoạn cao trào → hệ thống Fallback tự động kích hoạt đúng nhịp nhạc.

### Bước 2: Test "Khung Băng Dính 5 Điểm" & Phòng tối (Có Camera, Chưa cần Máy chiếu)
1. Dán **4 miếng băng dính** lên tường đánh dấu 4 góc màn chiếu dự kiến (ví dụ rộng `3m` x cao `1.8m`, mép dưới cách sàn `40cm`).
2. Đặt camera cách tường đúng cự ly thật (`3.5m – 4m`), click chuột chọn 4 miếng băng dính trên cửa sổ preview để lưu Calibration.
3. **Bài test chạm 5 điểm (Touch Test):**
   - Người diễn bước tới đặt tay lên từng miếng băng dính ở 4 góc và điểm chính giữa tường.
   - Kiểm tra trên màn hình Unity: tọa độ tay phải khớp tương ứng `(-1, +1)`, `(+1, +1)`, `(+1, -1)`, `(-1, -1)` và `(0, 0)`, đúng chiều Trái - Phải.
4. **Bài test tốc độ & FPS trong phòng tối:**
   - Tắt đèn phòng tối giống lúc chiếu máy chiếu.
   - Kiểm tra FPS camera in ra terminal: phải giữ được **`>= 25–30 fps`** (nếu tụt xuống `10–15 fps` do Auto-Exposure thì phải khóa Manual Exposure ngay, tương tự tham số `--exposure` trong [`tracker_aruco_6dof.py`](../tracker_aruco_6dof.py#L74)).
   - Thực hiện 10 cú vung tay theo nhạc ở khoảng cách 4m: đạt tỷ lệ ăn `>= 9/10` và đi lại bình thường không nổ nhầm. (Nếu vung nhanh bị hụt do camera tối → bổ sung vòng IMU ESP32 đeo cổ tay).

### Bước 3: Đo Độ trễ hệ thống (Latency Check)
- Chạy [`latency_probe.py`](../latency_probe.py) cùng Unity (`-sfLatencyProbe`) để kiểm tra độ trễ `OSC -> Unity -> Spout` giữ ở mức `< 40–50ms`.
- Đảm bảo tổng độ trễ toàn trình (*Camera + Tracker + Unity + Máy chiếu*) dưới `120–150ms` để chuyển động hình chiếu bám sát tay người diễn.

### Bước 4: Test "Nhiễu ánh sáng ngược" ngay khi bật Máy chiếu
1. Đặt máy chiếu chiếu khớp vào đúng 4 miếng băng dính đã dán ở Bước 2 (lúc này tọa độ đã khớp sẵn 1:1 ngay lập tức).
2. Chiếu cảnh VFX sáng và chớp mạnh nhất của Unity lên tường **khi chưa có người đứng vào**:
   - Nhìn cửa sổ preview của tracker: đảm bảo camera **không bắt nhầm bóng ma** (`tracked` phải bằng `0`).
3. Cho người diễn (mặc đúng màu trang phục biểu diễn) bước vào vùng chiếu sáng:
   - Kiểm tra khi đàn cá / thiên thạch sáng chói bay ngang qua người, khung xương tracking không bị giật tung hay rớt `tracked 0`.
   - Nếu webcam RGB bị lóa bởi hình chiếu: giảm độ sáng vùng chiếu đè trực tiếp lên thân người (thêm lớp *Soft Body Mask / Dark Aura* theo tọa độ người trong Unity) hoặc chuyển sang đèn IR + lọc IR (Mức 2).
