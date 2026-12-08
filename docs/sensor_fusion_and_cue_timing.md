# Thiết kế kích hoạt đúng thời gian & thời điểm (Sensor Fusion + Cue Control)

Tài liệu ghi chú kiến trúc nâng cấp từ **Level 1 (Reactive 1-1)** lên hệ thống **Live Show Control** khi kết hợp thêm cảm biến vật lý và chạy trình diễn thực tế.

## Vấn đề của Level 1 khi lên sân khấu thật
Ở Level 1, hệ thống phản ứng 1-1: cứ khớp luật trong [`gestures.yaml`](../gestures.yaml) là bắn `/stage/event` hoặc đổi `/stage/pose` ngay. Khi trình diễn sẽ gặp 3 lỗi chính:
1. **Cướp cò (False Positive):** Diễn viên chỉnh dây cáp bay, lấy đà, vẫy chào khán giả hoặc ánh sáng chớp làm cảm biến/camera tưởng nhầm là động tác kích hoạt.
2. **Trượt cue (False Negative):** Đúng đoạn nhạc cao trào nhưng camera bị khói che / cảm biến hụt ngưỡng → hiệu ứng không nổ.
3. **Lệch nhịp & sai bối cảnh:** Cùng một cú vung tay nhưng nổ sớm trước phách nhạc, hoặc ở các cảnh khác nhau cần hiệu ứng khác nhau.

Giải pháp là tách hệ thống thành **2 tầng độc lập**:
- **Tầng Cảm nhận (Sensors/Trackers):** Chỉ đo và gửi dữ liệu thô qua OSC.
- **Tầng Đạo diễn Kịch bản (Cue Gatekeeper / Show Brain):** Quyết định *khi nào*, *ở đâu*, và *cảm biến nào* được phép kích hoạt hiệu ứng.

---

