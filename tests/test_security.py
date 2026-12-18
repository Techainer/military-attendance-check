"""Kiểm các biện pháp bảo mật rút ra từ tự scan Checkmarx/AppScan
(docs/security/ATTT-tu-scan-*.md): header an toàn, cookie, CSRF, path traversal,
SSRF/exec: qua nguồn camera, lỗi không lộ chi tiết, WebSocket Origin, che bí mật
trong log, và danh sách hàm cho phép của static/security.js.
"""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

import app.api as api
import app.auth as auth
from app import security
from auth_helper import CSRF, login_as

# Thông tin đăng nhập camera giả.
CAM_SECRET = "Zq7xKf2"
CAM_CRED = f"admin:{CAM_SECRET}"
failures = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"   {extra}" if extra and not cond else ""))
    if not cond:
        failures.append(name)


XRW = CSRF
client = TestClient(api.app, headers=XRW)
login_as(client, "qtht")

print("\n[1] Header an toàn trên mọi phản hồi")
anon = TestClient(api.app)
for label, resp in [("trang chủ", anon.get("/")), ("API 401", anon.get("/api/v1/cameras")),
                    ("health", anon.get("/api/v1/system/health")),
                    ("static", anon.get("/static/app.js")), ("404", anon.get("/khong-co"))]:
    h = resp.headers
    check(f"{label}: CSP có script-src 'self', frame-ancestors 'none', object-src 'none'",
          all(x in h.get("content-security-policy", "")
              for x in ("script-src 'self'", "frame-ancestors 'none'", "object-src 'none'")))
    check(f"{label}: nosniff + Referrer-Policy + X-Frame-Options DENY",
          h.get("x-content-type-options") == "nosniff" and h.get("referrer-policy") == "same-origin"
          and h.get("x-frame-options") == "DENY")
    check(f"{label}: COOP/COEP/CORP + Permissions-Policy",
          h.get("cross-origin-opener-policy") == "same-origin"
          and h.get("cross-origin-embedder-policy") in ("credentialless", "require-corp")
          and h.get("cross-origin-resource-policy") == "same-origin"
          and "microphone=()" in h.get("permissions-policy", ""))
    check(f"{label}: không có HSTS trên http", "strict-transport-security" not in h)
csp = anon.get("/").headers["content-security-policy"]
check("CSP không cho unsafe-inline/unsafe-eval ở script-src", "script-src 'self';" in csp and "unsafe-eval" not in csp)
check("CSP không có nguồn ngoài (http(s)://...)", not re.search(r"https?://", csp))
check("/ và /api/* không cho đệm, cấm proxy sửa nội dung (no-store, no-transform)",
      anon.get("/").headers.get("cache-control") == "no-store, no-transform"
      and anon.get("/api/v1/cameras").headers.get("cache-control") == "no-store, no-transform")
check("static vẫn kiểm lại bằng ETag (no-cache)", "no-cache" in anon.get("/static/app.js").headers.get("cache-control", ""))
check("không lộ header server", "server" not in anon.get("/").headers)

https_client = TestClient(api.app, base_url="https://testserver")
check("HSTS khi truy cập https", "max-age=" in https_client.get("/").headers.get("strict-transport-security", ""))

check("/docs và /redoc (nạp CDN) mặc định tắt", client.get("/docs").status_code == 404 and client.get("/redoc").status_code == 404)

print("\n[2] Cookie phiên")
auth.reload_users()
rl = TestClient(api.app, headers=XRW)
r = rl.post("/api/v1/auth/login", json={"username": "cbqh", "password": "cbqh@2026"})
cookie = r.headers.get("set-cookie", "")
check("đăng nhập 200", r.status_code == 200, str(r.status_code))
check("cookie HttpOnly + SameSite=Strict", "HttpOnly" in cookie and "samesite=strict" in cookie.lower(), cookie[:120])
check("http thường: không Secure (nếu Secure thì trình duyệt không gửi lại qua http)", "secure" not in cookie.lower())
r = TestClient(api.app, base_url="https://testserver", headers=XRW).post(
    "/api/v1/auth/login", json={"username": "cbqh", "password": "cbqh@2026"})
