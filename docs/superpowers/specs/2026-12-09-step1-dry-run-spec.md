# Spec Thiết kế & Kiểm thử Bước 1: Test "Khô" Kịch bản 60s trên bàn (CueDirector & Dry-Run Harness)

- **Ngày:** 2026-12-09
- **Phạm vi:** Bước 1 trong lộ trình nâng cấp Demo Level 2 (`0% Camera, 0% Máy chiếu`) — xây dựng tầng kiểm soát kịch bản theo thời gian (`CueDirector`) và bộ công cụ kiểm thử tự động + trực quan cùng scene Unity `TL_Show_60s`.

---

## 1. Mục đích & Lý do (Intent & Why)

Trước khi đưa hệ thống ra không gian vật lý (camera đặt xa 3–5m, phòng tối, máy chiếu, vòng cảm biến IMU), hệ thống phải chứng minh được trên bàn làm việc rằng **kịch bản tương tác 60 giây hoạt động đúng tuyệt đối về mặt thời gian và logic sân khấu**:
1. **Chống cướp cò (Anti-False-Positive):** Mọi cử chỉ hoặc nhiễu cảm biến xuất hiện ngoài cửa sổ cho phép hoặc khi diễn viên đang đứng ở rìa cánh gà đều bị chặn 100%.
2. **Tương tác đúng thời điểm (Windowed Live Trigger):** Khi cửa sổ Cue mở theo nhạc, tín hiệu hợp lệ được chuyển tiếp sang Unity ngay lập tức (`< 2 ms` xử lý nội bộ).
3. **Bảo hiểm chống chết sân khấu (Fallback Auto-Fire):** Nếu hết cửa sổ chờ mà cảm biến mất sóng hoặc người diễn hụt động tác, hệ thống tự động phát tín hiệu mặc định để hiệu ứng cao trào vẫn nổ khớp nhạc.

---

## 2. Mục tiêu, Phi mục tiêu & Điều cấm kỵ (Goals, Non-Goals, Anti-Goals)

### Goals (Mục tiêu cần đạt ở Bước 1)
- Điều phối trọn vẹn bài diễn 60 giây khớp với Timeline `TL_Show_60s.playable` đang có sẵn của Unity (`00:00–00:20 Space`, `00:20–00:25 Portal`, `00:25–01:00 Ocean`).
- Không cần sửa bất kỳ dòng code C# nào bên phía Unity (`OscPerformerReceiver.cs`, `ShowTimecodeSync.cs`, `ShowSceneState.cs` giữ nguyên 100%).
- Cấu hình toàn bộ mốc giây, vùng không gian, động tác chấp nhận và Fallback trong file dữ liệu `show_cues.yaml` (hỗ trợ hot-reload khi lưu file, giống [`gestures.yaml`](../gestures.yaml)).
- Có cả **bộ test tự động không cần mở Unity** (chạy xong trong vài giây, báo Pass/Fail từng tình huống biên) và **bộ kịch bản chạy thật 60 giây cùng Unity** (nghe nhạc, nhìn VFX, có phím bấm tay cho kỹ thuật viên).

### Non-Goals (Chưa làm ở Bước 1)
- Chưa xử lý camera, căn góc máy chiếu 4 điểm (Homography) hay phần cứng ESP32 IMU (thuộc Bước 2–4).
- Chưa làm giao diện đồ họa (GUI) phức tạp cho người điều khiển — giao diện dòng lệnh (CLI HUD) cập nhật theo thời gian thực + phím tắt bàn phím là đủ và ổn định nhất.
- Chưa làm Beat Quantize theo BPM động; ở Bước 1 các mốc cửa sổ và Fallback bám trực tiếp theo giây của `/show/timecode`.

### Anti-Goals (Những điều tuyệt đối tránh)
- **Không làm giật hoặc tua ngược Timeline Unity ở cuối giây 60:** Do `ShowTimecodeSync.cs` bên Unity tính `target = Repeat(tc + age, 60s)`, việc gửi `tc >= 59.9` khi kết thúc bài diễn 1 lượt sẽ khiến `tc + age` chạm `60.0` và làm Unity nhảy ngược về giây `00:00` (cảnh Space).
- **Không làm "đơ" chuyển động bay của nhân vật khi khóa Cue:** Khi một Cue ở trạng thái `LOCKED`, chỉ có `/stage/pose` và `/stage/event` bị kiểm duyệt; tọa độ vị trí (`/stage/performer/pos`, `/stage/performer/pose6d`, `/stage/performer/tracked`, `/stage/hand/*`) phải luôn đi qua mượt mà ở 60Hz.
- **Không để Fallback bắn đè lên tương tác thật:** Nếu người diễn đã kích hoạt thành công trong cửa sổ chờ, mốc Fallback của Cue đó phải tự động hủy.

