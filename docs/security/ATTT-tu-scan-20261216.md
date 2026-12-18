# HORUS — tự quét ATTT (Checkmarx SAST + AppScan DAST) và vá, 2026-12-16

Mục đích: đơn vị an toàn thông tin đã quét sản phẩm chatbot bằng **Checkmarx 9.8 (SAST)** và **HCL AppScan 10.13 (DAST)**. HORUS sẽ được quét bằng đúng hai công cụ đó, nên trước đó chúng tôi quét bằng công cụ mã nguồn mở tương đương, vá, rồi quét lại. Tài liệu này ánh xạ **từng nhóm lỗi** của hai báo cáo chatbot sang HORUS để gửi lại đơn vị quét.

| | Công cụ thay thế dùng ở đây |
|---|---|
| Checkmarx (SAST) | Semgrep (`p/python p/javascript p/owasp-top-ten p/secrets`), Bandit, rà soát tay theo đúng tên truy vấn Checkmarx (path traversal, SSRF, secret trong log/lỗi/URL, random, `verify=False`, `target=_blank`, iframe, open redirect), Trivy (image) |
| AppScan (DAST) | OWASP ZAP 2.17 `zap-full-scan` (đăng nhập bằng phiên QTHT) + `zap-api-scan` theo `docs/api/openapi.yaml`, `testssl.sh` 3.2 (TLS), kiểm tay bằng `curl` và Chromium (Playwright) |

**Phạm vi/an toàn:** DAST chỉ chạy trên stack dựng cục bộ (project compose riêng, cổng 36xxx, ảnh CPU, nginx cấu hình của repo triển khai), đã gỡ sau khi quét. Không quét prod/dev/máy khác.

Phiên bản quét: **trước** = ảnh `master-bee45d1` (nginx cấu hình cũ); **sau** = nhánh `sec/appscan-checkmarx` (ảnh dựng từ nhánh + nginx cấu hình mới của repo triển khai).

## 1. Số lượng trước / sau

| Công cụ | Trước | Sau |
|---|---|---|
| Bandit (Python SAST) | High 2 · Medium 7 · Low 21 | High **0** · Medium **1** · Low 20 |
| Semgrep (python/js/owasp/secrets) | Error 1 · Warning 2 | **0** |
| ZAP full-scan giao diện (http) | Medium 5 · Low 8 · Info 8 | High 0 · Medium **0**\* · Low **0** · Info 7 (\*lần quét cuối với CSP đã bỏ `ws: wss:`, xem ghi chú) |
| ZAP API-scan (OpenAPI) | High 1 · Low 4 · Info 5 | High **0** · Low 2 (không phải lỗ hổng, xem dưới) · Info 4 |
| testssl.sh (TLS :443) | LUCKY13 (bộ mã CBC) · không HSTS · BREACH | LUCKY13 hết · HSTS 365 ngày · BREACH: bỏ gzip cho `/api/` (đã kiểm bằng curl; testssl chỉ thử `/`, tĩnh vẫn nén) |
| Trivy image — gói HĐH (Debian 13) | Critical 3 · High 85 · Medium 396 · Low 245 | Critical 3 · High 73 · Medium 341 · Low 222 (**0 lỗi còn có bản vá**) |
| Trivy image — gói Python | Critical 7 · High 53 · Medium 49 · Low 33 | Critical 5 · High 29 · Medium 38 · Low 29 (bản Python 3.10) → master từ `d48c1eb` (Python 3.12, Pillow 13.0.0, torch 2.10.0, setuptools 84.2.1): **Critical 0 · High 0** (bản CPU; Trivy `--severity CRITICAL,HIGH`) |

