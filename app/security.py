"""Lớp bảo mật dùng chung: header an toàn, chống CSRF, kiểm đường dẫn / nguồn
camera, và che bí mật trong log.

Gom về một chỗ để (a) nginx và cổng 8199 (truy cập thẳng) trả cùng một bộ
header, (b) test được độc lập, (c) quy tắc kiểm đầu vào (SSRF, path traversal)
chỉ có một bản. Xem docs/security/ATTT-tu-scan-*.md để biết từng quy tắc đối
ứng với mục nào của Checkmarx / AppScan.
"""

import ipaddress
import os
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Iterable, Optional

from starlette.requests import HTTPConnection

# ----------------------------------------------------------------- header an toàn

# CSP chặt: không script/style nội tuyến trong thẻ <script>/<style> (giao diện
# chỉ nạp /static/*.js, /static/*.css cùng gốc). Thuộc tính style="..." vẫn
# được (style-src-attr) vì giao diện dùng nhiều; script-src-attr 'none' —
# onclick="..." không chạy được, static/csp-events.js dựng lại cơ chế đó bằng
# uỷ quyền sự kiện (không dùng eval). Mọi tài nguyên cùng gốc, KHÔNG CDN (LAN
# không có Internet): font tự host ở /static/fonts.
# connect-src chỉ 'self': CSP3 cho phép 'self' khớp cả ws:/wss: cùng gốc (Chrome/Firefox/Safari>=15.4); không dùng ws: wss:
# (WebRTC/MSE của go2rtc đi qua WebSocket /go2rtc/api/ws; ZAP báo 'CSP wildcard directive' nếu có ws:).
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "script-src-attr 'none'",
    "style-src 'self'",
    "style-src-attr 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "media-src 'self' blob:",
    "font-src 'self'",
    "connect-src 'self' blob:",
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])

# COEP: credentialless (không phải require-corp) — mọi tài nguyên đã cùng gốc
# nên cả hai đều chạy; credentialless không làm hỏng tài nguyên không có CORP
# nếu sau này có nguồn ngoài. Safari chưa hỗ trợ thì bỏ qua header (không lỗi).
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "credentialless",
    "Cross-Origin-Resource-Policy": "same-origin",
    # camera=(self): trang tự chụp ảnh khuôn mặt từ webcam của máy người dùng
    "Permissions-Policy": "camera=(self), microphone=(), geolocation=(), payment=(), usb=()",
}

HSTS = "max-age=31536000"

# Dữ liệu có thể chứa ảnh/hồ sơ quân nhân: không để trình duyệt/proxy giữ lại
NO_STORE_PREFIXES = ("/api/", "/data/", "/alerts", "/go2rtc/", "/ws")


def peer_is_local(conn: HTTPConnection) -> bool:
    peer = conn.client.host if conn.client else ""
    return peer in ("127.0.0.1", "::1")


def is_https(conn: HTTPConnection) -> bool:
    """Trình duyệt thật sự nói https? Chỉ tin X-Forwarded-Proto khi kết nối đến
    từ proxy cùng máy (nginx/frpc); truy cập thẳng :8199 không tự khai được."""
    if conn.url.scheme in ("https", "wss"):
        return True
    if peer_is_local(conn):
        return conn.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"
    return False


def apply_security_headers(headers, path: str, https: bool) -> None:
    """Gắn header an toàn vào ``headers`` (MutableHeaders của Starlette)."""
    for name, value in SECURITY_HEADERS.items():
        headers[name] = value
    if https:
        headers["Strict-Transport-Security"] = HSTS
    if path.startswith(NO_STORE_PREFIXES) or path == "/":
        # no-transform: proxies/CDNs (e.g. the Cloudflare tunnel used for remote
        # tests) must not rewrite the page or inject scripts such as the
        # Web Analytics beacon, which the CSP would then block.
        headers["Cache-Control"] = "no-store, no-transform"
        headers["Pragma"] = "no-cache"
    elif headers.get("content-type", "").startswith("text/html"):
        headers["Cache-Control"] = "no-cache, no-transform"
    # Không lộ phần mềm máy chủ
    if "server" in headers:
        del headers["server"]


# ----------------------------------------------------------------- CSRF

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "xmlhttprequest"


def origin_matches_host(origin: str, host: Optional[str]) -> bool:
    if not origin or origin == "null" or not host:
        return False
    try:
        return urllib.parse.urlsplit(origin).netloc.lower() == host.lower()
    except ValueError:
        return False