---

## 3. Ràng buộc hệ thống hiện có (Constraints)

1. **Hợp đồng OSC phía Unity (`127.0.0.1:9000` — [`stage_osc.py`](../stage_osc.py)):**
   - `/show/timecode` (`[float seconds, str "HH:MM:SS:FF"]`): `OscPerformerReceiver.cs` đọc phần tử `float` đầu tiên.
   - `/stage/pose` (`str name`): **Trạng thái liên tục** (`"open"`, `"fist"`, `"v"`, `"two_cupped"`, `"none"`). Cần gửi khi thay đổi và lặp lại định kỳ mỗi `1.0s` (keep-alive) để Unity không tự hủy về `"none"`.
   - `/stage/event` (`[str name, float dx, float dy, float dz]`): **Sự kiện xung một lần** (ví dụ `"swipe2"`), vector hướng chuẩn hóa độ dài bằng `1.0` (hoặc `0, 0, 0`).
2. **Thiết lập bắt buộc trên Unity khi chạy Bước 1:**
   - Trong scene `Main_StageFlying_PoC_HDRP.unity`, `OceanPlungeController.cs` mặc định bật `interactiveMode = true` (`Free Plunge`) làm tạm dừng `PlayableDirector`. Khi test Bước 1, người vận hành mở **Live Control Panel (`F2`)** chuyển sang:
     - **`Mode: Timeline 60s`**
     - **`Clock: OscTimecode`** (để khi đồng hồ dừng gửi ở cuối bài, Unity tự `Pause()` sau `0.5s` thay vì tự chạy sang vòng lặp mới như chế độ `Auto`).
3. **Môi trường Python:** Chỉ dùng thư viện chuẩn của Python + `python-osc` và `PyYAML` đã có sẵn trong [`requirements.txt`](../requirements.txt) (trên Windows dùng module chuẩn `msvcrt` để đọc phím bấm không chặn luồng).

---

## 4. Các phương án kiến trúc & Lựa chọn (Approaches)

| Phương án | Mô tả | Đánh đổi | Quyết định |
| :--- | :--- | :--- | :--- |
| **A. Python OSC Gatekeeper Proxy (`:9001 → CueDirector → :9000`)** | Nguồn phát (Mock / Tracker / IMU) gửi OSC thô vào cổng `9001`. `cue_director.py` phát `/show/timecode` + lọc `/stage/pose`, `/stage/event` theo `show_cues.yaml` rồi chuyển tiếp sang Unity ở cổng `9000`. | Thêm 1 bước chuyển UDP nội bộ (`~0.2 ms` độ trễ, không đáng kể). Đổi lại: **0% sửa code Unity**, tái sử dụng nguyên vẹn cho cả Mock, Camera lẫn ESP32 về sau, dễ viết unit test độc lập. | **CHỌN** *(Quyết định kiến trúc)* |
| **B. Viết bộ lọc Cue bằng C# trong Unity** | Đọc trực tiếp `PlayableDirector.time` trong C# để chặn callback của `OscPerformerReceiver`. | Không tốn thêm cổng UDP, nhưng phải sửa & build lại project Unity mỗi khi nâng cấp luật kết hợp cảm biến; không thể test tự động bằng script Python độc lập khi không mở Unity. | Loại |
| **C. Nhúng logic thời gian thẳng vào `mock_performer_sender.py` và các `tracker_*.py`** | Mỗi tracker tự đọc `show_cues.yaml` và tự chặn gói trước khi gửi sang `9000`. | Gây trùng lặp code ở mọi tracker, không thể gộp tín hiệu đa cảm biến (Camera + IMU) tại một đầu mối duy nhất. | Loại |

---

## 5. Thiết kế chi tiết Hệ thống (`CueDirector` & Kịch bản 60s)

### 5.1. Sơ đồ luồng dữ liệu & Cổng mạng