Ghi chú ZAP sau vá: quét lần 1 còn 1 Medium "CSP: Wildcard Directive" do `connect-src … ws: wss:` — đã đổi thành `connect-src 'self' blob:` (CSP3: `'self'` khớp cả WebSocket cùng gốc) và kiểm lại bằng Chromium thật (WebRTC/MSE qua `/go2rtc/api/ws`); ZAP không quét lại bản này, kết quả kiểm bằng e2e. Các mục Info còn lại: "Information in Browser localStorage" (chỉ khoá giao diện thu gọn thanh bên, không dữ liệu nhạy cảm), "Suspicious Comments" (chú thích trong mã vendor go2rtc/giao diện), "Modern Web Application", "Storable/Non-Storable Content" (tĩnh công khai). API-scan Low: "Private IP Disclosure" = ví dụ `rtsp://192.0.2.x` do chính ZAP đẩy vào qua OpenAPI (dữ liệu thử, đã đổi ví dụ sang dải tài liệu) và "Unexpected Content-Type" = các route trả 422/401 dạng JSON thay vì kiểu khai trong OpenAPI. Chi tiết các nhóm còn lại nằm ở mục 4 (rủi ro chấp nhận). Cảnh báo chứng chỉ của testssl (tự ký, hết hạn) chỉ do chứng chỉ thử cục bộ; máy thật dùng chứng chỉ tự ký 10 năm có SAN do `scripts/30-first-up.sh` sinh — **tự ký là rủi ro chấp nhận được** trong LAN không có CA.

## 2. Ánh xạ Checkmarx (báo cáo chatbot) → HORUS