check("https: cookie có Secure", "secure" in r.headers.get("set-cookie", "").lower())


class _Conn:
    def __init__(self, host, proto, scheme="http"):
        from starlette.requests import Request
        self.req = Request({"type": "http", "scheme": scheme, "server": ("x", 80), "path": "/",
                            "query_string": b"", "client": (host, 1234),
                            "headers": [(b"x-forwarded-proto", proto.encode())] if proto else []})


check("X-Forwarded-Proto: https từ proxy cùng máy được tin", security.is_https(_Conn("127.0.0.1", "https").req))
check("X-Forwarded-Proto: https từ máy lạ KHÔNG được tin", not security.is_https(_Conn("10.1.2.3", "https").req))

print("\n[3] CSRF")
nohdr = TestClient(api.app)  # không header tuỳ biến
login_as(nohdr.__class__(api.app, headers=XRW), "qtht")  # đảm bảo tài khoản tồn tại
nohdr.cookies.set(auth.SESSION_COOKIE, client.cookies.get(auth.SESSION_COOKIE))
r = nohdr.post("/api/v1/auth/logout")
check("POST có cookie hợp lệ nhưng thiếu X-Requested-With -> 403", r.status_code == 403, str(r.status_code))
r = nohdr.post("/api/v1/auth/login", json={"username": "cbqh", "password": "cbqh@2026"})
check("đăng nhập thiếu header cũng bị chặn (login CSRF) -> 403", r.status_code == 403, str(r.status_code))
r = nohdr.delete("/api/v1/zones/zone_khong_co")
check("DELETE thiếu header -> 403", r.status_code == 403, str(r.status_code))
r = client.post("/api/v1/auth/logout", headers={"Origin": "http://evil.example"})
check("Origin khác Host -> 403", r.status_code == 403, str(r.status_code))
r = client.post("/api/v1/auth/logout", headers={"Sec-Fetch-Site": "cross-site"})
check("Sec-Fetch-Site: cross-site -> 403", r.status_code == 403, str(r.status_code))
r = nohdr.get("/api/v1/cameras")
check("GET không cần header (không đổi dữ liệu)", r.status_code == 200, str(r.status_code))
r = client.post("/api/v1/auth/logout", headers={"Origin": "http://testserver"})
check("Origin trùng Host + có header -> 200", r.status_code == 200, str(r.status_code))
login_as(client, "qtht")

print("\n[4] Path traversal (tải lên)")
up = ROOT / "uploads"
outside = ROOT / "evil_upload.mp4"
r = client.post("/api/upload", files={"file": ("../evil_upload.mp4", b"x", "video/mp4")})
check("tên tệp ../ không ghi ra ngoài uploads/", not outside.exists() and r.status_code == 200, r.text[:150])
check("tên tệp được rút gọn về evil_upload.mp4 trong uploads/",
      r.status_code == 200 and (up / "evil_upload.mp4").exists())
(up / "evil_upload.mp4").unlink(missing_ok=True)
r = client.post("/api/upload", files={"file": ("..\\..\\x.mp4", b"x", "video/mp4")})
check("tên tệp kiểu Windows ..\\ cũng bị rút gọn", r.status_code == 200 and not (ROOT.parent / "x.mp4").exists())
for f in up.glob("*x.mp4"):
    f.unlink()
r = client.post("/api/upload_chunk", files={"file": ("c", b"x")},
                data={"chunk_index": 0, "total_chunks": 1, "upload_id": "../../../tmp/zz", "filename": "a.mp4"})
check("upload_id có ../ bị từ chối 400", r.status_code == 400, str(r.status_code))
r = client.post("/api/upload_chunk", files={"file": ("c", b"x")},
                data={"chunk_index": 0, "total_chunks": 1, "upload_id": "idhople1", "filename": "../../zz.mp4"})