```text
[ Nguồn phát OSC thô ]                           [ Tầng Đạo diễn ]                     [ Hiển thị & Nhạc ]
- dry_run_rehearsal.py    ──(UDP 127.0.0.1:9001)──► cue_director.py ──(UDP 127.0.0.1:9000)──► Unity (TL_Show_60s)
- mock_performer_sender.py                          ▲           ▲
- (Sau này: Camera / IMU)                           │           │
                                           show_cues.yaml   Phím tắt kỹ thuật viên
                                                            (Space, R, O, 1..9)
```

> **Quyết định thiết kế (Builder Call):** Giữ mặc định của [`stage_osc.py`](../stage_osc.py) là cổng `9000` để tương thích ngược với Level 1. Khi chạy qua `CueDirector`, nguồn phát chỉ cần truyền tham số `--port 9001` (đã có sẵn trên mọi script hiện tại), còn `cue_director.py` lắng nghe `--listen-port 9001` và xuất ra `--unity-port 9000`.

### 5.2. Máy trạng thái (State Machine) cho 2 kiểu Cue

Hệ thống tách lõi xử lý logic thành class `CueEngine` thuần túy (nhận đầu vào là thời gian `t` và các gói tin, trả ra danh sách lệnh đầu ra — không phụ thuộc socket thật để test tự động tức thì) và lớp vỏ I/O `cue_director.py`.

#### A. Luồng dữ liệu vị trí & Vùng không gian (`Spatial Gating`)
- Mọi gói `/stage/performer/pos`, `/stage/performer/pose6d`, `/stage/performer/tracked`, `/stage/hand/left`, `/stage/hand/right` đến cổng `9001` đều được chuyển tiếp ngay lập tức sang `9000`.
- `CueEngine` ghi nhớ trạng thái mới nhất: `performer_tracked` (`bool`) và `performer_pos` (`(x, y, z)` từ `pos` hoặc 3 số đầu của `pose6d`).
- Một tín hiệu *live* từ cổng `9001` chỉ được coi là hợp lệ về mặt không gian khi:
  1. `performer_tracked == True` (trừ khi cấu hình `require_tracked: false`).
  2. `performer_pos` nằm trong `global_safe_zone` (mặc định `x: [-0.85, 0.85], y: [-0.85, 1.0], z: [-1.0, 1.0]` — khóa 2 rìa cánh gà và sát sàn).
  3. `performer_pos` nằm trong `zone` riêng của Cue đó (nếu Cue có khai báo `zone`).
- **Lưu ý quan trọng:** Cơ chế **Fallback** và **Phím bấm tay (Manual Override)** bỏ qua kiểm tra `tracked` và `zone` (để cứu hộ ngay cả khi camera mất dấu người diễn).

#### B. Máy trạng thái cho `PoseCue` (Điều khiển `/stage/pose` liên tục)
Dùng cho các hiệu ứng giữ trạng thái như `two_cupped` (thiên thạch bay lơ lửng) hoặc `fist` / `v` (đàn cá tụ lại / xoay vòng).
- Cấu hình chính: `arm_window: [t_arm, t_fallback]`, `hold_until: t_end`, `accept_poses: [...]`, `hold_mode: latch | live` (mặc định `latch`), `fallback_pose: <name | null>`.
- Khi không có `PoseCue` nào đang ở trạng thái `ACTIVE`: đầu ra `/stage/pose` luôn bị khóa ở `settings.default_pose` (mặc định `"open"`). Mọi gói `/stage/pose` khác gửi tới cổng `9001` đều bị chặn (`BLOCKED`) và không lọt sang Unity.
- Trạng thái theo thời gian `t`:
  1. **`LOCKED` (`t < t_arm`):** Chặn mọi pose thuộc cue này.
  2. **`ARMED` (`t_arm <= t < t_fallback`):** Chờ gói `/stage/pose` thuộc `accept_poses` và thỏa vùng không gian. Ngay khi khớp → chuyển sang **`ACTIVE`** (`source = "live"`, `active_pose = incoming_pose`), xuất `/stage/pose <active_pose>` sang Unity.
  3. **`FALLBACK CHECK` (`t >= t_fallback` và `t < t_end`):** Nếu vẫn đang `ARMED` (chưa kích hoạt được) và `fallback_pose` khác `null` → chuyển sang **`ACTIVE`** (`source = "fallback"`, `active_pose = fallback_pose`), xuất `/stage/pose <fallback_pose>` sang Unity. (Nếu `fallback_pose: null` mà tới `t >= t_fallback` chưa kích hoạt thì Cue vẫn mở chờ live cho tới `t_end`).
  4. **Trong khi `ACTIVE` (`t < t_end`):**
     - Nếu `hold_mode == "latch"` (mặc định cho Demo Level 2): Giữ chắc chắn `active_pose` cho tới `t_end` (nhưng nếu người diễn đổi sang một pose hợp lệ khác cũng nằm trong `accept_poses` — ví dụ đổi từ `fist` sang `v` trong cùng Cue cá — thì cập nhật sang pose mới đó).
     - Nếu `source == "fallback"` mà sau đó người diễn thực hiện được một pose hợp lệ trong `accept_poses`, cho phép chuyển mượt sang pose thật của người diễn.
  5. **`DONE` (`t >= t_end`):** Kết thúc Cue, trả đầu ra `/stage/pose` về `settings.default_pose` (`"open"`).