| Nhóm Checkmarx (mức) | Trạng thái | Nội dung |
|---|---|---|
| Absolute Path Traversal (High) | **Đã vá** | `app/security.py`: `safe_filename()` + `resolve_within()` cho `/api/upload`, `/api/upload_chunk` (`filename`, `upload_id` chỉ `[A-Za-z0-9_-]`, `chunk_index/total_chunks` có khoảng); tên ảnh đại diện quân nhân dùng `safe_filename`; id sự kiện/clip chỉ `[A-Za-z0-9_-]`; nguồn camera kiểu `file` chỉ chạy được khi nằm trong `uploads/` (hoặc thư mục khai ở `HORUS_MEDIA_DIRS`) — trước đây đọc được **mọi tệp** trên máy qua `source_uri`. Test: `tests/test_security.py` mục 4, 5 |
| SSRF (High) | **Đã vá** | `validate_source_uri()` áp ở `CameraInput/CameraPatch` (`source_uri`, `substream_uri`) và route cũ `/api/start`: chỉ `rtsp/rtsps/http/https`; chặn `exec:`, `ffmpeg:`, `file:`… (go2rtc hiểu các scheme này = **chạy lệnh/đọc tệp tuỳ ý**), `0.0.0.0`, link-local `169.254.x.x` (metadata đám mây), multicast, loopback tới cổng dịch vụ nội bộ (80, 443, 1984, 8199, 8555, 18554 và cổng cấu hình qua env). Chỉ vai trò QTHT được tạo/sửa camera. Còn lại (chấp nhận): tên máy (DNS) không phân giải để kiểm tra, vì camera trong đơn vị dùng IP LAN/DNS nội bộ |
| HttpOnly Cookie Flag Not Set (Medium) | **Đã đáp ứng** | Cookie `horus_session` luôn `HttpOnly`; JS không đọc/ghi cookie (không có `document.cookie`). Test e2e xác nhận `document.cookie` không chứa phiên |
| Missing HSTS Header (Medium) | **Đã vá** | `Strict-Transport-Security: max-age=31536000` khi truy cập https (ứng dụng phát, tin `X-Forwarded-Proto` chỉ từ proxy cùng máy). Trên http thuần **không phát** (đúng RFC 6797) — nên quét qua `https://<IP>/` |
| Client DOM Open Redirect (Medium) | N/A | Không có điều hướng nào lấy từ tham số/URL (`location.href/assign/replace` không dùng); rà soát tay + Semgrep |
| Not Using a Random IV (Medium) | N/A | HORUS không mã hoá đối xứng (không AES/CBC/GCM). Mật khẩu dùng PBKDF2-SHA256 120k vòng với salt `secrets.token_hex(16)`; phiên ký HMAC-SHA256 |
| SSL verify bypass (Medium) | N/A | Không có `verify=False`, `CERT_NONE`, `check_hostname=False` trong mã |
| Use of Insufficiently Random Values (Low) | N/A | Không dùng module `random` cho mật mã; token/salt/khoá dùng `secrets`. Mã camera `cam_<ms>` là định danh, không phải bí mật (đã có xác thực + phân quyền) |
| Secret Leak in Logs / Error Messages / URL, Privacy (Low) | **Đã vá** | (a) `install_log_redaction()` lọc stdout/stderr: che `rtsp://user:***@`, `password=/token=/secret=`, cookie `horus_session` — kể cả log uvicorn và thông báo lỗi cv2/ffmpeg; (b) `str(e)` không còn trả cho client: handler lỗi chung trả `{"detail":"Lỗi nội bộ máy chủ"}` (log phía máy chủ), lỗi 502 đọc/đồng bộ giờ camera dùng thông báo chung; (c) lỗi kiểm dữ liệu 422 không dội lại `input` đã gửi; (d) `/api/start` che mật khẩu RTSP trong phản hồi; (e) mật khẩu camera không bao giờ ra trình duyệt (API trả `rtsp://user:***@`, go2rtc API chỉ `127.0.0.1`, proxy `/go2rtc/api/*` chặn) — e2e dò toàn bộ phản hồi/DOM; (f) bỏ lưu hồ sơ vào `localStorage` |
| Unsafe Use Of Target blank (Low) | N/A | Không có `target="_blank"`; test chặn nếu thêm mà thiếu `rel="noopener"` |
| Potential Clickjacking on Legacy Browsers (Low) | **Đã vá** | `X-Frame-Options: DENY` + CSP `frame-ancestors 'none'`. Không có `<iframe>` |
| Integer / chặn tham số | **Đã vá** (bổ sung) | `Query(ge=, le=)` cho `limit`, `page`, `page_size`, `count`, `window_mins`, `overlay`, `fps`…; ngày `YYYY-MM-DD` kiểm bằng pattern (trước đây ngày sai gây 500) |
| Stored XSS / Reflected XSS (High/Medium) | **Đã đáp ứng** | Dữ liệu người dùng vào DOM qua `esc()` (thoát cả `'`); CSP `script-src 'self'; script-src-attr 'none'` (không `<script>`/`onclick` nội tuyến, mục Missing CSP); `nosniff` + MIME `application/json`. Phản hồi lỗi 422 không dội lại `input`; tên luồng/tệp/id chỉ `[A-Za-z0-9_-]` (regex, `app/security.py`). Test: `tests/test_security.py`, `tests/test_csp_events.mjs` |
| SSRF (go2rtc proxy, bổ sung) | **Đã đáp ứng** | `app/go2rtc.py` luôn gọi URL upstream cố định (`127.0.0.1`, không lấy host từ client); tên luồng kiểm bằng regex; `/go2rtc/api/*` (cấu hình/`exec:`) chặn 403; nguồn camera qua `validate_source_uri()` (xem hàng SSRF ở trên) |
| Header Injection / HTTP Response Splitting (Medium) | **Đã đáp ứng** | Không sao chép header từ upstream (go2rtc) hay từ client vào phản hồi; header an toàn do `app/security.py` phát với giá trị cố định; tên tệp tải về qua `safe_filename()` (không chứa CR/LF) |
| Hardcoded Password in Connection String (Medium) | **Đã vá** | `app/auth.py` không còn mật khẩu mặc định: lấy từ `QTHT_PASSWORD` / `CBQH_PASSWORD` (deploy/gen-env.sh); thiếu thì sinh `secrets.token_urlsafe(12)` một lần lúc dựng `data/users.json`, ghi `data/initial-passwords.txt` (0600), log chỉ in đường dẫn. `static/` (`fillDemoLogin`, nút demo) không còn mật khẩu; chuỗi `rtsp://user:pass@` trong test dựng từ hằng số `CAM_CRED`. Kiểm: `grep -rn "@2026" app static` không có kết quả |
| Information Exposure Through an Error Message (Low) | **Đã vá** | Thông báo lỗi luồng xử lý video gửi client là chuỗi chung (`app/video_processor.py`, chi tiết chỉ trong log); `ly_do` probe luồng và `detail` của `HTTPException` 400 (`app/api.py`) đi qua `security.redact()` (che `rtsp://user:***@`, password/token) |
| Missing HSTS / Missing CSP (bổ sung tham chiếu) | **Đã đáp ứng** | `app/security.py` (`apply_security_headers`): HSTS `max-age=31536000` khi https; CSP đầy đủ như hàng Missing CSP (mục 3) |
| Vulnerable Component — TensorRT/ORT | **Đã vá** | `Dockerfile` ghim phiên bản chính xác TensorRT / onnxruntime / onnx khớp engine trong `horus-trt-cache` (không để pip kéo bản mới làm lệch engine) |

