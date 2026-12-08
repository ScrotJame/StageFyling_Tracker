# StageFlying Tracker (CPU)

Phần tracker Python của PoC StageFlying: đọc webcam trên CPU (ArUco 6-DoF / MediaPipe) và gửi tư thế người bay qua OSC/UDP `127.0.0.1:9000` sang Unity.

| File | Vai trò |
|---|---|
| `stage_osc.py` | Hợp đồng OSC: địa chỉ, quy ước trục/góc |
| `tracker_aruco_6dof.py` | Webcam + marker ArUco 5 cm (`--make-marker 0` để tạo marker in) |
| `tracker_mediapipe_lite.py` | MediaPipe Pose Lite (chỉ vị trí) |
| `tracker_mediapipe_hand.py` | Một bàn tay + cử chỉ (nắm tay, chữ V) → `/stage/performer/gesture` |
| `mock_performer_sender.py` | Giả lập người bay, không cần webcam (`--view`, `--speed 0`) |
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
.venv-mp\Scripts\python -m pip install mediapipe==0.10.21 python-osc
.venv-mp\Scripts\python tracker_mediapipe_hand.py
```