*(Quy tắc không chồng lấn: Trong `show_cues.yaml`, các `PoseCue` không được khai báo khoảng `[t_arm, hold_until]` giao nhau — bộ nạp YAML sẽ kiểm tra và báo lỗi ngay nếu cấu hình chồng lấn).*

#### C. Máy trạng thái cho `EventCue` (Điều khiển `/stage/event` một lần / có giãn cách)
Dùng cho các sự kiện xung như `swipe2` (phóng đàn cá theo hướng vung tay).
- Cấu hình chính: `window: [t_start, t_end]`, `accept_events: [...]`, `cooldown_sec` (mặc định `2.5`), `max_fires` (mặc định `3`), `fallback: {at: t_fb, event: <name>, dir: [dx, dy, dz]}`.
- Ngoài mọi `EventCue` đang mở: Mọi gói `/stage/event` từ cổng `9001` đều bị chặn (`BLOCKED: outside_window`).
- Trong khoảng `t_start <= t < t_end` (`ARMED`):
  - Khi nhận gói `/stage/event <name> dx dy dz` khớp `accept_events` và thỏa vùng không gian:
    - Nếu `fire_count >= max_fires` → chặn (`BLOCKED: max_fires`).
    - Nếu `t - last_fire_time < cooldown_sec` → chặn (`BLOCKED: cooldown`).
    - Ngược lại → cho phép phát `/stage/event` sang Unity, tăng `fire_count += 1`, lưu `last_fire_time = t`.
  - **Kiểm tra Fallback:** Khi `t >= fallback.at` (với `t_start <= fallback.at <= t_end`) mà `fire_count == 0` và chưa bắn fallback → tự động bắn 1 gói `/stage/event <fallback.event> dx dy dz` sang Unity (`source = "fallback"`), đánh dấu `fire_count += 1`, `last_fire_time = t`.
- Khi `t >= t_end`: Chuyển sang `DONE`, khóa lại.

#### D. Đồng hồ Timecode & Kết thúc êm ở giây 60
- `cue_director.py` có 2 chế độ đồng hồ (`--clock internal | external`, mặc định `internal`):
  - `internal`: Tự đếm giờ bằng `time.perf_counter()`, gửi `/show/timecode` sang Unity ở tốc độ `30 Hz` (cùng định dạng `StageOscSender.timecode(t, fps=30)`).
  - `external`: Nhận `/show/timecode` từ cổng `9001` (ví dụ từ `mock_timecode_sender.py` hoặc QLab), cập nhật `t` và chuyển tiếp sang Unity `9000`.
- **Xử lý biên kết thúc 60s (Chống lỗi `Repeat(tc + age, 60s)` của Unity):**
  - Ở chế độ chạy 1 lượt (`--once`, mặc định khi demo/test): Đồng hồ dừng lại tại **`stop_at_sec: 59.75`** (đảm bảo kể cả cộng `age <= 0.20s` bên `ShowTimecodeSync.cs`, `target = 59.95s < 60.0s`, tuyệt đối không bị wrap về `0.0s`). Tại thời điểm dừng: phát `/stage/pose "open"`, gửi gói timecode cuối `59.75`, rồi ngừng gửi `/show/timecode` để Unity (ở chế độ `Clock: OscTimecode`) tự `Pause()` êm ở khung hình cuối cùng của Ocean!
  - Ở chế độ lặp (`--loop`): Khi `t` vượt `60.0s` quay về `0.0s` (hoặc khi nguồn `external` nhảy lùi thời gian quá `1.0s`), `CueEngine.reset()` tự động đặt lại toàn bộ Cue về `LOCKED` cho vòng mới.