Bandit/Semgrep còn lại sau vá: `B104` (bind `0.0.0.0` — chủ ý: cổng 8199 dự phòng cho LAN, đứng sau nginx; có thể đóng bằng tường lửa), và 20 mức Low (`try/except: pass` trong đoạn dọn dẹp, `subprocess` với lệnh cố định, `assert`…) — không có đầu vào người dùng.

## 3. Ánh xạ AppScan (báo cáo chatbot) → HORUS

| Nhóm AppScan | Trạng thái | Nội dung |
|---|---|---|
| NoSQL / SQL Injection (Critical) | N/A | HORUS không có CSDL SQL/NoSQL (dữ liệu là tệp JSON). ZAP từng báo "SQL Injection" (High) ở `date=` và `q=`: là **báo động giả** do tham số sai làm máy chủ lỗi 500 khác với 200. Đã khắc phục tận gốc: `date/date_from/date_to` kiểm pattern → 422, `q/unit/shift/...` giới hạn độ dài → ZAP không còn báo |
| Integer Overflow (High) | **Đã vá** | Mọi tham số số nguyên có `ge/le` (xem trên). Test: `page=99999999999999999999`, `count=…` → 422 |
| Weak Signature in JWT, `alg=none` (High) | N/A | Không dùng JWT. Phiên là `payload.chữ_ký` HMAC-SHA256, thuật toán cố định phía máy chủ (không đọc từ token), kiểm `compare_digest`, hết hạn, và `token_version` (đổi mật khẩu vô hiệu mọi phiên cũ). Token giả/`none`/sai chữ ký → 401 (`tests/test_auth_enforcement.py`) |
| Cross-Site Request Forgery (Medium) | **Đã vá** | Middleware `csrf_guard`: mọi `POST/PUT/PATCH/DELETE` (kể cả đăng nhập) phải có `X-Requested-With: XMLHttpRequest`; `Origin` (nếu có) phải trùng `Host`; `Sec-Fetch-Site: cross-site/same-site` bị từ chối → 403. Cookie `SameSite=Strict`. WebSocket `/ws`, `/go2rtc/api/ws` từ chối `Origin` lạ (chống CSWSH). Giao diện tự gắn header qua `static/security.js`. **Client API ngoài trình duyệt phải gửi header này** (mục 6) |
| Missing Secure Attribute in SSL Cookie (Medium) | **Đã vá** | `Secure` khi truy cập https (nginx :443 hoặc tunnel báo `X-Forwarded-Proto: https`). Qua http thuần không đặt `Secure` được (trình duyệt sẽ không gửi lại cookie → đăng nhập hỏng) — nên quét/dùng `https://` |
| SameSite (Info) | **Đã vá** | `SameSite=Strict` |
| Missing COOP / COEP / CORP (Medium) | **Đã vá** | `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`, `Cross-Origin-Embedder-Policy: credentialless` — chọn `credentialless` thay `require-corp` vì mọi tài nguyên đã cùng gốc (cả hai chạy; `credentialless` không làm hỏng nếu sau này có nguồn không có CORP). WebRTC/MSE, SSE, tải ảnh, chụp webcam kiểm bằng Chromium thật trên cả http và https |
| Overly Permissive CORS (Medium) | N/A | Không bật CORS (không `CORSMiddleware`, không `Access-Control-Allow-Origin`); cùng gốc. ZAP "Cross-Domain Misconfiguration" trước đây chỉ do `fonts.googleapis.com` bên ngoài (đã bỏ) |
| SRI missing / Remote file inclusion (Medium) | **Đã vá** | Không còn tài nguyên bên thứ ba: font Inter + JetBrains Mono tự host ở `static/fonts/` (LAN không có Internet); không CDN, không `<script src>`/`<link>` ngoài. Test chặn nếu thêm |
| Vulnerable Component (Medium) | **Đã vá một phần** | `uv.lock`: pillow 12.0→12.3, starlette 0.50→1.7, fastapi 0.127→0.162, python-multipart, urllib3, anyio, certifi, fsspec; `apt-get upgrade` trong image (openssl, libc, zlib…). Còn lại xem mục 5 |
| Autocomplete not disabled for password (Low) | **Đã vá** | `autocomplete="off"` trên form đăng nhập và mọi ô mật khẩu |
| Cacheable SSL Page (Low) | **Đã vá** | `Cache-Control: no-store, no-transform` + `Pragma: no-cache` cho `/`, `/api/*`, `/data/*`, `/alerts`, `/go2rtc/*`, `/ws`. `/static/*` (JS/CSS công khai, không dữ liệu nhạy cảm) giữ `no-cache` (luôn kiểm lại bằng ETag); font tự host cache dài (không đổi). Rủi ro chấp nhận: tài nguyên tĩnh công khai có thể được đệm |
| JavaScript Hijacking (Low) | **Giảm nhẹ** | Cookie `SameSite=Strict` (trang khác không đính kèm được cookie vào `<script src>` → 401), `nosniff` + MIME `application/json`, CORP `same-origin`, không CORS |
| Missing CSP (Low) | **Đã vá** | `default-src 'self'; script-src 'self'; script-src-attr 'none'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self'; connect-src 'self' blob:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`. Không còn `<script>` nội tuyến; ~140 thuộc tính `onclick=…` đổi thành `data-onclick` do `static/security.js` uỷ quyền sự kiện (không `eval`, chỉ gọi hàm trong danh sách trắng — `tests/test_csp_events.mjs`); vendor go2rtc bỏ `<style>` nội tuyến; `esc()` thoát cả `'` (DOM XSS). Còn `style-src-attr 'unsafe-inline'` (thuộc tính `style="…"` ~60 chỗ): **rủi ro chấp nhận** (chỉ CSS, không chạy mã) |
| Missing X-Content-Type-Options (Low) · Referrer-Policy (Info) · Permissions-Policy | **Đã vá** | `nosniff`; `Referrer-Policy: same-origin`; `Permissions-Policy: camera=(self), microphone=(), geolocation=(), payment=(), usb=()` (giữ camera cho chụp khuôn mặt từ webcam) |
| Missing HSTS (Low) | **Đã vá** | Như Checkmarx ở trên |
| Unnecessary HTTP Response Headers (Low) | **Đã vá một phần** | Bỏ `Server: uvicorn` (`server_header=False`), `X-Powered-By`; nginx `server_tokens off`. Còn `Server: nginx` (không có số phiên bản) — nginx bản chuẩn không gỡ hẳn được nếu không thêm module `headers-more`: **chấp nhận** |
| Email Address Pattern Found (Low/Info) | N/A | Không có địa chỉ email trong HTML/JS. Placeholder IP riêng trong ô nhập camera đổi sang dải tài liệu `192.0.2.x` (ZAP "Private IP Disclosure") |
| Possible Server Path Disclosure · Application Error · Information Leakage (Info/High) | **Đã vá** | Handler lỗi chung (không stack/đường dẫn/`str(e)`), 422 không dội dữ liệu; tắt `/docs`, `/redoc` (nạp CDN; bật lại bằng `HORUS_DOCS=1` trên máy dev). Mọi route (trừ đăng nhập, health, thời gian, cấu hình công khai) cần phiên |
| Weak cipher / TLS (Info/Low) | **Đã vá** | TLS 1.2/1.3 duy nhất; chỉ bộ mã AEAD + forward secrecy (ECDHE-*-AES-GCM, CHACHA20); `ssl_prefer_server_ciphers on`; tắt session ticket; LUCKY13 (CBC) hết. "Non-quantum-resistant cipher suites" (Info): chưa có (nginx 1.27/OpenSSL ảnh hiện tại chưa có X25519-MLKEM768) — **chấp nhận** |
| BREACH (testssl) | **Đã vá** | `gzip off` cho `/api/` (tĩnh/HTML vẫn nén, không chứa bí mật) |
| Abuse of Functionality / Insufficient Authentication (Medium) | N/A / đã đáp ứng | Mọi API đòi phiên; đăng nhập có khoá 10 lần sai/10 phút theo IP và theo tài khoản + `limit_req` 30 lần/phút ở nginx; vai trò QTHT cho thao tác ghi |
| Client-Side Cookie References / Cookies created at client (Info) | N/A | Không có `document.cookie` |