## 1. Cơ chế "Cửa sổ kích hoạt" theo Timecode (Arming Window + Fallback)
Hệ thống đã có sẵn hợp đồng `/show/timecode` trong [`stage_osc.py`](../stage_osc.py#L65) và [`mock_timecode_sender.py`](../mock_timecode_sender.py). Khi diễn thật, timecode lấy từ phần mềm phát nhạc/ánh sáng (QLab, Ableton, Reaper, bàn MA3).

Mỗi hiệu ứng (Cue) đi qua **4 trạng thái**:
- **`LOCKED` (Khóa hoàn toàn):** Ngoài phân cảnh quy định, mọi tín hiệu cảm biến đều bị phớt lờ 100%.
- **`ARMED` (Mở cửa sổ chờ — ví dụ `01:14.0` → `01:16.5`):** Trước điểm nổ nhạc ~1–2 giây, hệ thống mới mở khóa chờ tín hiệu.
- **`ONE-SHOT LATCH` (Chốt 1 lần):** Ngay khi kích hoạt thành công trong cửa sổ, Cue chuyển sang `FIRED/DONE` và khóa lại để tránh nổ lặp.
- **`FALLBACK / AUTO-FIRE` (Bảo hiểm chống trượt cue):** Nếu đến cuối cửa sổ mà cảm biến mất kết nối hoặc diễn viên làm động tác chưa tới ngưỡng, hệ thống tự động kích hoạt với hướng mặc định.

### Mẹo tối ưu nhịp & ngưỡng:
- **Beat Quantize (Bắt nhịp):** Giữ sự kiện lại vài trăm ms nếu cần để khớp đúng phách nhạc mạnh gần nhất (đồng bộ VFX + đèn Art-Net).
- **Threshold Decay (Hạ ngưỡng dần):** Đầu cửa sổ đòi độ khớp cao (tránh nổ sớm), càng sát cuối cửa sổ hạ dần ngưỡng để dễ bắt tín hiệu.

---

## 2. Ràng buộc Không gian Sân khấu (3D Spatial Gating)
Với đặc thù **bay sân khấu (Stage Flying)**, "đúng thời điểm" luôn đi kèm **"đúng vị trí"** theo tọa độ chuẩn hóa `[-1, 1]`:
- **Mute Zone:** Cánh gà (`|x| > 0.8`) hoặc sát mặt sàn (`y < -0.7`) → tự động tắt mọi event.
- **Active Zone:** Ví dụ động tác `two_cupped` nâng thiên thạch chỉ hợp lệ khi người bay đang ở vùng trung tâm trên cao (`y > 0.2`).

---

## 3. Chiến lược kết hợp Đa Cảm Biến (Sensor Fusion)
Phân vai đúng thế mạnh của từng loại cảm biến thay vì để tất cả làm chung một việc:

| Loại cảm biến | Vai trò chính trong Fusion |
| :--- | :--- |
| **Camera IR / UWB / OptiTrack** | Lấy **vị trí không gian `(x, y, z)`** tổng thể trên sân khấu. |
| **IMU 9-trục đeo cổ tay / Găng tay Flex** *(ESP32 gửi OSC qua Wi-Fi UDP 100–200Hz)* | Bắt **thời điểm phát lực (Onset Timing)** với độ trễ `< 10ms` và đo độ nắm `curl` chính xác bất chấp tối/khói. |
| **Encoder / Load-cell tời bay (Winch)** | Biết độ cao thật và khoảnh khắc **nhấc chân khỏi sàn (liftoff)** hoặc **rơi/đáp**. |

### Cách kết hợp điều kiện:
- **Tách "Ý đồ" và "Khoảnh khắc nổ":** Camera hoặc găng tay Flex xác nhận tư thế nạp (`pose == two_together`), còn **IMU gia tốc kế** bắt mili-giây cổ tay giật mạnh (`accel_peak > 2.5g`) để bắn event ngay lập tức mà không phải đợi camera xử lý đủ chuỗi frame như `SwipeDetector` trong [`gesture_engine.py`](../gesture_engine.py#L201-L241).
- **Chống nhiễu chéo:** Nếu encoder tời bay đang kéo giật mạnh, trừ gia tốc thân người ra khỏi gia tốc cổ tay để không kích hoạt nhầm.

---

## 4. Chế độ Đạo diễn / Kỹ thuật viên can thiệp (Operator Override)
Hỗ trợ 3 mode cho kỹ thuật viên trực show:
1. **Timecode Auto:** Mở/đóng cửa sổ cảm biến tự động theo nhạc.
2. **Manual Arm:** Kỹ thuật viên bấm phím **"ARM CUE"** cho các đoạn diễn tự do không có nhạc nền cố định.
3. **Manual Fire (Nút cứu hộ):** Phím bấm (MIDI Pad / StreamDeck / UI) bắn thẳng hiệu ứng nếu cảm biến gặp sự cố giữa show.

---

## 5. Hướng nâng cấp trên kiến trúc code hiện tại
Không nhồi logic kịch bản/thời gian vào [`tracker_mediapipe_hand.py`](../tracker_mediapipe_hand.py) hay code đọc cảm biến. Giữ các tracker/sensor chỉ gửi dữ liệu thô qua OSC, và thêm một lớp **`CueDirector`** (Python đứng giữa nhận OSC rồi lọc gửi sang Unity, hoặc viết bằng C# kết hợp **Unity Timeline**).

Ví dụ cấu trúc file kịch bản `show_cues.yaml` tách riêng khỏi [`gestures.yaml`](../gestures.yaml):

```yaml
cues:
  - id: scene1_fish_scatter
    window: [18.0, 21.0]          # chỉ nhận từ giây 18.0 đến 21.0 của /show/timecode
    zone: {y: [-0.2, 1.0]}        # diễn viên phải đang bay trên không
    require:
      pose: two_together          # từ camera hoặc găng tay flex
      trigger_any:
        - osc_event: swipe2       # camera thấy vuốt
        - imu_wrist_g: 2.4        # HOẶC IMU cổ tay bắt được cú vung > 2.4g
    quantize_beat_sec: 0.5        # khớp vào phách nhạc 120 BPM gần nhất
    fallback:
      auto_fire_at: 21.0          # hết giờ chưa nhận được thì tự bắn
      default_dir: [1.0, 0.2, 0.0]
    unity_action: "/stage/cue/fish_scatter"
```