- **Keep-alive:** Mỗi `1.0s`, `cue_director.py` gửi lại trạng thái `/stage/pose` hiện hành sang Unity (khớp hành vi `StageOscSender.keep_alive()`).

#### E. Phím tắt Kỹ thuật viên (Operator Override trên cửa sổ terminal `cue_director.py`)
- `Space`: Tạm dừng / Tiếp tục đồng hồ `internal` (khi tạm dừng thì ngừng gửi `/show/timecode` để Unity `OscTimecode` tự Pause theo; bấm lại tiếp tục chạy từ giây đang dừng).
- `R`: Tua về `0.0s` và reset toàn bộ Cue về `LOCKED`.
- `1` .. `9`: Cưỡng bức kích hoạt Cue số `1..9` theo thứ tự trong `show_cues.yaml` (`PoseCue` sẽ bật ngay `fallback_pose` hoặc phần tử đầu của `accept_poses` giữ trong tối thiểu `5.0s` hoặc tới `hold_until`; `EventCue` sẽ bắn ngay gói `fallback` của nó), bỏ qua kiểm tra khung giờ, cooldown và vùng không gian.
- `O`: Cưỡng bức nhả ngay `/stage/pose` về `"open"` (Panic Release).
- `Q` / `Esc`: Thoát an toàn (trả `/stage/pose "none"` trước khi đóng).

---

### 5.3. Đặc tả File Cấu hình `show_cues.yaml` (Khớp `TL_Show_60s`)

```yaml
settings:
  length_sec: 60.0
  stop_at_sec: 59.75          # dừng trước 60.0s ở chế độ --once để tránh Repeat(tc + age, 60) nhảy về 0
  fps: 30
  default_pose: open          # pose gửi sang Unity khi không có PoseCue nào ACTIVE
  require_tracked: true
  global_safe_zone:           # ngoài vùng này (2 rìa cánh gà, sát sàn) -> khóa tín hiệu live
    x: [-0.85, 0.85]
    y: [-0.85, 1.00]
    z: [-1.00, 1.00]

cues:
  # Chương 1: SPACE (00:00 - 00:20) | 00:00 - 00:06 là Intro khóa toàn bộ lệnh
  - id: space_levitate_asteroids
    type: pose
    arm_window: [6.0, 11.0]   # mở cửa sổ chờ từ giây 06.0 đến 11.0
    hold_until: 18.0          # đúng 18.0s tự nhả về "open" trước khi vào Portal (20s)
    hold_mode: latch
    accept_poses: [two_cupped]
    fallback_pose: two_cupped # tới 11.0s chưa thấy -> tự nâng thiên thạch từ 11.0s đến 18.0s
    zone:
      x: [-0.70, 0.70]        # yêu cầu người diễn đã bước vào vùng giữa màn chiếu

  # Chương 2: PORTAL (00:20 - 00:25) | Không khai báo cue -> tự động LOCKED toàn bộ pose/event

  # Chương 3a: OCEAN - Triệu hồi & xoay đàn cá (00:28 - 00:38; 25s-28s khóa ngắn cho cá xuất hiện)
  - id: ocean_gather_or_orbit_fish
    type: pose
    arm_window: [28.0, 32.0]
    hold_until: 38.0
    hold_mode: latch
    accept_poses: [fist, v]   # nắm tay (Gather) hoặc chữ V / giơ tay (Orbit)
    fallback_pose: v          # tới 32.0s chưa có -> tự bật Orbit xoay quanh người tới 38.0s

  # Chương 3b: OCEAN - Vung tay phóng đàn cá cao trào (00:38 - 00:52; 52s-60s khóa Outro)
  - id: ocean_fish_swipe_climax
    type: event
    window: [38.0, 52.0]
    accept_events: [swipe2]
    cooldown_sec: 2.5
    max_fires: 3
    fallback:
      at: 44.0                # tới giây 44.0 chưa có cú vuốt hợp lệ nào -> tự bắn 1 cú chéo lên
      event: swipe2
      dir: [0.8, 0.6, 0.0]
```