## 4. Rủi ro chấp nhận (có lý do)

1. **Cổng 8199 mở trực tiếp** (dự phòng, `0.0.0.0`): cùng bộ header/CSRF/xác thực như qua nginx (đã đưa vào ứng dụng). HSTS/Secure chỉ có khi https; có thể chặn 8199 ở tường lửa nếu không cần dự phòng.
2. **Chứng chỉ https tự ký**: LAN không có CA; trình duyệt sẽ cảnh báo một lần. Đây là điểm testssl "chain of trust" — không khắc phục được nếu không có CA của đơn vị.
3. **`style-src-attr 'unsafe-inline'`**: giao diện dùng ~60 thuộc tính `style="…"`; không cho chạy mã.
4. **`Server: nginx`** không số phiên bản.
5. **Cổng http :80** vẫn phục vụ (không ép chuyển https) để không làm gãy đường dẫn/người dùng hiện có; `Secure`/HSTS chỉ có trên https. Muốn ép https: thêm `return 301 https://$host$request_uri;` vào server :80 sau khi mọi máy đã tin chứng chỉ.
6. **Gói Python** (Trivy, mục 1): master (từ `d48c1eb`, gộp nhánh `sec/py312`) chuyển image nền sang `python:3.12-slim` nên dùng được *Pillow 13.0.0* (sửa 5 Critical + 24 High của 12.3.0), *torch 2.10.0 / torchvision 0.25.0* (sửa CVE-2026-24747) và *setuptools ≥ 84* (torch kéo setuptools 80.9.0 mang `wheel`/`jaraco.context` dính CVE; Dockerfile nâng lên ≥ 84 sau mọi bước cài khác). Số Python Critical/High còn lại ở bản CPU: **0**. Ghim vẫn giữ: onnxruntime(-gpu) 1.23.2, tensorrt-cu12 10.13.3.9 (khớp engine TRT dựng sẵn cho L4), numpy 1.26.4, opencv 4.11, ultralytics 8.3.241. Đã kiểm trên RTX 3090 (TRT FP16 YOLO + nhận mặt, e2e đạt); kiểm trên L4 khi áp dụng prod (checklist trong repo triển khai, có đường quay về `master-1ff2801`). Trước khi chuyển Python 3.12, các gói này là rủi ro chấp nhận (Pillow chỉ vẽ chữ trong `app/overlay.py`, ảnh người dùng giải mã bằng OpenCV; torch chỉ nạp model đóng gói sẵn). **Gói HĐH còn lại** (Critical 3 · High 73: libxml2, mbedtls, sqlite, util-linux…): Debian chưa có bản sửa — sẽ được vá khi chạy lại `docker build` (đã có `apt-get upgrade`).
7. **Tên máy (DNS) trong `source_uri`** không được phân giải để kiểm SSRF — chỉ QTHT khai được camera.