def csrf_violation(method: str, headers) -> Optional[str]:
    """Lý do từ chối nếu request thay đổi dữ liệu mà không chứng minh được đến
    từ chính giao diện (cùng gốc). Trả ``None`` nếu hợp lệ.

    Ba lớp (cookie phiên đã SameSite=Strict, đây là lớp thứ hai):
      1. Sec-Fetch-Site: cross-site/same-site khác gốc → chặn;
      2. Origin có mặt thì phải trùng Host;
      3. bắt buộc header ``X-Requested-With: XMLHttpRequest`` — form HTML hay
         ``<img>`` của trang khác không thể tự gắn header tuỳ biến, và trang
         khác dùng fetch() thì bị CORS preflight chặn (app không bật CORS).
    """
    if method.upper() in SAFE_METHODS:
        return None
    site = headers.get("sec-fetch-site", "").lower()
    if site in ("cross-site", "same-site"):
        return "Yêu cầu từ trang khác gốc bị chặn (CSRF)"
    origin = headers.get("origin")
    if origin is not None and not origin_matches_host(origin, headers.get("host")):
        return "Origin không khớp (CSRF)"
    if headers.get(CSRF_HEADER, "").strip().lower() != CSRF_VALUE:
        return "Thiếu header X-Requested-With: XMLHttpRequest (CSRF)"
    return None


def websocket_origin_ok(conn: HTTPConnection) -> bool:
    """Chống Cross-Site WebSocket Hijacking: trình duyệt luôn gửi Origin khi mở
    WebSocket, mà cookie phiên tự đính kèm — Origin lạ thì từ chối. Client
    không phải trình duyệt (không có Origin) vẫn phải qua kiểm cookie."""
    origin = conn.headers.get("origin")
    return origin is None or origin_matches_host(origin, conn.headers.get("host"))


# ----------------------------------------------------------------- đường dẫn (CWE-22)

_SAFE_NAME_RE = re.compile(r"[^\w.\-]", re.UNICODE)


