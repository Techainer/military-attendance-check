"""FastAPI backend with routes, Face Registration endpoints, and WebSocket streaming."""

from fastapi import (FastAPI, WebSocket, UploadFile, File, Form, WebSocketDisconnect,
                    BackgroundTasks, HTTPException, Query, Request, Response, Depends)
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse, StreamingResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
import asyncio
import shutil
import time
import os
import json
import hashlib
import re
import cv2
import numpy as np
import base64
from datetime import date as date_cls, datetime, time as time_cls, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import ValidationError

from app import camera_clock
from app import clock
from app import go2rtc
from app.video_processor import VideoProcessor, mask_credentials, subscribe_results, unsubscribe_results
from app.monitor import AttendanceMonitor
from app.face_engine import FaceEngine
from app.attendance import (STATE_LABELS, AttendanceManager, normalize_schedule,
                            person_label, schedule_runs_on)
from app.events import CAMERA_ID, CAMERA_NAME, EventStore
from app.safety import RULE_ATTENDANCE, ZoneStore
from app import auth
from app import security
from app.schemas import (AckInput, CameraInput, CameraPatch, LoginInput,
                         PasswordChangeInput, ProfilePatch, ScheduleInput,
                         SchedulePatch, ZoneInput, ZonePatch)
from app.storage import read_json_list, write_json_list
from app import retention


# Initialize FastAPI app
# /docs, /redoc nạp Swagger UI/ReDoc từ CDN (LAN không có Internet → trang trắng, lại vi phạm CSP
# "không tài nguyên ngoài"): tắt mặc định, bật lại bằng HORUS_DOCS=1 trên máy dev.
_DOCS = os.environ.get("HORUS_DOCS", "0").strip().lower() in ("1", "true", "yes")
app = FastAPI(title="HORUS AI - Military Attendance & Face ID",
              docs_url="/docs" if _DOCS else None, redoc_url="/redoc" if _DOCS else None)

# Reference to retention task for lifecycle management
_retention_task: Optional[asyncio.Task] = None

# Paths
static_path = Path(__file__).parent.parent / "static"
alerts_path = Path(__file__).parent.parent / "alerts"
data_path = Path(__file__).parent.parent / "data"
avatars_path = data_path / "face_avatars"
evidence_path = data_path / "attendance_evidence"
event_snapshots_path = data_path / "events"

# Ensure directories
alerts_path.mkdir(exist_ok=True)
data_path.mkdir(exist_ok=True)
avatars_path.mkdir(parents=True, exist_ok=True)
evidence_path.mkdir(parents=True, exist_ok=True)
event_snapshots_path.mkdir(parents=True, exist_ok=True)

@app.middleware("http")
async def no_cache_for_ui(request, call_next):
    """Bắt trình duyệt hỏi lại máy chủ mỗi lần tải giao diện.

    Trước đây chỉ có ETag và Last-Modified, không có Cache-Control. Thiếu
    Cache-Control thì trình duyệt tự suy đoán thời gian còn "tươi" và giữ bản cũ
    hàng phút mà không hỏi lại — sửa giao diện xong mở lên vẫn thấy bản cũ, tệ
    hơn là index.html cũ ghép với app.js mới nên trang hỏng nửa vời.
    """
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


# ----------------- Kiểm phiên đăng nhập -----------------
# App này lộ ra ngoài qua Cloudflare tunnel — không có lớp này thì ai cũng gọi
# thẳng được mọi API (bật/tắt camera, xoá Face ID, đọc ảnh/clip...). Chặn ở
# middleware (không phải Depends từng route) vì còn phải bảo vệ cả StaticFiles
# mount (/data/*, /alerts) — hai thứ đó không nhận Depends của FastAPI.
#
# Phân quyền QTHT-only vẫn khai riêng ở từng route bằng Depends(require_qtht)
# (xem các route tạo/sửa/xoá); middleware ở đây chỉ bảo đảm "phải đăng nhập".

PUBLIC_PATHS = {
    "/", "/favicon.ico",
    "/api/v1/auth/login",
    "/api/v1/auth/session",
    "/api/v1/system/health",
    "/api/time", "/api/v1/system/time",
    # Không nằm trong danh sách công khai theo yêu cầu gốc, nhưng màn đăng
    # nhập cần endpoint này để quyết định có hiện khối "tài khoản demo" hay
    # không — trước khi đăng nhập thì chưa có phiên để hỏi qua đường khác.
    "/api/v1/system/config",
}


def _public_path(path: str) -> bool:
    return path in PUBLIC_PATHS or path.startswith("/static/")


def _client_ip(request: Request) -> str:
    """IP người gọi cho rate-limit đăng nhập. Sau Cloudflare tunnel thì
    ``request.client.host`` là IP của tunnel, không phải người dùng thật."""
    peer = request.client.host if request.client else "unknown"
    # Chỉ tin X-Forwarded-For khi kết nối đến từ proxy cùng máy (nginx/frpc):
    # truy cập thẳng :8199 từ LAN không được tự khai IP để né giới hạn đăng nhập.
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and peer in ("127.0.0.1", "::1"):
        return forwarded.split(",")[0].strip()
    return peer


@app.middleware("http")
async def require_session(request: Request, call_next):
    """Chặn mọi request không có phiên hợp lệ, trừ danh sách công khai.

    ``AUTH_REQUIRED=0`` tắt hẳn kiểm tra này — chỉ để chạy máy phát triển cá
    nhân, không bao giờ nên tắt khi máy lộ ra ngoài qua tunnel.
    """
    if not auth.AUTH_REQUIRED or _public_path(request.url.path):
        return await call_next(request)

    token = request.cookies.get(auth.SESSION_COOKIE)
    user = auth.verify_session_token(token) if token else None
    if user is None:
        return JSONResponse({"detail": "Chưa đăng nhập hoặc phiên đã hết hạn"}, status_code=401)

    request.state.user = user
    return await call_next(request)