## 5. Hành vi thay đổi — vận hành và tích hợp

- **Client API không phải trình duyệt** (script, hệ thống quản lý bên ngoài, `curl`): mọi `POST/PUT/PATCH/DELETE`, **kể cả `/api/v1/auth/login`**, phải gửi `X-Requested-With: XMLHttpRequest`; thiếu → **403**. `GET` không cần. Lưu cookie bằng cookie jar như cũ (`curl -c/-b`). Nếu gửi `Origin` thì phải trùng `Host`. Đã sửa `scripts/smoke.sh` ở repo triển khai.
- Cookie phiên `SameSite=Strict` (trước: Lax), thêm `Secure` trên https. Đăng nhập từ liên kết ở trang web khác sẽ không mang phiên ở lần mở đầu (giao diện vẫn tự gọi `/auth/me` cùng gốc).
- `source_uri` camera: scheme lạ (`exec:`, `ffmpeg:`, `file:`, `rtmp:`…) bị từ chối 422; camera kiểu `file` chỉ chạy được với tệp trong `uploads/` (hoặc `HORUS_MEDIA_DIRS=/duong/dan1:/duong/dan2`). Camera đã khai nguồn tệp ngoài `uploads/` sẽ báo 422 khi bấm chạy — chuyển tệp vào `uploads/`.
- Phản hồi `/`, `/api/*`, `/data/*` không còn được trình duyệt đệm (ảnh thu nhỏ/avatar tải lại mỗi lần hiển thị) — vài chục KB, không đáng kể trong LAN.
- `/docs` và `/redoc` tắt (cần Internet để nạp Swagger UI). Hợp đồng API vẫn ở `docs/api/openapi.yaml` (đã cập nhật phần bảo mật).
- Tham số API sai kiểu/ngoài khoảng trả 422 thay vì 500 hoặc xử lý ngầm.
- Header an toàn do **ứng dụng** phát (một nguồn); nginx chỉ thêm giới hạn tốc độ đăng nhập, `gzip off` cho `/api/`, font cache dài, chặn phương thức lạ (TRACE → 405), bộ mã TLS.
- Nếu bản sau thêm tài nguyên/CDN, hay `<script>` nội tuyến, CSP sẽ chặn và `tests/test_security.py` báo đỏ.

