# Military Attendance Check System

A real-time student attendance monitoring system using YOLO person detection. The system tracks the number of people in a video and alerts when attendance drops below the baseline for more than 1 minute.

## Features

- **YOLO Person Detection + Face ID**: hai model chạy song song trên cùng khung hình
- **Điểm danh theo thời khoá biểu**: tự mở phiên N phút đầu giờ và cuối giờ, lưu ảnh bằng chứng từng mốc
- **Vi phạm giờ giấc**: suy ra Đi chậm / Về sớm / Không tham gia từ dấu vết hiện diện cả buổi (`app/presence.py`)
- **Giám sát an toàn**: phát hiện người vào vùng cấm hoặc vượt vạch an toàn (`app/safety.py`)
- **Kho sự kiện thống nhất**: mọi cảnh báo về một cấu trúc, có xác nhận xử lý và kênh SSE (`app/events.py`)
- **Web UI**: giao diện HTML/CSS/JS với luồng hình trực tiếp

## Architecture

```
Nguồn video / RTSP → FastAPI → Vòng xử lý mỗi khung hình:
  1. YOLO đếm người  +  InsightFace định danh   (song song)
  2. Lọc theo vùng điểm danh → sĩ số trong vùng
  3. Ghi dấu vết hiện diện từng quân nhân (cả buổi, không chỉ 2 mốc)
  4. Soi vùng cấm / vạch an toàn → sự kiện INTRUSION
  5. Chốt mốc điểm danh khi hết cửa sổ → biên bản + bảng vi phạm
  6. WebSocket đẩy khung hình · SSE đẩy sự kiện
```

## Hợp đồng API

`docs/api/openapi.yaml` và `docs/api/events.schema.json` là hợp đồng giao tiếp với
giao diện. Xem `docs/api/README.md` để biết endpoint nào đã chạy được.

## Kiểm thử

```bash
python tests/test_ai.py           # vi phạm giờ giấc, xâm nhập, kho sự kiện
python tests/test_api.py          # sự kiện, kết quả điểm danh, kênh SSE
python tests/test_auth_api.py     # đăng nhập, đổi mật khẩu, thông tin cá nhân
python tests/test_fix_overnight.py # script vá biên bản ca đêm
python tests/test_zones_stream.py # vùng giám sát, luồng MJPEG
python tests/test_config_api.py   # camera, thời khoá biểu, đối chiếu hợp đồng
python tests/test_smoke_routes.py # gọi thử MỌI route, bắt lỗi chỉ lộ lúc chạy

# Giao diện: cần máy chủ đang chạy và gói jsdom
npm install jsdom && node tests/test_ui.mjs
```

Lưu ý: test ghi đè `data/cameras.json`, `data/schedules.json` và
`data/zone_rules.json`. Sao lưu trước nếu đang có cấu hình thật trên máy.

## Tài khoản

Bản POC có hai tài khoản khai cứng trong `app/auth.py`, không cơ sở dữ liệu:

| Tài khoản | Mật khẩu | Vai trò | Xem được |
|---|---|---|---|
| `cbqh` | đặt bằng `CBQH_PASSWORD` | Cán bộ quản lý | Nghiệp vụ huấn luyện (phân hệ I + II) |
| `qtht` | đặt bằng `QTHT_PASSWORD` | Quản trị hệ thống | Thêm phân hệ III: camera, vùng, thời khoá biểu, đăng ký khuôn mặt |

Hai biến môi trường `CBQH_PASSWORD` và `QTHT_PASSWORD` chỉ dùng cho **lần chạy
đầu tiên**, khi hệ thống dựng `data/users.json`. Sau đó đổi mật khẩu ngay trên
giao diện: bấm vào avatar ở góc trái dưới cùng → Thông tin cá nhân. Nếu
biến chưa đặt, hệ thống sinh mật khẩu ngẫu nhiên một lần và ghi vào
`data/initial-passwords.txt` (quyền 0600; log chỉ in đường dẫn). Xoá
`data/users.json` là dựng lại hai tài khoản từ biến môi trường.

**Đây không phải bảo mật thật.** Không có phiên, không có token, và các endpoint
khác không kiểm quyền — gọi thẳng API vẫn làm được mọi thứ. Vai trò chỉ để giao
diện hiện đúng menu.

## Phạm vi ngày của ca huấn luyện

Mỗi ca có thể khai `date_from`, `date_to` và `weekdays` (0 = thứ Hai … 6 = Chủ
nhật). Cả ba đều tuỳ chọn:

- Không khai gì → ca **lặp mọi ngày**, đúng như thời khoá biểu vốn có.
- Khai khoảng ngày → ca chỉ chạy trong đợt đó.
- Khai thứ → ca chỉ chạy vào những thứ đã chọn.

Ngoài phạm vi đã khai, hệ thống không mở cửa sổ điểm danh và ca không hiện
trong màn Lịch & Tiến độ.

## Luồng xem trực tiếp qua mạng chậm

Luồng MJPEG gửi bản **thu nhỏ** để xem mượt qua tunnel; ảnh chụp, ảnh bằng chứng
điểm danh và ảnh vi phạm vẫn giữ bản gốc full HD.

| Biến môi trường | Mặc định | Ý nghĩa |
|---|---|---|
| `STREAM_MAX_WIDTH` | `960` | Bề ngang tối đa của luồng (px). `0` = không thu nhỏ |
| `STREAM_JPEG_QUALITY` | `65` | Chất lượng JPEG của luồng |

Đo trên máy triển khai: khung full HD 318 KB, qua tunnel ~150 KB/s chỉ đạt
~0.6 fps. Bản 960×540 còn ~60 KB/khung, qua cùng tunnel ~2.5 fps.

## Vá biên bản ca đêm (chạy một lần khi cập nhật)

Bản cũ ghi mốc cuối giờ của ca đêm (VD 21:00 → 05:00) vào biên bản **ngày hôm
sau**, nên dòng đối chiếu ghép đầu giờ đêm này với cuối giờ đêm trước. Bản mới đã
ghi đúng; dữ liệu cũ thì vá bằng:

```bash
python scripts/fix_overnight_logs.py            # chạy thử, chỉ in báo cáo
# dừng máy chủ, rồi:
python scripts/fix_overnight_logs.py --apply    # ghi thật, tự sao lưu attendance_logs.json
# khởi động lại máy chủ
```

Chạy lại nhiều lần vẫn an toàn. Chưa vá thì máy chủ vẫn không bỏ sót mốc nào,
chỉ có các dòng ca đêm cũ vẫn hiển thị ghép nhầm.

## Dữ liệu chạy thử

```bash
python scripts/seed_demo.py --reset
```

Tạo 5 ca huấn luyện đặt giờ **tương đối so với lúc chạy** nên mở giao diện là
thấy đủ trạng thái (đã kết thúc, đang điểm danh đầu giờ, đang diễn ra, chưa tới
giờ, ca đêm vắt qua nửa đêm), cả hai loại đào tạo và chiến đấu, kèm một biên bản
điểm danh mẫu có đủ các dạng vi phạm giờ giấc.

## Requirements

- Python 3.12 or higher
- Webcam or video file for testing

## Installation

1. Install dependencies using `uv` (recommended) or `pip`:

```bash
# Using uv (faster)
uv pip install -e .

# Or using pip
pip install -e .
```

2. The YOLO model will be automatically downloaded on first run.

## Usage

### 1. Start the Server

```bash
python main.py
```

The server will start at `http://localhost:8000`

### 2. Open the Web Interface

Open your browser and navigate to:
```
http://localhost:8000
```

### 3. Upload and Process Video

1. **Upload Video**: Click "Choose File" and select a video file (mp4, avi, mov, etc.)
2. **Start Processing**: Click "Start Processing" to begin video analysis
3. **Set Baseline**: When all students are present in the frame, click "Set Baseline"
4. **Monitor**: Watch the live feed and wait for alerts if attendance drops

### 4. Understanding the Interface

**Control Panel (Left):**
- Upload video file
- Start/stop processing
- Set baseline count
- View current statistics

**Video Display (Right):**
- Live video feed with person detection boxes
- Person count overlay

**Event Log (Bottom):**
- Timestamp of each alert
- Alert message with count information
- Captured frame thumbnail

**Alert Banner (Top):**
- Appears when attendance drops below baseline for >60 seconds
- Shows alert message and timestamp

## How It Works

### Person Detection
- Uses YOLOv8n (nano) model for fast person detection
- Filters detections to only include "person" class
- Returns bounding boxes and confidence scores

### Attendance Monitoring
1. **Baseline Setting**: User manually sets the expected count when all students are present
2. **Continuous Tracking**: System processes video at 5 FPS and counts persons in each frame
3. **Alert Logic**:
   - If count < baseline: Start timer
   - If count remains below baseline for 60+ seconds: Trigger alert
   - If count recovers: Reset timer