---

## 6. Đặc tả Kiểm thử Bước 1 (Verification & Dry-Run Test Suite)

Để việc test Bước 1 rõ ràng, nhanh và lặp lại được, hệ thống cung cấp 2 công cụ kiểm thử:

### 6.1. Cấp 1 — Kiểm thử Tự động Logic (`test_step1_dry_run.py` — Chạy < 2 giây, không cần mở Unity)
Script Python chạy trực tiếp trên `CueEngine` với đồng hồ mô phỏng bước nhảy `10 ms` từ `0.0s → 60.0s`, tự động kiểm tra và in bảng `PASS / FAIL` cho **5 kịch bản bắt buộc**:

1. **TC1 — Chống cướp cò xuyên suốt 3 chương (`Anti-False-Positive`):**
   - Bơm tín hiệu sai thời điểm: `two_cupped` ở `03.0s` (Intro), `swipe2` ở `09.0s` (Space), `two_cupped` & `swipe2` ở `22.5s` (Portal), `two_cupped` ở `26.5s` & `42.0s` (Ocean), `swipe2` ở `55.0s` (Outro).
   - **Kỳ vọng:** 100% các tín hiệu sai thời điểm trên bị ghi nhận `BLOCKED`, không một gói sai nào xuất ra đầu ra Unity.
2. **TC2 — Người diễn làm chuẩn trong cửa sổ (`Happy Path Live Trigger`):**
   - `tracked = 1, pos = (0.0, 0.1, 0.0)`. Gửi `two_cupped` ở `07.5s` (rồi giả lập rớt pose về `open` ở `09.0s`), gửi `fist` ở `29.0s` rồi đổi sang `v` ở `34.0s`, gửi `swipe2 (1, 0, 0)` ở `40.0s` và `swipe2 (-1, 0, 0)` ở `46.0s`.
   - **Kỳ vọng:**
     - `two_cupped` xuất ra đúng ở `07.5s`, được `latch` giữ nguyên tới `18.0s` (bất chấp tay rớt ở `09.0s`), nhả về `open` đúng `18.0s`; Fallback ở `11.0s` không nổ.
     - `fist` xuất ra ở `29.0s`, chuyển mượt sang `v` ở `34.0s`, nhả về `open` đúng `38.0s`.
     - Hai cú `swipe2` xuất ra đúng ở `40.0s` và `46.0s`; Fallback ở `44.0s` tự hủy vì đã có cú bắn lúc `40.0s`.
3. **TC3 — Mất cảm biến hoàn toàn / Quên bài (`Full Blackout Fallback`):**
   - Cho `tracked = 0` suốt 60 giây, không gửi bất kỳ pose hay event nào.
   - **Kỳ vọng:** Hệ thống tự động phát `two_cupped` tại `11.0s` (nhả `open` tại `18.0s`), phát `v` tại `32.0s` (nhả `open` tại `38.0s`), và bắn `swipe2 (0.8, 0.6, 0.0)` chuẩn hóa tại `44.0s`.
4. **TC4 — Chống spam & Khóa vùng cánh gà (`Cooldown, Max Fires & Spatial Mute Zone`):**
   - Tại `39.0s`, người diễn đứng ở cánh gà `pos = (-0.90, 0.0, 0.0)` gửi `swipe2` → bị chặn (`BLOCKED: safe_zone`).
   - Tại `40.0s`, bước vào giữa `pos = (0.0, 0.0, 0.0)`, bắn 4 gói `swipe2` liên tiếp ở `40.0s, 40.5s, 41.2s, 42.0s` → chỉ gói `40.0s` đi qua, 3 gói sau bị chặn bởi `cooldown_sec: 2.5`.
   - Bắn tiếp ở `43.0s` (hợp lệ, lần 2), `46.0s` (hợp lệ, lần 3), và `49.0s` (lần 4) → gói `49.0s` bị chặn bởi `max_fires: 3`.
5. **TC5 — Biên kết thúc 60s & Operator Manual Override (`End-of-Show Clamp & Override`):**
   - Kiểm tra ở chế độ `--once`, không có gói `/show/timecode` nào có giá trị `> 59.75s` và trạng thái cuối luôn trả về `pose = "open"`.
   - Kiểm tra lệnh `manual_override` cho Cue 3 ở giây `15.0s` (đang ở Space, `tracked = 0`) vẫn bắn được gói `swipe2` ngay lập tức.