- **Mật khẩu tài khoản dựng sẵn:** không còn mật khẩu mặc định trong mã. Môi trường triển khai phải đặt `QTHT_PASSWORD`/`CBQH_PASSWORD` (gen-env.sh). Kho `data/users.json` đã có thì giữ nguyên mật khẩu qua mọi lần khởi động; nếu kho chưa có và biến thiếu, mật khẩu ngẫu nhiên được ghi vào `data/initial-passwords.txt` (0600) — đọc rồi xoá tệp, đổi mật khẩu trên giao diện.

## 6. Cách quét lại / kiểm

```bash
# Mã: SAST + kiểm bảo mật + toàn bộ test
uvx bandit -r app main.py -q ; uvx semgrep --config p/python --config p/javascript --config p/owasp-top-ten --config p/secrets app static main.py --exclude vendor
for t in tests/test_*.py; do uv run python $t; done ; uv run --with pytest pytest tests/test_gpu_sched.py
node tests/test_csp_events.mjs                       # cần jsdom (JSDOM_DIR)
# Giao diện thật (CSP/COEP/cookie/CSRF/WebRTC/SSE/tải ảnh/webcam) trên stack đang chạy:
E2E_BASE=https://<IP> E2E_PASSWORD=… E2E_CAMERA=<id camera đang chạy> PLAYWRIGHT_DIR=…/playwright node tests/e2e_ui_security.mjs
# Máy thật sau khi áp dụng: scripts/smoke.sh   (có kiểm header, CSRF, cookie, HSTS, TLS)
```

Khi đơn vị quét bằng AppScan: cấu hình **thêm header `X-Requested-With: XMLHttpRequest`** cho request ghi và cookie phiên QTHT (nếu không, mọi POST nhận 403 — đúng thiết kế, nhưng sẽ giảm độ phủ kiểm thử xác thực), và quét qua **https** để thấy HSTS/Secure.