### Alert Triggering
When an alert is triggered:
1. Current frame is captured and saved to `alerts/` directory
2. Alert event is sent to UI via WebSocket
3. Event is logged in the event log table
4. Alert banner is displayed

## Project Structure

```
military-attendance-check/
├── main.py                    # FastAPI entry point
├── pyproject.toml             # Dependencies
├── app/
│   ├── __init__.py
│   ├── api.py                 # FastAPI routes + WebSocket
│   ├── detector.py            # YOLO person detection
│   ├── monitor.py             # Alert logic
│   └── video_processor.py     # Video processing pipeline
├── static/
│   ├── index.html             # UI layout
│   ├── style.css              # Styling
│   └── app.js                 # WebSocket + UI logic
├── uploads/                   # Uploaded videos (gitignored)
└── alerts/                    # Captured alert frames (gitignored)
```

## Configuration

### Phần cứng AI (CPU / GPU tự chọn)

`app/hw.py` là nguồn cấu hình runtime duy nhất cho YOLO (`app/detector.py`) và
InsightFace (`app/face_engine.py`): tự dò CPU hay GPU NVIDIA lúc khởi động và áp
mặc định phù hợp, không cần sửa code khi đổi máy hoặc lắp thêm GPU sau. Xem log
khởi động (`hw.describe()`) để biết đang chạy cấu hình nào.

Độ ưu tiên: biến môi trường (xem `.env.example`) > `data/hw_profile.json` (đo sẵn
trên đúng máy bằng `scripts/bench_hw.py`, tự bỏ qua nếu chữ ký phần cứng không khớp)
> mặc định theo thiết bị:

| Biến | Mặc định CPU | Mặc định GPU |
|---|---|---|
| `AI_DEVICE` | `auto` → dò CPU/CUDA | |
| `AI_THREADS` | `max(1, nhân_vật_lý // 2)`, tối đa 4 | 2 |
| `YOLO_MODEL` | `yolo11s.pt` | `yolo11s.pt` |
| `YOLO_IMGSZ` | 960 | 1280 |
| `AI_BACKEND` | `auto` (OpenVINO nếu có bản xuất, không thì `.pt`) | `.pt` trên CUDA |
| `FACE_MODEL` | `buffalo_l` (cho phép đổi `buffalo_s` nếu máy yếu) | `buffalo_l` |
| `FACE_DET_SIZE` | 640 | 960 |
| `MAX_FACE_RESCANS` | 1 | 4 |
| `AI_FPS` | 4 | 10 |
| `STREAM_FPS` | 12 | 12 |

Chạy `scripts/bench_hw.py` trên máy đích để đo tốc độ thật và ghi
`data/hw_profile.json` — ứng dụng tự đọc file này ở lần khởi động kế tiếp. Cắm
thêm GPU hay đổi CPU thì chạy lại script, chữ ký phần cứng đổi sẽ tự vô hiệu hồ sơ
cũ (có cảnh báo trong log) thay vì dùng số đo sai máy.

### Adjust Alert Threshold

Edit `app/monitor.py` line 11:
```python
ALERT_THRESHOLD_SECONDS = 60  # Change to 30 for 30 seconds, etc.
```

## Troubleshooting

### Video upload fails
- Check that the video file format is supported (mp4, avi, mov, mkv)
- Ensure the `uploads/` directory exists and has write permissions

### No detections / Count is 0
- Check video quality and lighting
- Ensure people are clearly visible in the frame
- Try using a larger YOLO model (yolov8s.pt or yolov8m.pt)

### Alerts not triggering
- Ensure baseline is set (click "Set Baseline" button)
- Verify count stays below baseline for at least 60 seconds
- Check console logs for errors

### WebSocket connection fails
- Ensure the server is running on port 8000
- Check browser console for connection errors
- Try accessing via `http://localhost:8000` instead of `127.0.0.1`

## Development

### Run in development mode

```bash
python main.py
```

### Install development dependencies

```bash
uv pip install -e ".[dev]"
```

## Demo Considerations

This system is designed as a **simple demo**. For production use, consider:

- Add user authentication
- Use a proper database for event storage
- Support multiple concurrent video streams
- Add real-time webcam support
- Implement proper state management
- Add video streaming instead of file upload
- Improve error handling and validation
- Add unit tests

## License

MIT

## Credits

Built with:
- [Ultralytics YOLO](https://github.com/ultralytics/ultralytics) - Person detection
- [FastAPI](https://fastapi.tiangolo.com/) - Web framework
- [OpenCV](https://opencv.org/) - Video processing