@app.middleware("http")
async def csrf_guard(request: Request, call_next):
    """Chống CSRF cho mọi request thay đổi dữ liệu (xem app/security.py)."""
    reason = security.csrf_violation(request.method, request.headers)
    if reason:
        return JSONResponse({"detail": reason}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Header an toàn trên MỌI phản hồi (kể cả 401/403/500 và file tĩnh).
    Là middleware ngoài cùng nên cổng 8199 truy cập thẳng cũng có đủ."""
    response = await call_next(request)
    security.apply_security_headers(response.headers, request.url.path, security.is_https(request))
    return response


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    """Lỗi không lường trước: ghi log phía máy chủ, trả thông báo chung —
    không lộ stack trace, đường dẫn, địa chỉ camera cho client."""
    print(f"[ERROR] {request.method} {request.url.path}: {type(exc).__name__}: {exc}")
    response = JSONResponse({"detail": "Lỗi nội bộ máy chủ"}, status_code=500)
    # ServerErrorMiddleware nằm ngoài mọi middleware của app → tự gắn header ở đây
    security.apply_security_headers(response.headers, request.url.path, security.is_https(request))
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    """422 không dội lại dữ liệu người gửi (có thể chứa mật khẩu)."""
    return JSONResponse({"detail": security.sanitize_validation_errors(exc.errors())},
                        status_code=422)


def require_qtht(request: Request) -> Optional[dict]:
    """Depends cho route chỉ QTHT được gọi: tạo/sửa/xoá camera, vùng, thời
    khoá biểu, Face ID, bật/tắt camera, điểm danh thủ công...

    Request đã qua ``require_session`` ở trên nên ở đây chỉ còn phải phân
    biệt vai trò; AUTH_REQUIRED=0 thì bỏ qua luôn như middleware.
    """
    if not auth.AUTH_REQUIRED:
        return None
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Chưa đăng nhập hoặc phiên đã hết hạn")
    if user["role"] != auth.ROLE_QTHT:
        raise HTTPException(status_code=403,
                            detail="Chỉ quản trị hệ thống (QTHT) mới được thực hiện thao tác này")
    return user


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    """Secure khi request tới qua https. Sau Cloudflare tunnel TLS được dỡ ở
    tunnel, tới FastAPI chỉ còn HTTP thường — phải đọc X-Forwarded-Proto mới
    biết trình duyệt thật sự nói chuyện qua https hay không."""
    response.set_cookie(
        auth.SESSION_COOKIE, token, httponly=True, samesite="strict",
        secure=security.is_https(request), max_age=int(auth.SESSION_HOURS * 3600), path="/",
    )


# Mount static files
app.mount("/static", StaticFiles(directory=str(static_path)), name="static")
app.mount("/alerts", StaticFiles(directory=str(alerts_path)), name="alerts")
app.mount("/data/face_avatars", StaticFiles(directory=str(avatars_path)), name="face_avatars")
app.mount("/data/attendance_evidence", StaticFiles(directory=str(evidence_path)), name="attendance_evidence")
app.mount("/data/events", StaticFiles(directory=str(event_snapshots_path)), name="event_snapshots")

# go2rtc đứng sau tunnel, trình duyệt không gọi thẳng được cổng của nó — mọi
# request signalling/MSE của player.js đi qua đây (xem app/go2rtc.py).
app.include_router(go2rtc.router, prefix="/go2rtc")

# Dùng chung được: model nhận diện khuôn mặt không giữ trạng thái của luồng nào,
# kho sự kiện ghi vào cùng một file.
face_engine = FaceEngine(data_dir=str(data_path))
events = EventStore(data_dir=str(data_path))
# API cũ /api/zones và API v1 đọc ghi chung kho này, nên cấu hình không bị lệch
zone_store = ZoneStore(str(data_path))

# Mỗi camera một bộ xử lý riêng, chạy song song. Trước đây chỉ có một biến duy
# nhất nên bật camera thứ hai buộc phải tắt camera thứ nhất.
class CameraRuntime:
    """Mọi thứ thuộc về một camera đang chạy."""

    def __init__(self, camera: dict):
        self.camera_id = camera["id"]
        self.camera_name = camera.get("name", camera["id"])
        self.source = camera.get("source_uri", "")
        # Ngưỡng sĩ số và phiên điểm danh là chuyện riêng của từng camera
        self.monitor = AttendanceMonitor(alerts_dir=str(alerts_path / self.camera_id))
        self.attendance = AttendanceManager(
            data_dir=str(data_path), face_engine=face_engine, events=events,
            camera_id=self.camera_id,
        )
        self.processor = VideoProcessor(
            fps=camera.get("target_fps", 5), face_engine=face_engine,
            attendance=self.attendance, events=events, data_dir=str(data_path),
            camera_id=self.camera_id, camera_name=self.camera_name,
            ai_fps=camera.get("ai_fps"),
        )
        self.last_frame_data = None


runtimes: Dict[str, CameraRuntime] = {}
active_connections: List[WebSocket] = []

# Chỉ phục vụ các route cũ (/api/upload, /api/start, /api/snapshot). Luồng mới
# lưu nguồn vào từng camera qua source_uri, không dùng biến chung này.
current_video_path: Optional[str] = None


# Bản chỉ để ĐỌC thời khoá biểu và kết quả điểm danh của mọi camera. Không gắn
# với luồng nào nên không mở phiên điểm danh; các route tổng hợp dùng bản này.
schedules_view = AttendanceManager(data_dir=str(data_path), face_engine=face_engine,
                                   events=events, camera_id=None)


def is_camera_running(camera_id: str) -> bool:
    return camera_id in runtimes


def _first_runtime() -> Optional[CameraRuntime]:
    """Camera đang chạy đầu tiên. Các route cũ chưa mang camera_id dùng tạm."""
    return next(iter(runtimes.values()), None)


def any_camera_running() -> bool:
    return bool(runtimes)


async def broadcast_update(data: dict):
    """Broadcast update to all connected WebSocket clients.

    ``frame_update`` không còn kèm ảnh base64 (video_processor.py đã bỏ field
    ``frame`` để không chặn vòng xử lý) — ``last_frame_data`` giờ chỉ có số
    liệu, không dùng được làm nguồn ảnh cho /api/snapshot hay /api/events/clip
    nữa; hai route đó đã chuyển sang lấy trực tiếp từ video_processor.get_frame.
    """
    runtime = runtimes.get(data.get("camera_id"))
    if runtime is not None and data.get("type") == "frame_update":
        runtime.last_frame_data = data

    disconnected = []
    for connection in active_connections:
        try:
            await connection.send_json(data)
        except Exception:
            disconnected.append(connection)
    
    for connection in disconnected:
        if connection in active_connections:
            active_connections.remove(connection)


async def _run_camera(runtime: CameraRuntime):
    """Chạy một camera cho tới khi hết nguồn hoặc bị yêu cầu dừng."""
    try:
        await runtime.processor.process_video(
            runtime.source, broadcast_update, runtime.monitor)
    finally:
        # Dọn kể cả khi luồng ném lỗi, nếu không camera kẹt ở trạng thái "đang
        # chạy" mãi và không bật lại được.
        runtimes.pop(runtime.camera_id, None)
        if not getattr(runtime.processor, "_stop_requested", False):
            # Vòng xử lý chết ngoài ý muốn (lỗi code/luồng) — không ai bấm dừng —
            # thì tự bật lại thay vì để camera tắt âm thầm tới khi có người để ý.
            print(f"[Camera] {runtime.camera_id} dừng ngoài ý muốn, thử bật lại sau {CAMERA_RESTART_DELAY_S:.0f}s")
            asyncio.create_task(_restart_camera_later(CAMERA_RESTART_DELAY_S))


CAMERA_RESTART_DELAY_S = float(os.environ.get("CAMERA_RESTART_DELAY_S", "10"))


async def _restart_camera_later(delay: float) -> None:
    await asyncio.sleep(delay)
    await _resume_cameras()


def _set_autostart(camera_id: str, value: bool) -> None:
    """Ghi nhớ camera đang được bật để app khởi động lại (container restart,
    reboot máy) tự chạy lại — trước đây restart xong mọi camera tắt âm thầm."""
    cameras = read_json_list(cameras_file)
    for cam in cameras:
        if cam.get("id") == camera_id and cam.get("autostart") != value:
            cam["autostart"] = value
            write_json_list(cameras_file, cameras)
            break


async def _resume_cameras():
    """Bật lại các camera có autostart. Camera chưa kết nối được thì thử lại
    với khoảng chờ tăng dần, tới khi được hoặc có người tắt autostart."""
    from app.video_processor import probe_stream
    pending = {c["id"] for c in _load_cameras()
               if c.get("autostart") and c.get("enabled", True) and c.get("source_uri")}
    delay = 10.0
    while pending:
        for cam in _load_cameras():
            cid = cam.get("id")
            if cid not in pending:
                continue
            if not cam.get("autostart") or is_camera_running(cid):
                pending.discard(cid)
                continue
            source = cam["source_uri"]
            reason = await asyncio.to_thread(probe_stream, source) if "://" in source else (
                None if os.path.exists(source) else "không thấy file nguồn")
            if reason:
                print(f"[Startup] Chưa bật lại được camera {cid}: {reason}")
                continue
            runtime = await asyncio.to_thread(CameraRuntime, cam)
            runtimes[cid] = runtime
            asyncio.create_task(_run_camera(runtime))
            pending.discard(cid)
            print(f"[Startup] Đã bật lại camera {cid}")
        if pending:
            await asyncio.sleep(delay)
            delay = min(300.0, delay * 2)


async def _retention_loop():
    """Chạy dọn dẹp file sự kiện cũ và mồ côi theo lịch trình."""
    global _retention_task

    # Mỗi camera dùng thread cho quét mặt (+ vài việc khác) qua asyncio.to_thread;
    # pool mặc định (min(32, CPU+4)) cạn khi chạy hàng chục camera.
    import concurrent.futures
    asyncio.get_running_loop().set_default_executor(
        concurrent.futures.ThreadPoolExecutor(
            max_workers=int(os.environ.get("AI_THREADPOOL", "128")), thread_name_prefix="horus"))

    enabled = int(os.environ.get("RETENTION_ENABLED", "1"))
    if not enabled:
        print("[Retention] Disabled by RETENTION_ENABLED=0")
        return

    interval_mins = int(os.environ.get("RETENTION_INTERVAL_MIN", "60"))
    clip_days = int(os.environ.get("RETENTION_CLIP_DAYS", "7"))
    image_days = int(os.environ.get("RETENTION_IMAGE_DAYS", "30"))
    min_free_pct = int(os.environ.get("RETENTION_MIN_FREE_PCT", "10"))

    print(f"[Retention] Khởi động, chạy mỗi {interval_mins} phút")

    while True:
        try:
            await asyncio.sleep(interval_mins * 60)

            # Chạy cleanup trong thread riêng để không block event loop
            result = await asyncio.to_thread(
                retention.cleanup,
                data_dir=str(data_path),
                clip_days=clip_days,
                image_days=image_days,
                min_free_pct=min_free_pct,
                dry_run=False
            )

            # Log tóm tắt kết quả
            total_files = (result.get("orphan_files", 0) + result.get("old_clips", 0) +
                          result.get("old_images", 0) + result.get("min_free_files", 0))
            total_bytes = (result.get("orphan_bytes", 0) + result.get("old_clips_bytes", 0) +
                          result.get("old_images_bytes", 0) + result.get("min_free_bytes", 0))

            if total_files > 0:
                size_mb = total_bytes / (1024 * 1024)
                print(f"[Retention] Xoá {total_files} file, {size_mb:.1f} MB: "
                      f"mồ côi={result.get('orphan_files', 0)}, "
                      f"clip cũ={result.get('old_clips', 0)}, "
                      f"ảnh cũ={result.get('old_images', 0)}, "
                      f"trống disk={result.get('min_free_files', 0)}")
            else:
                print("[Retention] Kiểm tra: không có gì cần xoá")

        except Exception as e:
            # Không để crash app, chỉ log lỗi
            print(f"[Retention] Lỗi chạy cleanup: {e}")
            import traceback
            traceback.print_exc()


@app.on_event("startup")
async def startup_event():
    """Khởi động các tác vụ nền khi app khởi động."""
    global _retention_task

    # Khởi động vòng lặp dọn dẹp
    _retention_task = asyncio.create_task(_retention_loop())
    print("[Startup] Đã khởi động scheduler dọn dẹp")

    # go2rtc khởi động lại là mất sạch stream đã PUT qua API — đẩy lại toàn bộ
    # camera mỗi lần app khởi động. Chạy nền, không chặn app lên nếu go2rtc
    # chưa kịp sẵn sàng (compose thường chạy song song hai container).
    if go2rtc.GO2RTC_ENABLED:
        asyncio.create_task(asyncio.to_thread(go2rtc.sync_all, _load_cameras()))
        asyncio.create_task(go2rtc.resync_loop(_load_cameras))
        print("[Startup] Đã gửi cấu hình luồng tới go2rtc")

    if os.environ.get("CAMERA_AUTOSTART", "1") == "1":
        asyncio.create_task(_resume_cameras())

    # Đo (và tự chỉnh, nếu bật) giờ camera qua ISAPI — chạy ngay từ lúc service
    # khởi động rồi lặp lại mỗi CAMERA_CLOCK_SYNC_S giây (xem app/camera_clock.py).
    asyncio.create_task(camera_clock.start_background(_load_cameras, str(data_path)))


@app.on_event("shutdown")
async def shutdown_event():
    """Dọn dẹp khi app tắt."""
    global _retention_task

    if _retention_task and not _retention_task.done():
        _retention_task.cancel()
        try:
            await _retention_task
        except asyncio.CancelledError:
            pass
    print("[Shutdown] Đã dừng scheduler dọn dẹp")


# ----------------- Navigation & Static Routes -----------------

def _asset_version() -> str:
    """Dấu phiên bản của app.js và style.css, đổi khi file đổi."""
    stamp = "".join(
        str((static_path / name).stat().st_mtime_ns)
        for name in ("app.js", "style.css")
        if (static_path / name).exists()
    )
    return hashlib.sha256(stamp.encode()).hexdigest()[:8]


@app.get("/", response_class=HTMLResponse)
async def root():
    """Trang giao diện, gắn dấu phiên bản vào CSS và JS lúc phục vụ.

    Tính tại đây chứ không ghi cứng vào file: sửa app.js xong là URL đổi theo,
    không phải nhớ cập nhật thủ công rồi lại gặp cảnh trang chạy bản cũ.
    """
    html = (static_path / "index.html").read_text(encoding="utf-8")
    html = re.sub(r"(/static/(?:app\.js|style\.css))\?v=[a-zA-Z0-9]+",
                  rf"\1?v={_asset_version()}", html)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache, must-revalidate"})


# ----------------- Face Registration Endpoints -----------------

@app.get("/api/faces")
async def list_registered_faces(
    q: Optional[str] = Query(None, description="Search query for name or military ID"),
    unit: Optional[str] = Query(None, description="Filter by military unit"),
    rank: Optional[str] = Query(None, description="Filter by rank")
):
    """Get list of registered military personnel."""
    faces = face_engine.get_registered_faces(query=q, unit=unit, rank=rank)
    return {
        "status": "success",
        "total": len(faces),
        "data": faces
    }


@app.post("/api/faces/register")
async def register_face(
    name: str = Form(...),
    military_id: str = Form(...),
    rank: str = Form(...),
    unit: str = Form(...),
    status: str = Form("Active"),
    image: Optional[UploadFile] = File(None),
    image_base64: Optional[str] = Form(None),
    _qtht=Depends(require_qtht),
):
    """
    Register military personnel with biometric face embedding.
    Accepts either an uploaded image file or a base64 webcam snapshot.
    """
    frame = None

    if image is not None:
        contents = await image.read()
        nparr = np.frombuffer(contents, np.uint8)
        frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    elif image_base64:
        # Base64 string from webcam
        if "," in image_base64:
            image_base64 = image_base64.split(",")[1]
        decoded = base64.b64decode(image_base64)
        nparr = np.frombuffer(decoded, np.uint8)
        frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

    if frame is None:
        raise HTTPException(status_code=400, detail="Vui lòng cung cấp ảnh hợp lệ (tải file hoặc chụp từ webcam).")

    try:
        registered_person = face_engine.register_person(
            name=name,
            military_id=military_id,
            rank=rank,
            unit=unit,
            image=frame,
            status=status
        )
        return {
            "status": "success",
            "message": f"Đăng ký Face ID thành công cho {rank} {name} ({military_id})",
            "data": face_engine.public_view(registered_person)
        }
    except ValueError as e:
        # ValueError do face_engine tự ném với thông điệp cho người dùng (không có ảnh mặt...)
        raise HTTPException(status_code=400, detail=security.redact(str(e)))
    except Exception as e:
        print(f"[register_face] {type(e).__name__}: {e}")
        raise HTTPException(status_code=400, detail="Không đăng ký được Face ID")


# ---- Mẫu khuôn mặt bổ sung (từ camera / ảnh thêm) ----
# Camera giám sát đặt cao cho mặt rất nhỏ/mờ; ảnh đăng ký chụp gần thì khác "miền
# ảnh" -> độ tương đồng thấp dù đúng người. Gán vài mặt chụp từ CHÍNH camera cho
# quân nhân giúp nhận diện ổn định hơn hẳn (xem app/face_engine.py).

@app.get("/api/faces/unknown")
async def list_unknown_faces(_qtht=Depends(require_qtht)):
    """Các khuôn mặt chưa xác định gần đây (theo track), mới nhất trước."""
    items = face_engine.unknown_log.list()
    return {"status": "success", "total": len(items), "data": items}


@app.get("/api/faces/unknown/{uid}/image")
async def unknown_face_image(uid: str, i: int = Query(0, ge=0, le=1000), _qtht=Depends(require_qtht)):
    item = face_engine.unknown_log.get(uid)
    if item is None or not item.get("samples"):
        raise HTTPException(status_code=404, detail="Không còn ảnh khuôn mặt này")
    samples = item["samples"]
    jpeg = samples[max(0, min(i, len(samples) - 1))][2]
    return Response(content=jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/faces/capture")
async def capture_face(
    camera_id: str = Form(...),
    seconds: int = Form(20),
    _qtht=Depends(require_qtht),
):
    """Chụp nhanh khuôn mặt từ camera: gom ảnh mặt rõ nhất của người đang đứng
    trước camera trong vài chục giây, dùng ngay làm mẫu bổ sung — thay vì phải
    đợi hệ thống tự bắt được một khung đủ rõ (xem app/video_processor.py
    ``capture_faces``).

    Kết quả được đưa vào ``face_engine.unknown_log`` CÙNG HÌNH DẠNG với các
    mục "mặt chưa xác định" khác, nên GET /api/faces/unknown/{uid}/image và
    POST /api/faces/{person_id}/samples (``unknown_id`` + ``indices``) dùng lại
    được ngay, không cần API riêng.
    """
    seconds = max(5, min(60, seconds))
    runtime = runtimes.get(camera_id)
    if runtime is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy camera đang chạy")

    result = await runtime.processor.capture_faces(float(seconds))
    if result is None:
        raise HTTPException(
            status_code=400,
            detail="Không thu được khuôn mặt đủ rõ, hãy đứng gần/nhìn về phía camera rồi thử lại",
        )
    uid = face_engine.unknown_log.add_capture(camera_id, result["track_id"], result["samples"])
    item = face_engine.unknown_log.get_public(uid)
    return {"status": "success", "data": item}


@app.post("/api/faces/{person_id}/samples")
async def add_face_samples(
    person_id: str,
    unknown_id: Optional[str] = Form(None),
    indices: Optional[str] = Form(None),
    image: Optional[UploadFile] = File(None),
    _qtht=Depends(require_qtht),
):
    """Thêm mẫu cho quân nhân: từ một mặt chưa xác định (``unknown_id``) hoặc
    từ ảnh tải lên."""
    if unknown_id:
        item = face_engine.unknown_log.get(unknown_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Khuôn mặt này đã hết hạn, vui lòng chọn lại")
        samples = item["samples"]
        if indices:
            # Cán bộ bỏ chọn các ảnh không phải người này
            wanted = {int(x) for x in indices.split(",") if x.strip().isdigit()}
            samples = [smp for i, smp in enumerate(samples) if i in wanted]
        if not samples:
            raise HTTPException(status_code=400, detail="Chưa chọn ảnh nào")
        # (embedding, ảnh mặt, cỡ mặt): lưu kèm ảnh để sau đổi model còn tính lại được
        embeddings = [(smp[1], smp[2], smp[3]) for smp in samples]
        source = "camera"
    elif image is not None:
        frame = cv2.imdecode(np.frombuffer(await image.read(), np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            raise HTTPException(status_code=400, detail="Ảnh không hợp lệ")
        try:
            embeddings = [face_engine.sample_from_image(frame)]
        except ValueError as e:
            raise HTTPException(status_code=400, detail=security.redact(str(e)))
        source = "upload"
    else:
        raise HTTPException(status_code=400, detail="Cần chọn một khuôn mặt hoặc tải ảnh lên")

    try:
        added = face_engine.add_samples(person_id, embeddings, source)
    except KeyError:
        raise HTTPException(status_code=404, detail="Không tìm thấy quân nhân")
    if unknown_id:
        face_engine.unknown_log.pop(unknown_id)
    return {"status": "success", "added": added,
            "message": f"Đã thêm {added} mẫu khuôn mặt" if added else "Mẫu này đã có sẵn, không thêm"}


@app.delete("/api/faces/{person_id}/samples")
async def clear_face_samples(person_id: str, source: Optional[str] = Query(None), _qtht=Depends(require_qtht)):
    """Xoá mẫu bổ sung (tất cả, hoặc chỉ một nguồn vd. ``auto``)."""
    try:
        removed = face_engine.clear_samples(person_id, source)
    except KeyError:
        raise HTTPException(status_code=404, detail="Không tìm thấy quân nhân")
    return {"status": "success", "removed": removed}


@app.delete("/api/faces/{person_id}")
async def delete_registered_face(person_id: str, _qtht=Depends(require_qtht)):
    """Delete a registered person by ID or military ID."""
    success = face_engine.delete_person(person_id)
    if not success:
        raise HTTPException(status_code=404, detail="Không tìm thấy quân nhân để xóa")
    return {
        "status": "success",
        "message": "Đã xóa quân nhân khỏi danh sách Face ID"
    }


@app.put("/api/faces/{person_id}")
async def update_registered_face(
    person_id: str,
    name: Optional[str] = Form(None),
    military_id: Optional[str] = Form(None),
    rank: Optional[str] = Form(None),
    unit: Optional[str] = Form(None),
    status: Optional[str] = Form(None),
    _qtht=Depends(require_qtht),
):
    """Update metadata for registered personnel."""
    updates = {}
    if name is not None: updates["name"] = name
    if military_id is not None: updates["military_id"] = military_id
    if rank is not None: updates["rank"] = rank
    if unit is not None: updates["unit"] = unit
    if status is not None: updates["status"] = status

    updated = face_engine.update_person(person_id, updates)
    if updated is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy quân nhân để cập nhật")
    return {
        "status": "success",
        "message": "Cập nhật thông tin thành công",
        "data": updated
    }


# ----------------- Zone & ROI Rules Endpoints -----------------

@app.get("/api/zones")
async def get_zone_rules():
    """Cấu hình vùng theo định dạng cũ, dựng từ cùng kho dữ liệu với API v1."""
    legacy = zone_store.to_legacy()
    if legacy["polygon_points"]:
        return legacy

    return {
        "zone_name": "Khu vực tập trung",
        "rule_type": "Cảnh báo Xâm nhập 24/7",
        "detect_human": True,
        "detect_object": True,
        "polygon_points": [
            {"x": 0.08, "y": 0.75},
            {"x": 0.35, "y": 0.50},
            {"x": 0.70, "y": 0.56},
            {"x": 0.92, "y": 0.85},
            {"x": 0.12, "y": 0.90}
        ],
        "tripwire_points": [
            {"x": 0.10, "y": 0.45},
            {"x": 0.90, "y": 0.40}
        ]
    }


@app.post("/api/zones")
async def save_zone_rules(config: dict, _qtht=Depends(require_qtht)):
    """Lưu cấu hình kiểu cũ. Các vùng cấm cấu hình qua API v1 được giữ nguyên."""
    try:
        zone_store.merge_legacy(config)
        return {
            "status": "success",
            "message": "Đã lưu cấu hình Vùng & Luật (F-06) thành công!",
            "data": zone_store.to_legacy()
        }
    except Exception as e:
        print(f"[zones] lỗi lưu cấu hình: {type(e).__name__}: {e}")
        raise HTTPException(status_code=500, detail="Lỗi khi lưu cấu hình")


@app.get("/api/snapshot")
async def get_current_snapshot():
    """Retrieve current/latest frame from active stream or video file for ROI drawing background.

    Trước đây lấy ảnh base64 kèm trong ``last_frame_data["frame"]`` — field đó
    đã bị bỏ (video_processor.py không còn mã hoá base64 mỗi khung hình nữa).
    Giờ lấy thẳng từ ``video_processor.get_frame``: có cache thì dùng cache,
    không thì mã hoá lười từ khung gốc, không tốn gì khi route này không được gọi.
    """
    runtime = _first_runtime()
    if runtime is not None:
        from app.video_processor import get_frame
        jpeg = get_frame(runtime.camera_id, overlay=True)
        if jpeg is not None:
            return {
                "status": "success",
                "frame": base64.b64encode(jpeg).decode("utf-8"),
                "source": "live_stream"
            }

    if current_video_path and os.path.exists(current_video_path):
        try:
            cap = cv2.VideoCapture(current_video_path)
            ret, frame = cap.read()
            cap.release()
            if ret and frame is not None:
                _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                frame_b64 = base64.b64encode(buffer).decode('utf-8')
                return {
                    "status": "success",
                    "frame": frame_b64,
                    "source": "video_file"
                }
        except Exception as e:
            print(f"Error capturing frame: {e}")

    # Không có nhánh nào khớp thì phải nói rõ, không được rơi ra ngoài: hàm
    # không trả gì thì FastAPI gửi null kèm mã 200, client tưởng thành công.
    raise HTTPException(status_code=409, detail="Chưa có khung hình nào, hãy chạy một camera trước")


@app.get("/api/events/clip")
async def get_event_clip(clip_id: Optional[str] = Query(None, max_length=100)):
    """Đoạn phát lại của một sự kiện. Bộ đệm nay theo từng camera.

    Bộ đệm giờ giữ JPEG bytes (không phải base64) ở độ phân giải luồng — nhẹ
    hơn hẳn bản full-res base64 trước đây. Trả về base64 ở đây để không đổi
    hợp đồng JSON của route cũ này.
    """
    from app.video_processor import get_frame, latest_event_clips

    frames_bytes: List[bytes] = []
    if clip_id and clip_id in latest_event_clips:
        frames_bytes = latest_event_clips[clip_id]
    else:
        # Không nêu clip_id thì lấy tạm khung hình mới nhất của camera đang chạy
        runtime = _first_runtime()
        jpeg = get_frame(runtime.camera_id, overlay=True) if runtime is not None else None
        if jpeg is not None:
            frames_bytes = [jpeg]

    frames = [base64.b64encode(f).decode("utf-8") for f in frames_bytes]

    return {
        "status": "success",
        "clip_id": clip_id or "latest",
        "total_frames": len(frames),
        "fps": 5,
        "frames": frames
    }


# ----------------- Schedules & Attendance Logs Endpoints -----------------

@app.get("/api/schedules")
async def get_schedules():
    """Get list of military shift schedules kèm trạng thái vận hành hiện tại."""
    return {"status": "success", "data": schedules_view.schedules_with_state(clock.now())}


@app.post("/api/schedules")
async def create_schedule(schedule_data: dict, _qtht=Depends(require_qtht)):
    """Create a new military shift schedule."""
    sch_file = data_path / "schedules.json"
    schedules = read_json_list(sch_file)

    schedule_data["id"] = f"sch_{int(time.time() * 1000)}"
    schedule_data["status"] = "Active"
    schedules.append(schedule_data)
    write_json_list(sch_file, schedules)

    return {"status": "success", "message": "Đã thêm ca thời khóa biểu mới!", "data": schedule_data}


@app.delete("/api/schedules/{sch_id}")
async def delete_schedule(sch_id: str, _qtht=Depends(require_qtht)):
    """Delete a schedule by ID."""
    sch_file = data_path / "schedules.json"
    if not sch_file.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy thời khóa biểu")

    schedules = [s for s in read_json_list(sch_file) if s.get("id") != sch_id]
    write_json_list(sch_file, schedules)

    return {"status": "success", "message": "Đã xóa ca thời khóa biểu"}


@app.get("/api/attendance-logs")
async def get_attendance_logs(unit: Optional[str] = Query(None, max_length=100),
                              shift: Optional[str] = Query(None, max_length=60),
                              date_from: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                              date_to: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                              q: Optional[str] = Query(None, max_length=200)):
    """Lịch sử điểm danh, ghép thêm thông tin bài học lấy từ thời khoá biểu.

    Biên bản chỉ lưu những gì lõi AI cần. Tên bài, giáo viên, loại huấn luyện
    nằm ở ca; ghép lúc đọc thì bản ghi cũ cũng hiện đủ, khỏi phải vá dữ liệu.
    """
    logs = read_json_list(data_path / "attendance_logs.json")
    schedules = {s["id"]: normalize_schedule(s)
                 for s in read_json_list(schedules_file) if s.get("id")}

    enriched = []
    for log in logs:
        sch = schedules.get(log.get("schedule_id"), {})
        enriched.append({
            **log,
            "lesson_name": log.get("lesson_name") or sch.get("lesson_name", ""),
            "instructor": log.get("instructor") or sch.get("instructor", ""),
            "field": log.get("field") or sch.get("field", ""),
            "class_name": log.get("class_name") or sch.get("class_name", ""),
            "training_type": log.get("training_type") or sch.get("training_type", ""),
            "start_time": sch.get("start_time", ""),
            "end_time": sch.get("end_time", ""),
        })

    if unit and unit not in ("all", "Tất cả đơn vị"):
        enriched = [l for l in enriched if l.get("unit") == unit]
    if shift and shift not in ("all", "Tất cả ca"):
        enriched = [l for l in enriched if l.get("shift") == shift]

    def day_of(log):
        return log.get("date_iso") or str(log.get("started_at", ""))[:10]

    if date_from:
        enriched = [l for l in enriched if day_of(l) >= date_from]
    if date_to:
        enriched = [l for l in enriched if day_of(l) <= date_to]

    needle = (q or "").strip().lower()
    if needle:
        enriched = [l for l in enriched if needle in (
            f"{l.get('lesson_name', '')} {l.get('schedule_name', '')} "
            f"{l.get('shift', '')} {l.get('unit', '')} {l.get('instructor', '')}").lower()]

    _enrich_attendance_table_military_id(enriched)
    return {"status": "success", "data": enriched}


def _enrich_attendance_table_military_id(logs: List[dict]) -> None:
    """Ghi kèm ``military_id`` cho bảng điểm danh (``log["attendance"]``, mỗi
    dòng ôm một bản sao ``person``) khi quân nhân đó đăng ký chưa có/thiếu số
    hiệu LÚC buổi đó diễn ra — tra theo ``person_id`` trong CSDL khuôn mặt
    HIỆN TẠI, KHÔNG viết lại file ``attendance_logs.json`` đã lưu."""
    need_ids = {
        item["person"]["id"] for log in logs for item in (log.get("attendance") or [])
        if item.get("person", {}).get("id") and not item["person"].get("military_id")
    }
    if not need_ids:
        return
    lookup = {p["id"]: p.get("military_id") for p in face_engine.get_registered_faces()
             if p.get("id") in need_ids}
    for log in logs:
        for item in log.get("attendance") or []:
            person = item.get("person") or {}
            if person.get("id") and not person.get("military_id") and person["id"] in lookup:
                person["military_id"] = lookup[person["id"]]


# ----------------- Roll-call (Điểm danh) Endpoints -----------------

@app.post("/api/attendance/start")
async def start_attendance(schedule_id: Optional[str] = Query(None, max_length=100),
                           window_mins: Optional[int] = Query(None, ge=1, le=1440),
                           _qtht=Depends(require_qtht)):
    """Mở phiên điểm danh ngay lập tức, không chờ tới giờ ca."""
    now = clock.now()
    runtime = _first_runtime()
    if runtime is None:
        raise HTTPException(status_code=409, detail="Chưa có camera nào đang chạy")
    attendance = runtime.attendance

    if attendance.session is not None:
        if not attendance.session.is_due(now):
            return {"status": "error", "message": "Đang có phiên điểm danh chạy dở"}
        # Phiên cũ đã quá giờ mà chưa chốt (luồng video không chạy) -> bỏ đi
        attendance.cancel_session()

    session = attendance.start_manual(now, schedule_id=schedule_id, window_mins=window_mins)
    return {
        "status": "success",
        "message": f"Đã mở phiên điểm danh {session.window_mins} phút cho {session.schedule.get('unit', 'toàn đơn vị')}",
        "data": attendance.status(now)
    }


@app.post("/api/attendance/cancel")
async def cancel_attendance(_qtht=Depends(require_qtht)):
    """Huỷ phiên điểm danh đang mở, không ghi biên bản."""
    runtime = _first_runtime()
    attendance = runtime.attendance if runtime else None
    if attendance is None or attendance.session is None:
        return {"status": "success", "message": "Không có phiên điểm danh nào đang mở"}
    attendance.cancel_session()
    return {"status": "success", "message": "Đã huỷ phiên điểm danh"}


@app.get("/api/attendance/status")
async def attendance_status():
    """Trạng thái phiên điểm danh hiện tại."""
    runtime = _first_runtime()
    if runtime is None:
        return {"status": "success", "data": {"active": False}}
    return {"status": "success", "data": runtime.attendance.status(clock.now())}


# ----------------- Video & Stream Controls -----------------

@app.post("/api/start")
async def start_processing(
    background_tasks: BackgroundTasks,
    mode: str = Query("video", pattern="^(video|rtsp)$"),
    rtsp_url: Optional[str] = Query(None, max_length=2000),
    _qtht=Depends(require_qtht),
):
    """Route cũ: bật camera mặc định bằng nguồn vừa tải lên hoặc URL RTSP."""
    global current_video_path

    if mode == "rtsp":
        if not rtsp_url:
            return {"status": "error", "message": "RTSP URL is required"}
        reason = security.validate_source_uri(rtsp_url, "rtsp")  # SSRF / exec: (CWE-918)
        if reason:
            raise HTTPException(status_code=422, detail=f"rtsp_url: {reason}")
        current_video_path = rtsp_url
    else:
        if current_video_path is None:
            return {"status": "error", "message": "No video uploaded"}
        if "://" in current_video_path or not os.path.exists(current_video_path):
            return {"status": "error", "message": "Video file not found. Please upload again."}

    if is_camera_running(CAMERA_ID):
        return {"status": "success", "message": "Already processing"}

    cameras = _load_cameras()
    camera = next((c for c in cameras if c["id"] == CAMERA_ID), None) or {
        "id": CAMERA_ID, "name": CAMERA_NAME, "target_fps": 5}
    camera = {**camera, "source_uri": current_video_path}

    # CameraRuntime() nạp model YOLO — việc chặn, đẩy sang luồng khác để không
    # treo cả server trong lúc nạp (xem v1_start_camera).
    runtime = await asyncio.to_thread(CameraRuntime, camera)
    runtimes[CAMERA_ID] = runtime
    background_tasks.add_task(_run_camera, runtime)

    return {
        "status": "success",
        "message": "Processing started in background",
        "mode": mode,
        "video_path": mask_credentials(current_video_path)
    }


@app.post("/api/stop")
async def stop_processing(_qtht=Depends(require_qtht)):
    """Route cũ: dừng mọi camera đang chạy."""
    if not runtimes:
        return {"status": "success", "message": "Not processing"}
    for runtime in list(runtimes.values()):
        runtime.processor.stop()
    return {"status": "success", "message": "Stop request submitted"}


@app.post("/api/upload")
async def upload_video(file: UploadFile = File(...), _qtht=Depends(require_qtht)):
    """Upload a video file for processing."""
    global current_video_path

    uploads_dir = Path("uploads")
    uploads_dir.mkdir(exist_ok=True)

    # Tên tệp do client gửi: bỏ thư mục/ký tự lạ (chống path traversal, CWE-22)
    filepath = security.resolve_within(uploads_dir, security.safe_filename(file.filename, "video.mp4"))

    with open(filepath, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    current_video_path = str(filepath)
    print(f"Video uploaded: {filepath}")

    return {
        "status": "success",
        "message": "Video uploaded successfully",
        "video_path": str(filepath),
        "filename": filepath.name
    }


@app.post("/api/upload_chunk")
async def upload_chunk(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    chunk_index: int = Form(...),
    total_chunks: int = Form(...),
    upload_id: str = Form(...),
    filename: str = Form(...),
    _qtht=Depends(require_qtht),
):
    """Handle chunked file upload for large video files."""
    global current_video_path

    # upload_id/filename do client gửi → không được dùng thẳng làm đường dẫn (CWE-22)
    if not security.is_safe_id(upload_id):
        raise HTTPException(status_code=400, detail="upload_id không hợp lệ")
    if not (0 <= chunk_index < 100_000 and 1 <= total_chunks <= 100_000):
        raise HTTPException(status_code=400, detail="chunk_index/total_chunks ngoài phạm vi")
    filename = security.safe_filename(filename, "video.mp4")
    temp_dir = security.resolve_within(Path("uploads/temp"), upload_id)
    temp_dir.mkdir(parents=True, exist_ok=True)

    chunk_path = temp_dir / f"chunk_{chunk_index}"
    
    with open(chunk_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    received_chunks = len(list(temp_dir.glob("chunk_*")))
    
    if received_chunks == total_chunks:
        uploads_dir = Path("uploads")
        uploads_dir.mkdir(exist_ok=True)
        final_path = security.resolve_within(uploads_dir, filename)
        
        with open(final_path, "wb") as final_file:
            for i in range(total_chunks):
                chunk_p = temp_dir / f"chunk_{i}"
                if not chunk_p.exists():
                     return {
                        "status": "error",
                        "message": f"Missing chunk {i}"
                    }
                with open(chunk_p, "rb") as chunk_f:
                    shutil.copyfileobj(chunk_f, final_file)
        
        shutil.rmtree(temp_dir)
        
        current_video_path = str(final_path)
        print(f"Video fully uploaded: {final_path}")
        
        # Chỉ lưu file và trả đường dẫn. Gán vào camera nào là việc của người
        # dùng — trước đây tự chạy cam_01 nên tải video lên là camera khác cũng
        # bị đổi theo.
        
        return {
            "status": "success",
            "message": "Upload complete, processing started",
            "video_path": str(final_path),
            "filename": filename
        }

    return {
        "status": "partial",
        "message": f"Chunk {chunk_index} received",
        "chunk_index": chunk_index
    }


@app.post("/api/set-baseline")
async def set_baseline(count: int = Query(..., ge=0, le=100_000), _qtht=Depends(require_qtht)):
    """Set the expected baseline count."""
    runtime = _first_runtime()
    if runtime is None:
        raise HTTPException(status_code=409, detail="Chưa có camera nào đang chạy")
    runtime.monitor.set_baseline(count)
    return {
        "status": "success",
        "baseline": count,
        "message": f"Baseline set to {count} persons"
    }


@app.get("/api/time")
async def get_server_time():
    """Giờ máy chủ để giao diện hiển thị trùng với dấu thời gian trên khung hình."""
    return {"status": "success", "server_time": clock.iso(), "timezone": clock.TZ_NAME}


@app.get("/api/status")
async def get_status():
    """Get system monitoring status and registered stats."""
    runtime = _first_runtime()
    status = runtime.monitor.get_status() if runtime else {
        "baseline_count": None, "current_count": 0, "time_below_baseline": None}
    input_mode = "rtsp" if current_video_path and "://" in current_video_path else "video"
    total_registered = len(face_engine.registered_faces)
    return {
        "status": "success",
        **status,
        "video_path": current_video_path,
        "is_processing": any_camera_running(),
        "cameras_running": sorted(runtimes),
        "input_mode": input_mode,
        "total_registered": total_registered
    }


@app.get("/api/alerts")
async def get_alerts(limit: int = Query(50, ge=1, le=1000)):
    """Get alert history."""
    runtime = _first_runtime()
    alerts = runtime.monitor.get_recent_alerts(limit) if runtime else []
    return {
        "status": "success",
        "alerts": alerts
    }


# ----------------- WebSocket Streaming -----------------

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for live frames, recognitions, and alert events.

    Middleware ``require_session`` chỉ bắt scope ``http``, không bắt
    ``websocket`` — phải tự kiểm cookie ở đây, đọc từ handshake qua
    ``websocket.cookies`` (Starlette tự tách từ header ``Cookie``).
    """
    if not security.websocket_origin_ok(websocket) or (auth.AUTH_REQUIRED and auth.verify_session_token(
            websocket.cookies.get(auth.SESSION_COOKIE)) is None):
        await websocket.close(code=1008)
        return

    await websocket.accept()
    active_connections.append(websocket)
    print("WebSocket connection established")

    try:
        if any_camera_running():
            await websocket.send_json({
                "type": "status",
                "message": "Processing in progress",
                "is_processing": True
            })
            for runtime in runtimes.values():
                if runtime.last_frame_data:
                    await websocket.send_json(runtime.last_frame_data)
                 
            first = _first_runtime()
            recent_alerts = first.monitor.get_recent_alerts(20) if first else []
            for alert in reversed(recent_alerts):
                await websocket.send_json({
                    "type": "alert",
                    **alert
                })
        
        while True:
            await websocket.receive_text()
            
    except WebSocketDisconnect:
        print("WebSocket disconnected")
        if websocket in active_connections:
            active_connections.remove(websocket)
    except Exception as e:
        print(f"Error in WebSocket: {e}")
        if websocket in active_connections:
            active_connections.remove(websocket)


# ----------------- API v1: sự kiện, vi phạm giờ giấc, an toàn -----------------
# Theo hợp đồng docs/api/openapi.yaml. Các route /api/* cũ giữ nguyên làm alias
# cho giao diện hiện tại trong lúc chuyển tiếp.


def _enrich_person_military_id(items: List[dict], field: str = "person_military_id",
                                id_field: str = "person_id") -> List[dict]:
    """Ghi kèm số hiệu (``military_id``) cho sự kiện/bản ghi CŨ thiếu trường
    này, tra theo ``person_id`` trong CSDL khuôn mặt HIỆN TẠI — sửa trên bản
    trả về cho client, KHÔNG viết lại file đã lưu (events.json/attendance_logs.json).
    Sự kiện mới đã tự mang theo trường này rồi (xem app/events.py), đây chỉ vá
    cho dữ liệu bắn trước khi có trường đó.
    """
    # Kèm cả từng người trong ``detail.identified`` (biên bản vùng cấm nhiều người)
    nested = [p for i in items for p in ((i.get("detail") or {}).get("identified") or [])
              if isinstance(p, dict)]
    need_ids = {i.get(id_field) for i in items + nested if i.get(id_field) and not i.get(field)}
    if not need_ids:
        return items
    lookup = {p["id"]: p.get("military_id") for p in face_engine.get_registered_faces()
             if p.get("id") in need_ids}
    for i in items + nested:
        if not i.get(field) and i.get(id_field) in lookup:
            i[field] = lookup[i[id_field]]
    return items


def _find_log(session_id: str) -> Optional[dict]:
    return next((l for l in read_json_list(data_path / "attendance_logs.json")
                 if l.get("id") == session_id), None)


def _find_schedule(schedule_id: str) -> Optional[dict]:
    row = next((s for s in read_json_list(data_path / "schedules.json")
                if s.get("id") == schedule_id), None)
    return normalize_schedule(row) if row is not None else None


@app.get("/api/v1/events")
async def v1_list_events(
    type: Optional[str] = Query(None, description="Lọc nhiều loại, ngăn cách bởi dấu phẩy"),
    acked: Optional[bool] = None,
    session_id: Optional[str] = Query(None, max_length=100),
    camera_id: Optional[str] = Query(None, max_length=100),
    occurred_from: Optional[str] = Query(None, max_length=40),
    occurred_to: Optional[str] = Query(None, max_length=40),
    date_from: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="YYYY-MM-DD, so theo giờ hệ thống, bao gồm cả ngày"),
    date_to: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="YYYY-MM-DD, so theo giờ hệ thống, bao gồm cả ngày"),
    zone_rule: Optional[str] = Query(None, description="restricted_area (vùng cấm) | crossing_line (vạch an toàn)"),
    page: int = Query(1, ge=1, le=1_000_000),
    page_size: int = Query(50, ge=1, le=500),
):
    """Lịch sử sự kiện, cũng là nguồn cho thư viện ảnh vi phạm an toàn.

    ``date_from``/``date_to`` là tiện ích cho bộ lọc theo NGÀY (input type=date
    của trình duyệt) — quy về đúng dạng ``occurred_from``/``occurred_to`` mà
    ``list_events`` đang so khớp theo chuỗi ISO, ``date_to`` phải kèm giờ cuối
    ngày mới bao gồm được cả ngày đó (so chuỗi thì "2026-11-04" < "2026-11-04T10:00").
    """
    types = [t.strip() for t in type.split(",")] if type else None
    occurred_from = occurred_from or (f"{date_from}T00:00:00" if date_from else None)
    occurred_to = occurred_to or (f"{date_to}T23:59:59" if date_to else None)
    items, total = events.list_events(
        types=types, acked=acked, session_id=session_id, camera_id=camera_id,
        occurred_from=occurred_from, occurred_to=occurred_to, zone_rule=zone_rule,
        limit=page_size, offset=(max(1, page) - 1) * page_size,
    )
    items = _enrich_person_military_id(items)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@app.get("/api/v1/events/stream")