check("filename có ../ trong upload_chunk không thoát khỏi uploads/",
      r.status_code == 200 and not (ROOT.parent / "zz.mp4").exists() and (up / "zz.mp4").exists(), r.text[:150])
(up / "zz.mp4").unlink(missing_ok=True)
check("safe_filename bỏ thư mục và dấu chấm đầu",
      security.safe_filename("../../.bashrc") == "bashrc" and security.safe_filename("a/b\\c.mp4") == "c.mp4")
try:
    security.resolve_within(up, "..", "x")
    check("resolve_within chặn ../", False)
except ValueError:
    check("resolve_within chặn ../", True)
r = client.get("/api/v1/events/..%2f..%2fetc%2fpasswd/clip")
check("clip với id lạ -> 404, không đọc tệp ngoài", r.status_code == 404, str(r.status_code))
r = client.get("/static/../app/auth.py")
check("static không đi ngược ra ngoài thư mục", r.status_code in (400, 404), str(r.status_code))
r = client.get("/data/events/..%2f..%2fusers.json")
check("/data/events/ không đọc được users.json", r.status_code in (400, 404), str(r.status_code))

print("\n[5] Nguồn camera: SSRF / chạy lệnh qua go2rtc")
bad = ["exec:ffmpeg -i x -f rtsp {output}", "ffmpeg:rtsp://a/b#video=h264", "file:///etc/passwd",
       "rtsp://169.254.169.254/latest", "http://0.0.0.0:1984/api", "rtsp://127.0.0.1:1984/x",
       "http://localhost:8199/api/v1/auth/me", "javascript:alert(1)", "rtmp://10.0.0.1/live",
       "echo:abc"]
for uri in bad:
    r = client.post("/api/v1/cameras", json={"name": "x", "source_type": "rtsp", "source_uri": uri})
    check(f"từ chối {uri[:40]}", r.status_code == 422, f"{r.status_code} {r.text[:100]}")
r = client.post("/api/v1/cameras", json={"name": "x", "source_type": "rtsp", "source_uri": "rtsp://10.0.0.21/s",
                                         "substream_uri": "exec:calc"})
check("substream_uri cũng bị kiểm", r.status_code == 422, str(r.status_code))
r = client.post("/api/v1/cameras", json={"name": "x", "source_type": "file", "source_uri": "exec:ls"})
check("source_type=file với scheme exec: bị từ chối", r.status_code == 422, str(r.status_code))
good = [f"rtsp://{CAM_CRED}@192.168.1.64:554/Streaming/Channels/101", "rtsps://cam.local/x",
        "http://10.0.0.5/video.mjpg", "rtsp://127.0.0.1:36554/test"]
made = []
for uri in good:
    r = client.post("/api/v1/cameras", json={"name": "ok", "source_type": "rtsp", "source_uri": uri})
    check(f"chấp nhận {uri[:45]}", r.status_code == 201, f"{r.status_code} {r.text[:100]}")
    if r.status_code == 201:
        made.append(r.json()["id"])
r = client.post("/api/v1/cameras", json={"name": "f", "source_type": "file", "source_uri": "/etc/passwd"})
check("tạo camera file ngoài thư mục: lưu được nhưng...", r.status_code == 201, str(r.status_code))
if r.status_code == 201:
    cid = r.json()["id"]
    made.append(cid)
    r = client.post(f"/api/v1/cameras/{cid}/start")
    check("...bật camera với tệp ngoài uploads/ -> 422", r.status_code == 422, f"{r.status_code} {r.text[:120]}")
    check("thông báo không lộ đường dẫn tệp", "/etc/passwd" not in r.text)
for cid in made:
    client.delete(f"/api/v1/cameras/{cid}")
check("local_media_allowed: uploads/ ok, /etc/passwd không", security.local_media_allowed("uploads/a.mp4")
      and not security.local_media_allowed("/etc/passwd") and not security.local_media_allowed("uploads/../main.py"))