def safe_filename(name: str, default: str = "file") -> str:
    """Tên tệp an toàn: chỉ lấy phần cuối, bỏ ký tự lạ, không bắt đầu bằng dấu chấm."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = _SAFE_NAME_RE.sub("_", base).lstrip(".")
    return base[:150] or default


_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,100}$")


def is_safe_id(value: str) -> bool:
    return bool(value) and bool(_SAFE_ID_RE.match(value))


def resolve_within(base: Path, *parts: str) -> Path:
    """``base/parts`` đã resolve, ép phải nằm trong ``base`` — nếu không thì ``ValueError``."""
    base_r = Path(base).resolve()
    target = base_r.joinpath(*parts).resolve()
    if target != base_r and not target.is_relative_to(base_r):
        raise ValueError("Đường dẫn nằm ngoài thư mục cho phép")
    return target


def media_roots() -> list:
    """Thư mục được phép chứa video nguồn kiểu "file": uploads/ (mặc định) và
    các thư mục khai thêm trong HORUS_MEDIA_DIRS (phân tách bằng dấu ':')."""
    roots = [Path("uploads").resolve()]
    for extra in os.environ.get("HORUS_MEDIA_DIRS", "").split(":"):
        if extra.strip():
            roots.append(Path(extra.strip()).resolve())
    return roots


def local_media_allowed(path: str) -> bool:
    try:
        target = Path(path).resolve()
    except (OSError, RuntimeError):
        return False
    return any(target.is_relative_to(r) for r in media_roots())


# ----------------------------------------------------------------- SSRF (CWE-918)

ALLOWED_SOURCE_SCHEMES = ("rtsp", "rtsps", "http", "https")
# Cổng dịch vụ nội bộ của chính máy này: không cho "camera" trỏ vào đó
# (go2rtc API 1984, RTSP restream 18554, WebRTC 8555, ứng dụng 8199, nginx 80/443)
INTERNAL_PORTS = {80, 443, 1984, 8199, 8555, 18554}


def internal_ports() -> set:
    """Cổng mặc định + cổng thật đang cấu hình qua biến môi trường (compose đổi được)."""
    ports = set(INTERNAL_PORTS)
    for name in ("HORUS_PORT", "GO2RTC_API_PORT", "GO2RTC_WEBRTC_PORT", "GO2RTC_RTSP_PORT"):
        if os.environ.get(name, "").isdigit():
            ports.add(int(os.environ[name]))
    try:
        port = urllib.parse.urlsplit(os.environ.get("GO2RTC_URL", "")).port
        if port:
            ports.add(port)
    except ValueError:
        pass
    return ports
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")


def validate_source_uri(uri: str, source_type: str = "rtsp") -> Optional[str]:
    """Kiểm địa chỉ nguồn camera. Trả ``None`` nếu hợp lệ, ngược lại là lý do.

    - Chỉ rtsp/rtsps/http/https (go2rtc còn hiểu ``exec:``, ``ffmpeg:``,
      ``file:`` … — cho phép là chạy lệnh/đọc tệp tuỳ ý trên máy);
    - không loopback tới cổng dịch vụ nội bộ, không link-local (169.254.x.x —
      siêu dữ liệu đám mây), không 0.0.0.0, không multicast;
    - nguồn "file"/"webcam" không phải URL: không được có scheme.
    """
    uri = (uri or "").strip()
    if not uri:
        return "Nguồn trống"
    if any(ord(c) < 32 for c in uri):
        return "Nguồn chứa ký tự điều khiển"

    if "://" not in uri:
        # đường dẫn tệp hoặc chỉ số webcam; "exec:..." / "ffmpeg:..." có scheme không "//"
        if _SCHEME_RE.match(uri) and not re.match(r"^[A-Za-z]:[\\/]", uri):
            return "Nguồn có scheme không được hỗ trợ (chỉ rtsp, rtsps, http, https)"
        if source_type == "rtsp":
            return "Nguồn rtsp phải là URL đầy đủ"
        return None

    try:
        parts = urllib.parse.urlsplit(uri)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return "Địa chỉ nguồn không hợp lệ"
    if parts.scheme.lower() not in ALLOWED_SOURCE_SCHEMES:
        return "Scheme không được hỗ trợ (chỉ rtsp, rtsps, http, https)"
    if not host:
        return "Thiếu máy chủ trong địa chỉ nguồn"
    if source_type in ("file", "webcam"):
        return "Nguồn file/webcam không được là URL"

    h = host.lower()
    if h in ("localhost", "ip6-localhost"):
        ip = ipaddress.ip_address("127.0.0.1")
    else:
        try:
            ip = ipaddress.ip_address(h)
        except ValueError:
            return None  # tên máy (DNS nội bộ của đơn vị) — không phân giải ở đây
    if ip.is_unspecified or ip.is_link_local or ip.is_multicast:
        return "Địa chỉ nguồn không được là 0.0.0.0, link-local hoặc multicast"
    eff_port = port or {"http": 80, "https": 443, "rtsp": 554, "rtsps": 322}[parts.scheme.lower()]
    if ip.is_loopback and eff_port in internal_ports():
        return "Nguồn không được trỏ vào dịch vụ nội bộ của máy chủ"
    return None


# ----------------------------------------------------------------- che bí mật trong log (CWE-532)

_REDACTIONS = [
    (re.compile(r"(://[^:/@\s\"']+):[^@\s\"']*@"), r"\1:***@"),
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|token|authorization)(\"?\s*[=:]\s*\"?)[^\s\"',&}]+"),
     r"\1\2***"),
    (re.compile(r"(?i)(horus_session=)[^\s;\"']+"), r"\1***"),
]


def redact(text: str) -> str:
    for pattern, repl in _REDACTIONS:
        text = pattern.sub(repl, text)
    return text


class _RedactingStream:
    def __init__(self, stream):
        self._stream = stream

    def write(self, data):
        return self._stream.write(redact(data) if isinstance(data, str) else data)

    def __getattr__(self, name):
        return getattr(self._stream, name)


def install_log_redaction() -> None:
    """Mọi thứ in ra stdout/stderr (kể cả log uvicorn, thông báo lỗi cv2/ffmpeg)
    đi qua bộ lọc che ``rtsp://user:mật_khẩu@`` và các cặp password=/token=."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if not isinstance(stream, _RedactingStream):
            setattr(sys, name, _RedactingStream(stream))


# ----------------------------------------------------------------- lỗi trả cho client

def sanitize_validation_errors(errors: Iterable[dict]) -> list:
    """Giữ vị trí + thông báo + loại lỗi; bỏ ``input``/``ctx`` (dội lại dữ liệu
    người gửi, có thể chứa mật khẩu)."""
    return [{"loc": list(e.get("loc", ())), "msg": str(e.get("msg", "")), "type": e.get("type", "")}
            for e in errors]