async def v1_stream_events(type: Optional[str] = Query(None, max_length=200), camera_id: Optional[str] = Query(None, max_length=100),
                           since_event_id: Optional[str] = Query(None, max_length=100)):
    """Kênh sự kiện thời gian thực (SSE). Không chứa khung hình.

    ``since_event_id``: phát lại các sự kiện phát sinh sau mốc đó trước khi
    chuyển sang luồng trực tiếp, để client nối lại sau khi đứt không mất sự kiện.
    """
    types = {t.strip() for t in type.split(",")} if type else None
    queue = events.subscribe()
    backlog = events.since(since_event_id, types=types, camera_id=camera_id) \
        if since_event_id else []

    def matches(event: dict) -> bool:
        if types and event.get("type") not in types:
            return False
        if camera_id and event.get("camera_id") != camera_id:
            return False
        return True

    async def generator():
        try:
            for event in backlog:
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if not matches(event):
                    continue
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        finally:
            events.unsubscribe(queue)

    return StreamingResponse(generator(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/v1/events/{event_id}/ack")
async def v1_ack_event(event_id: str, body: AckInput):
    """Xác nhận đã xử lý một sự kiện. Kết quả được lưu, khác với nút giả trước đây."""
    # Idempotent + atomic in EventStore.ack: a second ack (other tab, double
    # click, stale SSE card, two users at once) returns the stored event.
    result = await asyncio.to_thread(events.ack, event_id, body.acked_by, body.note)
    if result is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự kiện")
    return result


# Clip được chốt ở một task nền CHỜ ĐỦ CLIP_POST_S giây sau sự kiện mới dựng
# (xem VideoProcessor._schedule_event_clip) để có cả khung SAU thời điểm vi
# phạm, không chỉ trước. Sự kiện mới hơn khoảng này mà vẫn chưa có clip thì coi
# là "đang dựng" (pending), KHÔNG phải mất hẳn — cho FE tự thử lại.
EVENT_CLIP_PENDING_S = float(os.environ.get("EVENT_CLIP_PENDING_S", "15"))


def _event_clip_pending(event: dict) -> bool:
    """Sự kiện còn mới (trong khoảng ``EVENT_CLIP_PENDING_S``) nên clip của nó
    có thể vẫn đang được dựng ở task nền, chưa hẳn là không có clip."""
    try:
        occurred = datetime.fromisoformat(event["occurred_at"])
    except (KeyError, ValueError, TypeError):
        return False
    now_aware = datetime.now(occurred.tzinfo) if occurred.tzinfo else clock.now()
    age = (now_aware - occurred).total_seconds()
    return 0 <= age < EVENT_CLIP_PENDING_S


@app.get("/api/v1/events/{event_id}/clip")
async def v1_event_clip(event_id: str, download: int = Query(0, ge=0, le=1)):
    """Đoạn video ~10 giây quanh thời điểm sự kiện.

    File được ghi ngay lúc sự kiện xảy ra nên phải xét đĩa TRƯỚC bộ đệm: bộ đệm
    chỉ nằm trong RAM, hỏi nó trước thì file đã có sẵn cũng không dùng được.
    """
    from app.video_processor import latest_event_clips

    if not security.is_safe_id(event_id):
        raise HTTPException(status_code=404, detail="Sự kiện không có đoạn ghi kèm")
    clip_file = event_snapshots_path / f"{event_id}.mp4"
    if not clip_file.exists():
        # Sự kiện cũ chưa kịp ghi ra file: còn trong bộ đệm thì dựng nốt
        event = events.get(event_id)
        clip_id = (event or {}).get("clip_id")
        frames = latest_event_clips.get(clip_id) if clip_id else None
        if not frames or not events.save_clip(event_id, list(frames)):
            # Chỉ "pending" khi sự kiện CÓ gắn clip_id (nghĩa là có lên lịch dựng
            # clip) mà chưa kịp xong — sự kiện vốn không có clip_id (không định
            # kèm clip) thì báo thiếu hẳn (404) ngay, không bắt FE chờ vô ích.
            if clip_id and event is not None and _event_clip_pending(event):
                return JSONResponse(status_code=202, content={"status": "pending"})
            raise HTTPException(status_code=404, detail="Sự kiện không có đoạn ghi kèm")

    return FileResponse(clip_file, media_type="video/mp4",
                        filename=f"{event_id}.mp4" if download else None)


@app.get("/api/v1/sessions/{session_id}/attendance")
async def v1_session_attendance(session_id: str, violation: Optional[str] = Query(None, max_length=40),
                                q: Optional[str] = Query(None, max_length=200)):
    """Trạng thái tham gia của từng quân nhân: đi chậm / về sớm / không tham gia.

    Nhận cả id biên bản lẫn id ca. Buổi đang diễn ra thì tính trực tiếp từ dấu
    vết hiện diện; buổi đã chốt thì lấy bảng đã lưu trong biên bản.
    """
    # Nhận cả ba dạng: id biên bản, id ca, và "id ca:ngày" (dạng gắn trên sự kiện)
    log = _find_log(session_id)
    schedule_id = log["schedule_id"] if log else session_id.split(":")[0]
    schedule = _find_schedule(schedule_id)
    if schedule is None and log is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy buổi huấn luyện")

    items, summary = [], None
    if schedule is not None:
        roster = face_engine.get_registered_faces(unit=schedule.get("unit"))
        items, summary = schedules_view.attendance_table(schedule, roster, clock.now())

    if not items and log is not None:
        items = log.get("attendance", [])
        summary = log.get("attendance_summary")

    if violation:
        items = [i for i in items if violation in i.get("violations", [])]
    if q:
        needle = q.lower()
        items = [i for i in items
                 if needle in person_label(i["person"]).lower()
                 or needle in str(i["person"].get("military_id", "")).lower()]

    return {
        "session_id": session_id,
        "summary": summary or {"required": 0, "present": 0, "absent": 0, "late": 0, "early_leave": 0},
        "items": items,
    }


ACTIVE_STATES = ("check_start", "running", "check_end")


def _schedule_of_camera(camera_id: str, rows: List[dict]) -> dict:
    """Ca huấn luyện đang gắn với camera: ưu tiên ca đang diễn ra.

    Một camera có thể được nhiều ca dùng trong ngày; ca đang chạy là cái người
    trực cần thấy, không có thì lấy ca đầu tiên theo giờ bắt đầu.
    """
    mine = [r for r in rows if r.get("camera_id") == camera_id]
    if not mine:
        return {}
    running = [r for r in mine if r.get("state") in ACTIVE_STATES]
    if running:
        return running[0]
    return sorted(mine, key=lambda r: r.get("start_time") or "")[0]


@app.get("/api/v1/summary/safety")
async def v1_safety_summary(date: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
    """Dashboard an toàn: trạng thái chung, cảnh báo đang chờ, thư viện ảnh vi phạm.

    ``date`` dạng YYYY-MM-DD; bỏ trống thì lấy toàn bộ lịch sử gần đây.
    """
    recent, total = events.list_events(
        types=["INTRUSION"], limit=50,
        occurred_from=f"{date}T00:00:00" if date else None,
        occurred_to=f"{date}T23:59:59" if date else None,
    )
    pending = [e for e in recent if not e.get("acked")]

    # Chỉ hai mức: còn vi phạm chưa xử lý là báo động, xử lý xong là bình thường.
    # Mức trung gian "có vi phạm đã xử lý" bị bỏ theo yêu cầu nghiệm thu: xong
    # rồi thì không việc gì phải để một cái nhãn vàng treo trên màn suốt ngày.
    state = "danger" if pending else "normal"
    labels = {"danger": "Cảnh báo nguy hiểm", "normal": "Bình thường"}

    # Giao diện hiện bảng danh sách thay vì tường camera, nên mỗi camera phải
    # mang sẵn bài học, loại huấn luyện và trạng thái báo động của riêng nó.
    schedule_rows = schedules_view.schedules_with_state(clock.now())
    cameras = []
    for camera in _load_cameras():
        out = _camera_out(camera)
        schedule = _schedule_of_camera(camera["id"], schedule_rows)
        alarms = [e for e in pending if e.get("camera_id") == camera["id"]]
        out.update({
            "schedule_id": schedule.get("id"),
            "lesson_name": schedule.get("lesson_name") or schedule.get("name") or "",
            "training_type": schedule.get("training_type"),
            "alarm_count": len(alarms),
            "safety_state": "danger" if alarms else "normal",
            "safety_state_label": "Báo động" if alarms else "Bình thường",
        })
        cameras.append(out)

    return {
        "date": date or clock.now().date().isoformat(),
        "state": state,
        "state_label": labels[state],
        "active_intrusion": pending[0] if pending else None,
        "pending_count": len(pending),
        "cameras": cameras,
        "events": recent,
        "total": total,
    }


# Thời khoá biểu là mẫu lặp hằng ngày, nên "lọc theo khoảng thời gian" nghĩa là
# dựng một dòng cho mỗi cặp (ca, ngày). Chặn ở 31 ngày cho khỏi dựng vài nghìn
# dòng khi người dùng gõ nhầm năm.
MAX_RANGE_DAYS = 31


def _range_days(date_from: Optional[str], date_to: Optional[str],
                default_day: str) -> List[str]:
    """Danh sách ngày cần dựng dòng lịch. Không khai khoảng thì chỉ một ngày."""
    if not date_from and not date_to:
        return [default_day]
    try:
        start = date_cls.fromisoformat(date_from or date_to)
        end = date_cls.fromisoformat(date_to or date_from)
    except ValueError:
        return [default_day]
    if end < start:
        start, end = end, start
    span = min((end - start).days, MAX_RANGE_DAYS - 1)
    return [(start + timedelta(days=i)).isoformat() for i in range(span + 1)]


def _time_on_day(day: str, hhmm) -> Optional[datetime]:
    """Ghép 'HH:MM' vào một ngày cụ thể."""
    parts = str(hhmm or "").strip().split(":")
    if len(parts) < 2:
        return None
    try:
        return datetime.combine(date_cls.fromisoformat(day),
                                time_cls(int(parts[0]), int(parts[1])))
    except ValueError:
        return None


def _time_progress(row: dict, day: str, now: datetime) -> dict:
    """Tiến độ theo đồng hồ: đã trôi bao nhiêu phần khung giờ của ca.

    Khác với ``progress_pct`` trong biên bản (tính theo số phút camera thực sự
    quan sát được), cái này chỉ nhìn đồng hồ — màn lịch cần biết 'lớp còn bao
    lâu nữa thì tan', không phải 'camera đã chạy bao lâu'.
    """
    start = _time_on_day(day, row.get("start_time"))
    end = _time_on_day(day, row.get("end_time"))
    if start is None or end is None:
        return {"time_progress_pct": 0.0, "elapsed_minutes": 0,
                "total_minutes": 0, "remaining_minutes": 0}
    if end <= start:
        end += timedelta(days=1)        # ca vắt qua nửa đêm
    total = max(1, int((end - start).total_seconds() // 60))
    elapsed = max(0, min(int((now - start).total_seconds() // 60), total))
    return {
        "time_progress_pct": round(elapsed * 100 / total, 1),
        "elapsed_minutes": elapsed,
        "total_minutes": total,
        "remaining_minutes": total - elapsed,
    }


def _state_on_day(row: dict, day: str, today: str) -> tuple:
    """Trạng thái của ca trong một ngày. Chỉ hôm nay mới có trạng thái sống."""
    if day == today:
        return row.get("state"), row.get("state_label")
    if day < today:
        return "finished", STATE_LABELS["finished"]
    return "upcoming", STATE_LABELS["upcoming"]


@app.get("/api/v1/summary/training")
async def v1_training_summary(training_type: Optional[str] = Query(None, max_length=40),
                              date: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                              date_from: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                              date_to: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                              shift: Optional[str] = Query(None, max_length=60),
                              state: Optional[str] = Query(None, max_length=40),
                              q: Optional[str] = Query(None, max_length=200)):
    """Tổng hợp lịch và tiến độ huấn luyện: chỉ số nhanh + danh sách buổi.

    ``training_type`` tách đào tạo và chiến đấu; bỏ trống thì lấy cả hai.
    ``date_from``/``date_to`` dựng một dòng cho mỗi cặp (ca, ngày) trong khoảng.
    """
    now = clock.now()
    today = now.date().isoformat()
    default_day = date or today
    days = _range_days(date_from, date_to, default_day)

    # Biên bản tra theo (mã ca, ngày) để mỗi dòng lấy đúng buổi của nó
    logs = {}
    for l in read_json_list(data_path / "attendance_logs.json"):
        key = (l.get("schedule_id"), l.get("date_iso") or str(l.get("started_at", ""))[:10])
        logs[key] = l

    needle = (q or "").strip().lower()
    rows = schedules_view.schedules_with_state(now)

    sessions, running, required_total, violations = [], 0, 0, 0
    active_cameras = set()
    for day in days:
        for row in rows:
            # Ca chỉ hiện vào ngày nó thật sự diễn ra; khai trống thì lặp mọi ngày
            if not schedule_runs_on(row, date_cls.fromisoformat(day)):
                continue
            if training_type and row.get("training_type") != training_type:
                continue
            if shift and row.get("shift") != shift:
                continue
            if needle and needle not in (
                    f"{row.get('name', '')} {row.get('unit', '')} "
                    f"{row.get('lesson_name', '')} {row.get('instructor', '')}").lower():
                continue

            day_state, day_state_label = _state_on_day(row, day, today)
            if state and day_state != state:
                continue

            log = logs.get((row.get("id"), day), {})
            checks = log.get("checks", {})
            summary = log.get("attendance_summary") or {}
            required = log.get("required", row.get("required_count") or 0)
            camera_id = row.get("camera_id") or CAMERA_ID

            live_present = 0
            if day == today and day_state in ACTIVE_STATES:
                running += 1
                active_cameras.add(camera_id)
                live_present = _live_count(camera_id)

            required_total += required or 0
            violation_count = (summary.get("absent", 0) + summary.get("late", 0)
                               + summary.get("early_leave", 0))
            violations += violation_count

            sessions.append({
                "id": log.get("id", f"{row.get('id')}:{day}"),
                "schedule_id": row.get("id"),
                "day": day,
                "date": day,
                "name": row.get("name", ""),
                "shift": row.get("shift", ""),
                "unit": row.get("unit", ""),
                "training_type": row.get("training_type"),
                "camera_id": camera_id,
                # Khung giờ và thông tin bài học: màn lịch cần hiển thị giống hệt
                # màn cấu hình, không thì hai nơi nhìn vào cùng một ca lại khác.
                "start_time": row.get("start_time"),
                "end_time": row.get("end_time"),
                "check_window_mins": row.get("check_window_mins"),
                "lesson_name": row.get("lesson_name"),
                "instructor": row.get("instructor"),
                "field": row.get("field"),
                "class_name": row.get("class_name"),
                "state": day_state,
                "state_label": day_state_label,
                "required": required,
                "present_start": checks.get("start", {}).get("present", 0),
                "present_end": checks.get("end", {}).get("present", 0),
                "live_present": live_present,
                "actual_minutes": log.get("actual_minutes", 0),
                "scheduled_minutes": log.get("scheduled_minutes", 0),
                "progress_pct": log.get("progress_pct", 0.0),
                "violation_count": violation_count,
                # Ca đã qua mà không có biên bản: camera không chạy trong cửa sổ
                # điểm danh. Giao diện cần biết để báo đúng, không nói "chưa diễn ra".
                "has_record": bool(log),
                **_time_progress(row, day, now),
            })

    progress_values = [s["progress_pct"] for s in sessions if s["progress_pct"]]
    all_cameras = _load_cameras()
    return {
        "date": default_day,
        "date_from": days[0],
        "date_to": days[-1],
        "training_type": training_type,
        "stats": {
            "running_sessions": running,
            "present_total": sum(_live_count(cid) for cid in active_cameras),
            "required_total": required_total,
            "violation_total": violations,
            "cameras_online": sum(1 for c in all_cameras if _camera_status(c) == "online"),
            "cameras_total": len(all_cameras),
            "overall_progress_pct": round(sum(progress_values) / len(progress_values), 1)
            if progress_values else 0.0,
        },
        "sessions": sessions,
    }



# ----------------- API v1: vùng giám sát -----------------


def _zone_or_404(zone_id: str) -> tuple:
    zones = zone_store.all_zones()
    for index, zone in enumerate(zones):
        if zone.get("id") == zone_id:
            return zones, index
    raise HTTPException(status_code=404, detail="Không tìm thấy vùng giám sát")


def _reject_second_attendance_zone(zones: List[dict], rule: str, skip_id: Optional[str] = None):
    """Mỗi camera chỉ có một vùng đếm quân số; hai vùng thì sĩ số lấy theo vùng nào?"""
    if rule != RULE_ATTENDANCE:
        return
    existing = next((z for z in zones
                     if z.get("rule") == RULE_ATTENDANCE and z.get("id") != skip_id), None)
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Camera đã có vùng đếm quân số '{existing.get('name')}'. "
                   f"Sửa vùng đó hoặc đổi nó sang loại khác trước."
        )


@app.get("/api/v1/cameras/{camera_id}/zones")
async def v1_list_zones(camera_id: str):
    """Các vùng đã cấu hình trên camera."""
    return [z for z in zone_store.all_zones()
            if z.get("camera_id", CAMERA_ID) == camera_id]


@app.post("/api/v1/cameras/{camera_id}/zones", status_code=201)
async def v1_create_zone(camera_id: str, payload: ZoneInput, _qtht=Depends(require_qtht)):
    """Thêm vùng cho camera. Vòng xử lý video áp dụng ngay, không cần khởi động lại."""
    zones = zone_store.all_zones()
    _reject_second_attendance_zone(
        [z for z in zones if z.get("camera_id", CAMERA_ID) == camera_id], payload.rule
    )

    zone = payload.to_record(f"zone_{int(time.time() * 1000)}", camera_id)
    zones.append(zone)
    zone_store.save(zones)
    return zone


@app.patch("/api/v1/zones/{zone_id}")
async def v1_update_zone(zone_id: str, payload: ZonePatch, _qtht=Depends(require_qtht)):
    """Cập nhật vùng. Toàn bộ bản ghi sau khi trộn được kiểm tra lại."""
    zones, index = _zone_or_404(zone_id)
    existing = zones[index]

    try:
        merged = payload.apply_to(existing)
    except ValidationError as e:
        # errors() mặc định kèm object ValueError trong ctx, không serialise được
        raise HTTPException(
            status_code=422,
            detail=e.errors(include_url=False, include_context=False, include_input=False),
        )

    camera_id = existing.get("camera_id", CAMERA_ID)
    _reject_second_attendance_zone(
        [z for z in zones if z.get("camera_id", CAMERA_ID) == camera_id],
        merged.rule, skip_id=zone_id
    )

    zones[index] = merged.to_record(zone_id, camera_id)
    zone_store.save(zones)
    return zones[index]


@app.delete("/api/v1/zones/{zone_id}", status_code=204)
async def v1_delete_zone(zone_id: str, _qtht=Depends(require_qtht)):
    """Xoá vùng khỏi cấu hình."""
    zones, index = _zone_or_404(zone_id)
    zones.pop(index)
    zone_store.save(zones)
    return Response(status_code=204)


# ----------------- API v1: luồng hình -----------------

def _current_jpeg(camera_id: str, overlay: int, stream: bool = False) -> Optional[bytes]:
    from app.video_processor import get_frame
    return get_frame(camera_id, bool(overlay), stream=stream)


MJPEG_KEEPALIVE_S = 5.0


@app.get("/api/v1/cameras/{camera_id}/stream.mjpg")
async def v1_camera_stream(camera_id: str, overlay: int = Query(1, ge=0, le=1), fps: Optional[int] = Query(None, ge=1, le=60)):
    """Luồng hình trực tiếp dạng MJPEG, dùng thẳng trong thẻ <img>.

    Không cần WebSocket, không cần canvas, trình duyệt tự nối lại khi đứt.

    Trước đây mỗi client hỏi lại mỗi ``1/fps`` giây dù chưa chắc có khung mới —
    giờ chờ trên một ``asyncio.Event`` được vòng render đánh thức mỗi lần
    publish, chỉ còn phải "hỏi" khi quá ``MJPEG_KEEPALIVE_S`` mà không có gì mới
    (gửi lại khung cũ để proxy giữa đường không tưởng kết nối đã chết mà đóng).
    """
    _camera_or_404(camera_id)
    if _current_jpeg(camera_id, overlay) is None:
        raise HTTPException(status_code=409, detail="Camera chưa được bật xử lý")

    # Mặc định theo nhịp publish thật (STREAM_FPS), không tự cắt còn 5 fps
    from app import video_processor as _vp
    min_interval = 1.0 / max(1, min(25, fps or _vp.STREAM_FPS))
    boundary = b"--frame\r\n"

    async def generator():
        from app import video_processor as vp
        last_revision = -1
        last_sent_at = 0.0
        while True:
            # Giới hạn tốc độ gửi riêng cho client này (tham số fps), không ảnh
            # hưởng tới nhịp publish thật của camera (STREAM_FPS)
            wait_s = min_interval - (time.monotonic() - last_sent_at)
            if wait_s > 0:
                await asyncio.sleep(wait_s)

            if vp.get_revision(camera_id) == last_revision:
                # Chưa có gì mới: chờ được báo thức, hết hạn thì gửi lại khung
                # cũ làm keepalive thay vì bơm lại đúng khung đã gửi mỗi 1/fps
                try:
                    await asyncio.wait_for(vp.frame_event(camera_id).wait(), timeout=MJPEG_KEEPALIVE_S)
                except asyncio.TimeoutError:
                    pass
                vp.frame_event(camera_id).clear()

            frame = _current_jpeg(camera_id, overlay, stream=True)
            if frame is None:
                break
            last_revision = vp.get_revision(camera_id)
            last_sent_at = time.monotonic()
            yield (boundary + b"Content-Type: image/jpeg\r\n"
                   + f"Content-Length: {len(frame)}\r\n\r\n".encode() + frame + b"\r\n")

    return StreamingResponse(
        generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache, no-store", "X-Accel-Buffering": "no"},
    )


@app.get("/api/v1/cameras/{camera_id}/detections")
async def v1_camera_detections(camera_id: str):
    """Luồng JSON kết quả AI thô (box chuẩn hoá 0..1, không ảnh) cho player.js
    vẽ lên <canvas> — go2rtc chỉ relay bit video, không biết gì về AI, nên lớp
    phủ phải ghép ở trình duyệt từ luồng số liệu riêng này. Dùng SSE (không
    WebSocket) để đi xuyên qua tunnel HTTP đơn giản hơn.
    """
    _camera_or_404(camera_id)
    queue = subscribe_results(camera_id)

    async def generator():
        try:
            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
        finally:
            unsubscribe_results(camera_id, queue)

    return StreamingResponse(generator(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/v1/detections/stream")
async def v1_detections_multi(cameras: str = Query(..., max_length=4000)):
    """Gộp kết quả AI của NHIỀU camera vào MỘT kết nối SSE (?cameras=a,b,c).

    Trình duyệt giới hạn ~6 kết nối HTTP/1.1 mỗi origin; lưới nhiều camera mà
    mỗi ô một SSE riêng sẽ nghẽn cả trang. Mỗi bản tin: {"camera_id", "payload"}.
    """
    ids = list(dict.fromkeys(c for c in cameras.split(",") if c))[:64]
    for cid in ids:
        _camera_or_404(cid)
    queues = {cid: subscribe_results(cid) for cid in ids}

    async def generator():
        out: asyncio.Queue = asyncio.Queue()

        async def pump(cid, q):
            while True:
                await out.put((cid, await q.get()))

        tasks = [asyncio.create_task(pump(cid, q)) for cid, q in queues.items()]
        try:
            while True:
                try:
                    cid, payload = await asyncio.wait_for(out.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps({'camera_id': cid, 'payload': payload}, ensure_ascii=False)}\n\n"
        finally:
            for t in tasks:
                t.cancel()
            for cid, q in queues.items():
                unsubscribe_results(cid, q)

    return StreamingResponse(generator(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/v1/cameras/{camera_id}/snapshot")
async def v1_camera_snapshot(camera_id: str, overlay: int = Query(0, ge=0, le=1), download: int = Query(0, ge=0, le=1)):
    """Ảnh tĩnh khung hình hiện tại: nền để vẽ vùng, và nút chụp nhanh."""
    _camera_or_404(camera_id)

    frame = _current_jpeg(camera_id, overlay)
    if frame is None:
        raise HTTPException(status_code=409, detail="Camera chưa có khung hình nào")

    headers = {"Cache-Control": "no-cache, no-store"}
    if download:
        stamp = clock.now().strftime("%Y%m%d_%H%M%S")
        headers["Content-Disposition"] = f'attachment; filename="{camera_id}_{stamp}.jpg"'
    return Response(content=frame, media_type="image/jpeg", headers=headers)


# ----------------- API v1: camera và thời khoá biểu -----------------
# Hai nhóm này là ĐẦU VÀO của service AI. Tạm thời do chính service quản; khi
# nối vào hệ thống quản lý bên ngoài thì chỉ cần đồng bộ xuống hai file JSON này,
# phần AI không phải sửa gì.

cameras_file = data_path / "cameras.json"
schedules_file = data_path / "schedules.json"


def _load_cameras() -> List[dict]:
    """Danh sách camera. Lần đầu chạy thì tạo sẵn camera mặc định."""
    cameras = read_json_list(cameras_file)
    if not cameras:
        cameras = [{
            "id": CAMERA_ID,
            "code": "CAM-01",
            "name": CAMERA_NAME,
            "source_type": "file",
            "source_uri": "",
            "area_name": "Thao trường số 1",
            "enabled": True,
            "target_fps": 5,
        }]
        write_json_list(cameras_file, cameras)
    return cameras


def _camera_status(camera: dict) -> str:
    """Camera đang chạy xử lý hay không. POC chạy một luồng nên chỉ một camera online."""
    if not camera.get("enabled", True):
        return "disabled"
    return "online" if is_camera_running(camera["id"]) else "offline"


def _live_count(camera_id: str) -> int:
    """Số người camera đang thấy ngay lúc này. Camera chưa chạy thì 0.

    Biên bản điểm danh chỉ có số sau khi cửa sổ điểm danh đóng, nên màn tổng hợp
    phải hỏi thẳng luồng đang chạy mới ra được 'quân số thực tế'.
    """
    runtime = runtimes.get(camera_id)
    if runtime is None:
        return 0
    try:
        return int(runtime.monitor.get_status().get("current_count") or 0)
    except (TypeError, ValueError):
        return 0


def _camera_out(camera: dict) -> dict:
    """Bản ghi trả về giao diện, kèm trạng thái và đường dẫn dựng sẵn. Giấu mật khẩu."""
    out = {
        **camera,
        "status": _camera_status(camera),
        "live_count": _live_count(camera["id"]),
        "stream_url": f"/api/v1/cameras/{camera['id']}/stream.mjpg?overlay=1",
        "snapshot_url": f"/api/v1/cameras/{camera['id']}/snapshot?overlay=0",
    }
    if "source_uri" in out:
        out["source_uri"] = mask_credentials(out["source_uri"])
    if out.get("substream_uri"):
        out["substream_uri"] = mask_credentials(out["substream_uri"])
    return out


def _camera_or_404(camera_id: str) -> tuple:
    cameras = _load_cameras()
    for index, camera in enumerate(cameras):
        if camera.get("id") == camera_id:
            return cameras, index
    raise HTTPException(status_code=404, detail="Không tìm thấy camera")


@app.get("/api/v1/cameras")
async def v1_list_cameras(area_name: Optional[str] = Query(None, max_length=120), status: Optional[str] = Query(None, max_length=40)):
    """Danh sách camera của service."""
    items = [_camera_out(c) for c in _load_cameras()]
    if area_name:
        items = [c for c in items if c.get("area_name") == area_name]
    if status:
        items = [c for c in items if c["status"] == status]
    return {"items": items, "total": len(items), "page": 1, "page_size": len(items)}


@app.get("/api/v1/cameras/{camera_id}")
async def v1_get_camera(camera_id: str):
    cameras, index = _camera_or_404(camera_id)
    return _camera_out(cameras[index])


@app.post("/api/v1/cameras", status_code=201)
async def v1_create_camera(payload: CameraInput, _qtht=Depends(require_qtht)):
    cameras = _load_cameras()
    camera = payload.model_dump()
    camera["id"] = f"cam_{int(time.time() * 1000)}"
    cameras.append(camera)
    write_json_list(cameras_file, cameras)
    # Đẩy nguồn xuống go2rtc ngay, không đợi camera "chạy" — go2rtc chỉ relay
    # bit, không chạy AI, nên không cần bật xử lý AI mới xem được qua go2rtc.
    await asyncio.to_thread(go2rtc.sync_camera, camera)
    return _camera_out(camera)


@app.patch("/api/v1/cameras/{camera_id}")
async def v1_update_camera(camera_id: str, payload: CameraPatch, _qtht=Depends(require_qtht)):
    cameras, index = _camera_or_404(camera_id)
    try:
        merged = payload.apply_to(cameras[index])
    except ValidationError as e:
        raise HTTPException(status_code=422,
                            detail=e.errors(include_url=False, include_context=False,
                                            include_input=False))
    # Nếu source_uri chứa :***@ (mật khẩu bị che), lấy mật khẩu cũ để không mất
    if merged.get("source_uri", "").count(":***@") > 0:
        old_uri = cameras[index].get("source_uri", "")
        if old_uri and "://" in old_uri:
            # Trích xuất mật khẩu từ URI cũ (định dạng scheme://user:pass@host/path)
            match = re.match(r"(.*://[^:/@]+:)([^@]*)(@.*)", old_uri)
            if match:
                old_password = match.group(2)
                merged["source_uri"] = re.sub(
                    r"(.*://[^:/@]+:)\*{3}(@.*)",
                    rf"\1{old_password}\2",
                    merged["source_uri"]
                )
    merged["id"] = camera_id
    cameras[index] = merged
    write_json_list(cameras_file, cameras)
    await asyncio.to_thread(go2rtc.sync_camera, merged)
    return _camera_out(merged)


@app.delete("/api/v1/cameras/{camera_id}", status_code=204)
async def v1_delete_camera(camera_id: str, _qtht=Depends(require_qtht)):
    """Gỡ camera. Vùng giám sát của camera đó bị xoá theo, không để lại rác."""
    cameras, index = _camera_or_404(camera_id)
    if is_camera_running(camera_id):
        raise HTTPException(status_code=409, detail="Camera đang chạy, dừng xử lý trước khi xoá")

    cameras.pop(index)
    write_json_list(cameras_file, cameras)
    await asyncio.to_thread(go2rtc.remove_camera, camera_id)
    zone_store.save([z for z in zone_store.all_zones()
                     if z.get("camera_id", CAMERA_ID) != camera_id])
    return Response(status_code=204)


@app.get("/api/v1/cameras/{camera_id}/clock")
async def v1_camera_clock(camera_id: str, _qtht=Depends(require_qtht)):
    """Đọc giờ camera qua ISAPI và độ lệch so với giờ máy chủ. CHỈ ĐỌC, không
    chỉnh gì (xem ``POST .../clock/sync``)."""
    cameras, index = _camera_or_404(camera_id)
    cached = camera_clock.offset_for(camera_id)
    synced_at = cached.get("synced_at") if cached else None
    try:
        result = await asyncio.to_thread(camera_clock.read, cameras[index])
    except Exception as e:
        # Camera offline/unreachable is an expected state (the UI polls every
        # camera row), so answer 200 with reachable=false instead of a 502.
        print(f"[clock] {camera_id}: {mask_credentials(e)}")
        return {"reachable": False, "offset_s": None, "synced_at": synced_at}
    result["reachable"] = True
    result["synced_at"] = synced_at
    return result


@app.post("/api/v1/cameras/{camera_id}/clock/sync")
async def v1_camera_clock_sync(camera_id: str, _qtht=Depends(require_qtht)):
    """Chỉnh lại giờ camera theo giờ máy chủ (múi +07:00). Lưu XML gốc xuống
    ``data/camera_backup/`` trước khi ghi (xem app/camera_clock.py)."""
    cameras, index = _camera_or_404(camera_id)
    try:
        result = await asyncio.to_thread(camera_clock.sync, cameras[index], str(data_path))
    except Exception as e:
        print(f"[clock] {camera_id}: {mask_credentials(e)}")
        raise HTTPException(status_code=502, detail="Không đồng bộ được giờ camera (xem log máy chủ)")
    result["synced_at"] = clock.iso()
    result["sync_ok"] = result.get("offset_s") is not None and abs(result["offset_s"]) <= camera_clock.DRIFT_THRESHOLD_S
    camera_clock.record_offset(camera_id, result)
    return result


@app.post("/api/v1/cameras/{camera_id}/start", status_code=202)
async def v1_start_camera(camera_id: str, background_tasks: BackgroundTasks,
                          _qtht=Depends(require_qtht)):
    """Bật xử lý AI cho camera, dùng nguồn đã khai trong hồ sơ camera.

    Các camera chạy song song, độc lập nhau: bật camera này không phải tắt
    camera kia.
    """
    cameras, index = _camera_or_404(camera_id)
    camera = cameras[index]

    if not camera.get("enabled", True):
        raise HTTPException(status_code=409, detail="Camera đang bị tắt")
    if is_camera_running(camera_id):
        raise HTTPException(status_code=409, detail="Camera này đang chạy rồi")

    source = camera.get("source_uri") or ""
    if not source:
        raise HTTPException(status_code=422, detail="Camera chưa khai nguồn (source_uri)")
    if "://" not in source and not security.local_media_allowed(source):
        raise HTTPException(status_code=422, detail="Nguồn video phải nằm trong thư mục uploads/ "
                            "(hoặc thư mục khai trong HORUS_MEDIA_DIRS)")
    if "://" not in source and not os.path.exists(source):
        raise HTTPException(status_code=422, detail="Không tìm thấy nguồn video")

    # Thử kết nối trước khi nhận việc. Trước đây route trả 202 rồi luồng nền chết
    # âm thầm: thông báo lỗi chỉ đi qua WebSocket mà giao diện không hề mở, nên
    # người trực chỉ thấy camera tự quay về offline không rõ vì sao.
    # probe_stream() mở socket tới camera và join() thread tới 8s — chạy thẳng
    # trên vòng lặp async thì cả server treo trong lúc đó, mọi request khác (kể
    # cả health-check) phải đợi. Đẩy sang to_thread để vòng lặp vẫn phục vụ
    # được request khác trong lúc chờ.
    if "://" in source:
        from app.video_processor import probe_stream
        reason = await asyncio.to_thread(probe_stream, source)
        if reason:
            events.emit("SYSTEM", f"Không bật được camera {camera.get('name', camera_id)}: {reason}",
                        severity="warning", camera_id=camera_id,
                        camera_name=camera.get("name"),
                        detail={"code": "camera_start_failed"})
            raise HTTPException(status_code=502, detail=reason)

    # CameraRuntime() nạp model YOLO (đọc file + khởi tạo lên CPU/GPU) — cũng là
    # việc chặn, tương tự probe_stream ở trên.
    runtime = await asyncio.to_thread(CameraRuntime, camera)
    runtimes[camera_id] = runtime
    background_tasks.add_task(_run_camera, runtime)
    _set_autostart(camera_id, True)
    return _camera_out(camera)


@app.post("/api/v1/cameras/{camera_id}/stop", status_code=202)
async def v1_stop_camera(camera_id: str, _qtht=Depends(require_qtht)):
    """Dừng riêng camera này, các camera khác vẫn chạy tiếp."""
    cameras, index = _camera_or_404(camera_id)
    runtime = runtimes.get(camera_id)
    if runtime is not None:
        runtime.processor.stop()
    _set_autostart(camera_id, False)
    return _camera_out(cameras[index])


@app.get("/api/v1/schedules")
async def v1_list_schedules(training_type: Optional[str] = Query(None, max_length=40),
                            unit: Optional[str] = Query(None, max_length=100),
                            enabled: Optional[bool] = None):
    """Thời khoá biểu kèm trạng thái vận hành hiện tại của từng ca."""
    rows = schedules_view.schedules_with_state(clock.now())
    if training_type:
        rows = [r for r in rows if r.get("training_type") == training_type]
    if unit:
        rows = [r for r in rows if r.get("unit") == unit]
    if enabled is not None:
        rows = [r for r in rows if bool(r.get("enabled", True)) is enabled]
    return {"items": rows, "total": len(rows), "page": 1, "page_size": len(rows)}


@app.post("/api/v1/schedules", status_code=201)
async def v1_create_schedule(payload: ScheduleInput, _qtht=Depends(require_qtht)):
    schedules = read_json_list(schedules_file)
    schedule = payload.model_dump()
    schedule["id"] = f"sch_{int(time.time() * 1000)}"
    schedules.append(schedule)
    write_json_list(schedules_file, schedules)
    return schedule


@app.get("/api/v1/schedules/{schedule_id}")
async def v1_get_schedule(schedule_id: str):
    row = next((r for r in schedules_view.schedules_with_state(clock.now())
                if r.get("id") == schedule_id), None)
    if row is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy ca")
    return row


@app.patch("/api/v1/schedules/{schedule_id}")
async def v1_update_schedule(schedule_id: str, payload: SchedulePatch, _qtht=Depends(require_qtht)):
    """Sửa ca. Buổi đang chạy không bị ảnh hưởng, cấu hình mới áp cho buổi sau."""
    schedules = read_json_list(schedules_file)
    index = next((i for i, s in enumerate(schedules) if s.get("id") == schedule_id), None)
    if index is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy ca")

    try:
        merged = payload.apply_to(schedules[index])
    except ValidationError as e:
        raise HTTPException(status_code=422,
                            detail=e.errors(include_url=False, include_context=False,
                                            include_input=False))
    merged["id"] = schedule_id
    schedules[index] = merged
    write_json_list(schedules_file, schedules)
    return merged


@app.delete("/api/v1/schedules/{schedule_id}", status_code=204)
async def v1_delete_schedule(schedule_id: str, _qtht=Depends(require_qtht)):
    schedules = read_json_list(schedules_file)
    remaining = [s for s in schedules if s.get("id") != schedule_id]
    if len(remaining) == len(schedules):
        raise HTTPException(status_code=404, detail="Không tìm thấy ca")
    write_json_list(schedules_file, remaining)
    return Response(status_code=204)


@app.get("/api/v1/sessions/{session_id}/checks")
async def v1_session_checks(session_id: str):
    """Các mốc điểm danh và ảnh bằng chứng do camera AI chụp."""
    log = _find_log(session_id)
    if log is None:
        log = next((l for l in read_json_list(data_path / "attendance_logs.json")
                    if l.get("session_id") == session_id), None)
    if log is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy buổi huấn luyện")

    checks = log.get("checks", {})
    return [
        {**checks[phase], "evidence_url": checks[phase].get("evidence")}
        for phase in ("start", "end", "manual") if phase in checks
    ]


# ----------------- API v1: đăng nhập -----------------

SHOW_DEMO_ACCOUNTS = os.environ.get("SHOW_DEMO_ACCOUNTS", "0").strip().lower() not in ("0", "false", "")


@app.post("/api/v1/auth/login")
async def v1_login(body: LoginInput, request: Request, response: Response):
    """Kiểm tra tài khoản, cấp phiên qua cookie HttpOnly ``horus_session``.

    Chặn dò mật khẩu: quá 10 lần sai trong 10 phút theo IP HOẶC theo tên tài
    khoản thì tạm khoá (429) — không tiết lộ ai trong hai điều kiện bị chặn,
    để không giúp kẻ dò biết nên đổi IP hay đổi tài khoản.
    """
    ip_key = f"ip:{_client_ip(request)}"
    user_key = f"user:{(body.username or '').strip().lower()}"
    if auth.is_rate_limited(ip_key) or auth.is_rate_limited(user_key):
        raise HTTPException(status_code=429,
                            detail="Thử sai quá nhiều lần, vui lòng chờ vài phút rồi đăng nhập lại")

    user = auth.authenticate(body.username, body.password)
    if user is None:
        auth.record_failure(ip_key)
        auth.record_failure(user_key)
        raise HTTPException(status_code=401, detail="Sai tài khoản hoặc mật khẩu")

    auth.record_success(ip_key)
    auth.record_success(user_key)
    token = auth.create_session_token(user["username"], user["role"],
                                      auth.token_version_of(user["username"]))
    _set_session_cookie(response, request, token)
    return user


@app.post("/api/v1/auth/logout")
async def v1_logout(response: Response):
    """Xoá phiên đăng nhập hiện tại."""
    response.delete_cookie(auth.SESSION_COOKIE, path="/", httponly=True, samesite="strict")
    return {"status": "success", "message": "Đã đăng xuất"}


@app.get("/api/v1/auth/session")
async def v1_session(request: Request):
    """Trạng thái đăng nhập, LUÔN 200: ``{"authenticated": false}`` hoặc
    ``{"authenticated": true, "user": {...}}``. Giao diện gọi lúc nạp trang
    thay ``/auth/me`` để trình duyệt không in lỗi 401 khi chưa đăng nhập."""
    user = auth.verify_session_token(request.cookies.get(auth.SESSION_COOKIE))
    if user is None:
        return {"authenticated": False}
    return {"authenticated": True, "user": user}


@app.get("/api/v1/auth/me")
async def v1_me(request: Request):
    """Hồ sơ của phiên đang đăng nhập.

    Giao diện gọi route này lúc nạp trang để biết có đăng nhập hay không và
    vai trò là gì — không còn tin ``localStorage`` (phía client tự sửa được,
    không chứng minh được gì về quyền thật).
    """
    user = auth.verify_session_token(request.cookies.get(auth.SESSION_COOKIE))
    if user is None:
        raise HTTPException(status_code=401, detail="Chưa đăng nhập hoặc phiên đã hết hạn")
    return user


@app.post("/api/v1/auth/password")
async def v1_change_password(body: PasswordChangeInput, request: Request, response: Response):
    """Đổi mật khẩu của chính tài khoản đó.

    Vẫn yêu cầu mật khẩu cũ (không chỉ dựa vào phiên) để một phiên bị lộ
    không tự đổi được mật khẩu mà không biết mật khẩu hiện tại.
    """
    current = getattr(request.state, "user", None)
    if current is not None and current["username"] != (body.username or "").strip().lower():
        raise HTTPException(status_code=403, detail="Chỉ đổi được mật khẩu của chính tài khoản đang đăng nhập")

    if not auth.change_password(body.username, body.old_password, body.new_password):
        raise HTTPException(status_code=400, detail="Sai tài khoản hoặc mật khẩu hiện tại")

    # Đổi mật khẩu tăng token_version lên một — cấp lại cookie theo số mới
    # ngay, không thì chính người vừa đổi mật khẩu bị đăng xuất tức thì.
    if current is not None:
        token = auth.create_session_token(current["username"], current["role"],
                                          auth.token_version_of(current["username"]))
        _set_session_cookie(response, request, token)
    return {"status": "success", "message": "Đã đổi mật khẩu"}


@app.patch("/api/v1/auth/profile")
async def v1_update_profile(body: ProfilePatch, request: Request):
    """Đổi tên hiển thị của tài khoản."""
    current = getattr(request.state, "user", None)
    if current is not None and current["username"] != (body.username or "").strip().lower():
        raise HTTPException(status_code=403, detail="Chỉ sửa được hồ sơ của chính tài khoản đang đăng nhập")

    profile = auth.update_profile(body.username, body.display_name)
    if profile is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản")
    return profile


# ----------------- API v1: hệ thống -----------------

@app.get("/api/v1/system/time")
async def v1_system_time():
    """Giờ máy chủ. Giao diện nên đồng bộ theo đây vì mọi mốc điểm danh lấy từ nó."""
    return {"server_time": clock.iso(), "timezone": clock.TZ_NAME}


@app.get("/api/v1/system/config")
async def v1_system_config(request: Request):
    """Cấu hình công khai: player.js chọn go2rtc (WebRTC/MSE) hay rơi về MJPEG,
    và màn đăng nhập có hiện khối "tài khoản demo" hay không.

    Route này CÔNG KHAI (không cần phiên) vì màn đăng nhập cần gọi nó trước
    khi có phiên. Không chứa gì nhạy cảm: không mật khẩu, không URI camera.
    """
    return {
        "go2rtc_enabled": go2rtc.GO2RTC_ENABLED,
        "go2rtc_proxy_base": "/go2rtc",
        # Mật khẩu TURN tạm chỉ cấp khi đã có phiên đăng nhập hợp lệ
        "ice_servers": go2rtc.ice_servers(include_turn=auth.verify_session_token(
            request.cookies.get(auth.SESSION_COOKIE)) is not None),
        "show_demo_accounts": SHOW_DEMO_ACCOUNTS,
    }


@app.get("/api/v1/system/health")
async def v1_system_health():
    """Tình trạng hệ thống, kèm chỉ số vận hành từng camera (fps, độ trễ, số
    lần nối lại…) để theo dõi hiệu năng luồng xem sau khi tách AI/render.
    """
    cameras = _load_cameras()
    running = sum(1 for c in cameras if _camera_status(c) == "online")

    empty_metrics = {
        "capture_fps": 0.0, "ai_fps": 0.0, "infer_ms_p50": 0.0, "infer_ms_p95": 0.0,
        "publish_fps": 0.0, "frame_age_ms": None, "stale": False, "reconnects": 0,
    }
    cam_metrics = {}
    for camera in cameras:
        cam_id = camera["id"]
        runtime = runtimes.get(cam_id)
        metrics = runtime.processor.get_metrics() if runtime is not None else dict(empty_metrics)
        clock_info = camera_clock.offset_for(cam_id)
        metrics["clock_offset_s"] = clock_info.get("offset_s") if clock_info else None
        metrics["clock_synced_at"] = clock_info.get("synced_at") if clock_info else None
        metrics["clock_time_mode"] = clock_info.get("time_mode") if clock_info else None
        cam_metrics[cam_id] = metrics

    return {
        "status": "ok",
        "cameras_running": running,
        "cameras_total": len(cameras),
        "models_loaded": ["yolo-person", "insightface-buffalo_l"],
        "registered_personnel": len(face_engine.registered_faces),
        "pending_events": events.pending_count(),
        "cameras": cam_metrics,
    }