### 6.2. Cấp 2 — Diễn tập Trực quan 60 giây cùng Unity (`dry_run_rehearsal.py` — 0% Camera, 0% Máy chiếu)
Script giả lập người diễn theo kịch bản định sẵn, gửi đường bay mượt 60Hz kèm các tình huống test vào cổng `9001` của `cue_director.py` để quan sát trực tiếp bằng mắt & tai trên Unity:

- Chạy trên 2 cửa sổ terminal cạnh Unity:
  1. `python cue_director.py` (mặc định `--listen-port 9001 --unity-port 9000 --once`)
  2. `python dry_run_rehearsal.py --scenario <tên>` (gửi vào `:9001`)
- Hỗ trợ **3 kịch bản diễn tập (`--scenario`)**:
  - `happy`: Người diễn giả lập đi từ cánh gà vào giữa sân khấu, kích hoạt đúng cả 3 Cue + thử bắn thêm vài động tác nhiễu ở Intro/Portal để thấy trên HUD của `cue_director.py` báo `BLOCKED` trong khi hình ảnh Unity vẫn sạch.
  - `blackout`: Chỉ gửi đường bay vị trí (hoặc mất tracking giữa chừng), không gửi gesture nào → kiểm chứng bằng mắt cả 3 hiệu ứng Fallback trên Unity nổ khớp nhạc của `TL_Show_60s`.
  - `manual`: Chỉ gửi đường bay đứng yên/lượn nhẹ, dành cho người điều khiển tự thử bấm phím `1, 2, 3, O, Space, R` trên cửa sổ `cue_director.py` để làm quen thao tác trực show.

### 6.3. Checklist Nghiệm thu Bước 1 (Trước khi bước sang Bước 2 gắn Camera)
Bước 1 được coi là **HOÀN TẤT (PASS)** khi thỏa toàn bộ 5 mục sau:
- [ ] `python test_step1_dry_run.py` báo **5/5 Test Cases PASS**.
- [ ] Trên Unity (`F2` → `Mode: Timeline 60s`, `Clock: OscTimecode`), khi chạy `cue_director.py`, thông số `Drift` trên `LiveControlPanel` ổn định **`< 15 ms`** và nhạc phát mượt không vấp (`Seeks` không tăng sau lần lock đầu tiên).
- [ ] Chạy `--scenario happy`: Cảnh Space thiên thạch bay lơ lửng từ `07.5s–18.0s`; cảnh Portal `20s–25s` chuyển mượt không bị lọt lệnh lạ; cảnh Ocean cá tụ/xoay `29s–38s` và phóng theo hướng vuốt ở đoạn `38s–52s`.
- [ ] Chạy `--scenario blackout`: Cả 3 hiệu ứng tự nổ đúng ở các mốc Fallback `11.0s`, `32.0s`, `44.0s`.
- [ ] Ở giây `59.75`, bài diễn dừng êm ở cuối cảnh Ocean, Unity tự `Pause()` mà **không bị giật ngược về khung hình giây `00:00` của cảnh Space**.

---

## 7. Những phần để ngỏ cho người lập trình (What's Left to the Builder)

- Cách trình bày dòng trạng thái (HUD 1 dòng hoặc log sự kiện có màu ANSI) trên terminal của `cue_director.py`, miễn là nhìn rõ: *giây hiện tại, tên Cue đang `ARMED`/`ACTIVE`, và lý do khi một gói bị `BLOCKED` hoặc khi `FALLBACK` nổ*.
- Cấu trúc chia file nội bộ (ví dụ gộp `CueEngine` + CLI trong `cue_director.py` để giữ phong cách gọn nhẹ 1 file như [`gesture_engine.py`](../gesture_engine.py), kèm `show_cues.yaml`, `dry_run_rehearsal.py`, và `test_step1_dry_run.py`).
- Quỹ đạo bay mẫu trong `dry_run_rehearsal.py` (có thể tái sử dụng hàm `path()` / `AutoAttitude` từ [`mock_performer_sender.py`](../mock_performer_sender.py) để nhân vật trên Unity nghiêng người tự nhiên).