print("\n[6] Lỗi không lộ chi tiết")
r = client.post("/api/v1/cameras", json={"name": "", "source_type": "rtsp", "source_uri": "rtsp://a/b"})
body = r.text
check("422 không dội lại dữ liệu gửi lên (input/ctx)", r.status_code == 422 and '"input"' not in body and '"ctx"' not in body, body[:200])
r = client.post("/api/v1/auth/login", json={"username": "cbqh"})
check("422 đăng nhập thiếu mật khẩu: chỉ loc/msg/type", r.status_code == 422 and set(r.json()["detail"][0]) == {"loc", "msg", "type"}, r.text[:200])


@api.app.get("/api/__boom")
async def _boom():
    raise RuntimeError("secret-path /root/x rtsp://u:pw@10.0.0.9/live")


boom = TestClient(api.app, headers=XRW, raise_server_exceptions=False)
login_as(boom, "qtht")
r = boom.get("/api/__boom")
check("lỗi bất ngờ -> 500 chung, không có stack/đường dẫn/mật khẩu",
      r.status_code == 500 and "RuntimeError" not in r.text and "/root/x" not in r.text and "pw@" not in r.text, r.text[:200])
check("500 vẫn có header an toàn", "content-security-policy" in r.headers)
r = client.get("/api/alerts?limit=99999999999")
check("limit quá lớn -> 422 (không tràn số)", r.status_code == 422, str(r.status_code))
r = client.get("/api/alerts?limit=-5")
check("limit âm -> 422", r.status_code == 422, str(r.status_code))
r = client.post("/api/set-baseline?count=99999999999999999999")
check("count tràn số -> 422", r.status_code == 422, str(r.status_code))

for url in ("/api/v1/summary/safety?date=date AND 1=1 --", "/api/v1/summary/training?date=x' OR '1'='1' --",
            "/api/v1/summary/training?date_from=2026-13-99x", "/api/v1/events?page=99999999999999999999",
            "/api/v1/events?page_size=100000", "/api/v1/events?date_from=' or 1=1--", "/api/attendance-logs?date_from=abc"):
    r = client.get(url)
    check(f"tham số sai kiểu/ngoài khoảng -> 422, không 500: {url[:55]}", r.status_code == 422, str(r.status_code))
r = client.post("/api/start?mode=rtsp&rtsp_url=exec:calc")
check("route cũ /api/start không nhận rtsp_url exec:", r.status_code == 422, str(r.status_code))
r = client.get("/api/v1/summary/safety?date=2026-01-01")
check("ngày hợp lệ vẫn chạy", r.status_code == 200, str(r.status_code))

print("\n[7] WebSocket: Origin lạ bị từ chối")
from starlette.websockets import WebSocketDisconnect
try:
    with client.websocket_connect("/ws", headers={"Origin": "http://evil.example"}) as ws:
        ws.receive_text()
    check("WS /ws với Origin lạ bị đóng", False)
except (WebSocketDisconnect, Exception) as e:
    check("WS /ws với Origin lạ bị đóng", True)
try:
    with client.websocket_connect("/go2rtc/api/ws?src=x", headers={"Origin": "http://evil.example"}) as ws:
        ws.receive_text()
    check("WS go2rtc với Origin lạ bị đóng", False)
except (WebSocketDisconnect, Exception):
    check("WS go2rtc với Origin lạ bị đóng", True)

print("\n[8] Che bí mật trong log")
check("redact rtsp://user:pass@", CAM_SECRET not in security.redact(f"lỗi mở rtsp://admin:{CAM_SECRET}@10.0.0.1:554/x") and
      "rtsp://admin:***@10.0.0.1" in security.redact(f"rtsp://admin:{CAM_SECRET}@10.0.0.1:554/x"))
check("redact password=/token=", "abc123" not in security.redact('password=abc123 token: abc123 {"secret":"abc123"}'))
check("redact cookie phiên", "xyz.sig" not in security.redact("Cookie: horus_session=xyz.sig; a=b"))

print("\n[9] Giao diện: CSP-ready")
html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
sec_js = (ROOT / "static" / "security.js").read_text(encoding="utf-8")
check("index.html không có <script> nội tuyến", not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html))
check("index.html không có <style> nội tuyến", "<style" not in html)
check("không nạp tài nguyên ngoài (CDN/font Google)",
      not re.search(r'(?:src|href)="https?://', html) and "googleapis" not in html)
css = (ROOT / "static" / "style.css").read_text(encoding="utf-8") + (ROOT / "static" / "fonts.css").read_text(encoding="utf-8")
check("CSS không @import/url() ra ngoài", not re.search(r"url\(\s*['\"]?https?://|@import", css))
check("security.js nạp trước player.js/app.js",
      html.index("/static/security.js") < html.index("/static/player.js") < html.index("/static/app.js"))
check("mọi password input autocomplete=off", all('autocomplete="off"' in m for m in re.findall(r'<input[^>]*type="password"[^>]*>', html, re.S)))
check("không có target=_blank thiếu rel=noopener",
      all("noopener" in m for m in re.findall(r"<a\b[^>]*target=[\"']_blank[\"'][^>]*>", html + js)))
check("không còn thuộc tính onclick=/onchange=/oninput=/onsubmit= nội tuyến (CSP script-src-attr 'none')",
      not re.search(r"[\s\"'<]on[a-z]+=", html + js), str(set(re.findall(r"[\s\"'<](on[a-z]+)=", html + js))))
events = re.findall(r"data-on([a-z]+)=", html + js)
check("chỉ dùng data-onclick/onchange/oninput/onsubmit (đã có uỷ quyền sự kiện)",
      set(events) <= {"click", "change", "input", "submit"}, str(set(events)))
allowed = set(re.findall(r"'(\w+)'", sec_js[sec_js.index("ALLOWED_FUNCS"):sec_js.index("CALLABLE_MEMBERS")]))
used = set()
for m in re.finditer(r"data-on(?:click|change|input|submit)=(?:\"([^\"]*)\"|'([^']*)')", html + js):
    for stmt in (m.group(1) or m.group(2)).split(";"):
        mm = re.match(r"\s*([A-Za-z_]\w*)\(", stmt)
        if mm and mm.group(1) not in ("event", "document"):
            used.add(mm.group(1))
check("mọi hàm gọi trong on*= đều có trong ALLOWED_FUNCS của security.js", used <= allowed, str(sorted(used - allowed)))
check("mọi hàm trong ALLOWED_FUNCS tồn tại trong app.js", all(re.search(rf"function\s+{n}\b|window\.{n}\s*=|\b{n}\s*=\s*(?:async\s*)?\(", js) for n in allowed),
      str([n for n in allowed if not re.search(rf"function\s+{n}\b|window\.{n}\s*=|\b{n}\s*=\s*(?:async\s*)?\(", js)]))
check("esc() thoát cả dấu nháy đơn", "&#39;" in js[js.index("function esc("):js.index("function esc(") + 400])

print("\n[10] Bộ uỷ quyền sự kiện + CSRF fetch (node + jsdom, bỏ qua nếu không có)")
import shutil
import subprocess
jsdom_dir = os.environ.get("JSDOM_DIR", "/root/node_modules/jsdom")
if shutil.which("node") and Path(jsdom_dir).exists():
    proc = subprocess.run(["node", str(ROOT / "tests" / "test_csp_events.mjs")], capture_output=True, text=True,
                          env={**os.environ, "JSDOM_DIR": jsdom_dir}, timeout=120)
    sys.stdout.write(proc.stdout)
    check("tests/test_csp_events.mjs đạt", proc.returncode == 0, proc.stderr[-300:])
else:
    print("  (bỏ qua: không có node/jsdom; chạy tay: node tests/test_csp_events.mjs)")

print()
if failures:
    print(f"{len(failures)} kiểm thử KHÔNG đạt:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("Tất cả kiểm thử đạt.")
