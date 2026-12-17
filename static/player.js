/**
 * Trình phát luồng xem: ưu tiên go2rtc (WebRTC, rồi MSE) relay thẳng bit RTSP
 * tới trình duyệt, chỉ rơi về <img> MJPEG (do Python mã hoá) khi go2rtc tắt
 * hoặc không gọi được — vì go2rtc chỉ relay, không tốn CPU vẽ+encode mỗi khung
 * như Python, nên luồng mượt và ít trễ hơn nhiều.
 *
 * Lớp phủ AI (khung người, định danh, vùng, HUD) KHÔNG còn vẽ sẵn trong khung
 * hình nữa khi dùng go2rtc: go2rtc không biết gì về AI, chỉ relay video gốc.
 * Lớp phủ được vẽ ngay trên <canvas> từ luồng JSON số liệu (SSE
 * /detections), theo đúng màu/nhãn của draw_overlay() trong
 * app/video_processor.py để nhìn giống bản MJPEG cũ.
 *
 * Module này được app.js gọi qua window.AiPlayer (app.js là script thường,
 * không phải module, nên không import ES module trực tiếp được).
 */
import '/static/vendor/go2rtc/video-stream.js';

// ---------------------------------------------------------------- cấu hình

const CONFIG_URL = '/api/v1/system/config';
let _configPromise = null;
let _configAt = 0;
// Cấu hình có mật khẩu TURN tạm (hết hạn, và chỉ có sau khi đăng nhập) — không
// giữ mãi bản lấy lúc còn ở màn đăng nhập
const CONFIG_MAX_AGE_MS = 5 * 60 * 1000;

function systemConfig() {
    if (!_configPromise || Date.now() - _configAt > CONFIG_MAX_AGE_MS) {
        _configAt = Date.now();
        _configPromise = fetch(CONFIG_URL)
            .then((r) => (r.ok ? r.json() : null))
            .catch(() => null)
            .then((cfg) => cfg || { go2rtc_enabled: false, go2rtc_proxy_base: '/go2rtc', ice_servers: [] });
    }
    return _configPromise;
}

async function probeGo2rtc(proxyBase, timeoutMs = 3000) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
        const res = await fetch(`${proxyBase}/api`, { signal: ctrl.signal });
        return res.ok;
    } catch (e) {
        return false;
    } finally {
        clearTimeout(timer);
    }
}

// Camera là H.265/HEVC; nhiều trình duyệt không chơi được HEVC qua MSE/WebRTC.
// go2rtc có sẵn bản chuyển mã H.264 (tên luồng hậu tố "_h264") — chọn bản nào
// theo đúng gợi ý trong nhiệm vụ: thử MediaSource rồi thử khả năng WebRTC.
const HEVC_BROKEN_KEY = 'horus_hevc_broken';

function supportsHevc() {
    // Trình duyệt từng báo "nhận HEVC" nhưng thực tế không giải được (vd.
    // MediaSource.isTypeSupported trả true với level thấp, camera phát level
    // cao hơn) → nhớ trong phiên, các lần sau đi thẳng luồng _h264.
    try { if (sessionStorage.getItem(HEVC_BROKEN_KEY) === '1') return false; } catch (e) { /* storage bị chặn */ }
    try {
        if (window.MediaSource && MediaSource.isTypeSupported('video/mp4; codecs="hvc1.1.6.L120.90"')) {
            return true;
        }
    } catch (e) { /* một số trình duyệt ném lỗi thay vì trả false */ }
    try {
        const caps = window.RTCRtpReceiver && RTCRtpReceiver.getCapabilities
            && RTCRtpReceiver.getCapabilities('video');
        if (caps && caps.codecs && caps.codecs.some((c) => /H265|HEVC/i.test(c.mimeType))) return true;
    } catch (e) { /* trình duyệt cũ không có RTCRtpReceiver.getCapabilities */ }
    return false;
}

// variant 'sub' = ô lưới (nhẹ hơn), 'main' = màn chi tiết. go2rtc luôn có đủ
// bốn tên luồng cho mỗi camera (xem app/go2rtc.py::_stream_names) — "_sub"
// là bí danh của luồng chính khi camera chưa khai luồng phụ riêng.
function streamName(cameraId, variant) {
    const base = variant === 'sub' ? `${cameraId}_sub` : cameraId;
    return supportsHevc() ? base : `${base}_h264`;
}

// ---------------------------------------------------------------- màu/nhãn
// PHẢI khớp draw_overlay() trong app/video_processor.py — server đã tính sẵn
// color/label chuẩn cho từng track trong _publish_ai_result, nên ở đây chỉ
// việc dùng lại, không tính lại luật nghiệp vụ ở phía trình duyệt.

const HUD_COLORS = {
    stat: '#00ff78',
    roll: '#00c8ff',
    text: '#e6e6e6',
};

const STATUS_LABEL = { live: 'LIVE', stale: 'TRỄ', lost: 'MẤT TÍN HIỆU', connecting: 'ĐANG KẾT NỐI' };

// ---------------------------------------------------------------- state

const _state = new Map(); // imgEl -> record

function esc(s) { return String(s == null ? '' : s); }

// ---- Một kết nối SSE dùng chung cho mọi ô camera ĐANG HIỆN (tránh giới hạn ~6 kết nối/origin của HTTP/1.1)
const _det = { es: null, subs: new Map(), timer: null, key: '' };
function detRefresh() {
    clearTimeout(_det.timer);
    _det.timer = setTimeout(() => {
        const ids = [..._det.subs.keys()].sort();
        const key = ids.join(',');
        if (key === _det.key && _det.es) return;
        if (_det.es) { try { _det.es.close(); } catch (e) {} _det.es = null; }
        _det.key = key;
        if (!ids.length) return;
        const es = new EventSource(`/api/v1/detections/stream?cameras=${encodeURIComponent(key)}`);
        es.onmessage = (msg) => {
            try {
                const m = JSON.parse(msg.data);
                const set = _det.subs.get(m.camera_id);
                if (set) set.forEach((cb) => cb(m.payload));
            } catch (e) { /* bản tin hỏng, bỏ qua */ }
        };
        es.onerror = () => { /* EventSource tự nối lại */ };
        _det.es = es;
    }, 150);
}
function detSubscribe(cameraId, cb) {
    if (!_det.subs.has(cameraId)) _det.subs.set(cameraId, new Set());
    _det.subs.get(cameraId).add(cb);
    detRefresh();
}
function detUnsubscribe(cameraId, cb) {
    const set = _det.subs.get(cameraId);
    if (!set) return;
    set.delete(cb);
    if (!set.size) _det.subs.delete(cameraId);
    detRefresh();
}

function teardown(state) {
    if (!state) return;
    setDetActive(state, false);
    if (state.io) { try { state.io.disconnect(); } catch (e) {} }
    if (state.rafId) cancelAnimationFrame(state.rafId);
    if (state.rvfcHandle && state.video && state.video.video && state.video.video.cancelVideoFrameCallback) {
        try { state.video.video.cancelVideoFrameCallback(state.rvfcHandle); } catch (e) {}
    }
    if (state.visCleanup) state.visCleanup();
    if (state.watchdog) clearTimeout(state.watchdog);
    if (state.statusTimer) clearInterval(state.statusTimer);
    if (state.video && state.video.parentNode) state.video.parentNode.removeChild(state.video);
    if (state.canvas && state.canvas.parentNode) state.canvas.parentNode.removeChild(state.canvas);
    if (state.badge && state.badge.parentNode) state.badge.parentNode.removeChild(state.badge);
}

export function detachPlayer(imgEl) {
    if (!imgEl) return;
    const state = _state.get(imgEl);
    if (state) {
        teardown(state);
        _state.delete(imgEl);
    }
    imgEl.style.display = '';
    imgEl.removeAttribute('src');
}

// ---------------------------------------------------------------- MJPEG (dự phòng)

function mjpegUrl(cameraId, overlay) {
    return `/api/v1/cameras/${cameraId}/stream.mjpg?overlay=${overlay ? 1 : 0}&_=${Date.now()}`;
}

function attachMjpeg(imgEl, cameraId, overlayEnabled) {
    imgEl.style.display = '';
    imgEl.src = mjpegUrl(cameraId, overlayEnabled);
    imgEl.onerror = () => { imgEl.removeAttribute('src'); };
    _state.set(imgEl, { mode: 'mjpeg', cameraId, variant: 'main', overlayEnabled });
}

// ---------------------------------------------------------------- go2rtc

// Tắt control/PiP/toàn-màn-hình gốc của <video> (xem ghi chú ở nơi gọi) — kèm
// theo CSS (static/style.css, selector .ai-player-stream video) chặn thêm lần
// hai, vì một số trình duyệt vẫn vẽ control khi hover dù controls đã false.
function disableNativeVideoControls(videoEl) {
    if (!videoEl) return;
    videoEl.controls = false;
    videoEl.removeAttribute('controls');
    videoEl.disablePictureInPicture = true;
    videoEl.setAttribute('controlslist', 'nofullscreen nodownload noremoteplayback');
}

function buildBadge() {
    const badge = document.createElement('span');
    badge.className = 'player-status-badge player-status-connecting';
    badge.textContent = STATUS_LABEL.connecting;
    return badge;
}

function setBadge(state, kind) {
    if (!state.badge) return;
    state.badge.className = `player-status-badge player-status-${kind}`;
    state.badge.textContent = STATUS_LABEL[kind] || kind;
}

// Vẽ một kết quả AI (xem shape trong app/video_processor.py::_publish_ai_result)
// lên canvas, toạ độ chuẩn hoá 0..1 nên không cần biết kích thước video gốc.
function drawDetections(ctx, w, h, result, zonesMeta) {
    ctx.clearRect(0, 0, w, h);

    // Khung camera nhỏ (lưới nhiều camera) thì chữ nhỏ lại; nhãn dài cắt theo
    // bề ngang box; nhãn đè lên nhãn đã vẽ thì thử đặt trong box, vẫn đè thì bỏ
    // (box và màu vẫn còn, chỉ mất chữ) — tránh mớ chữ chồng nhau không đọc nổi
    const fontPx = w < 520 ? 11 : 12;
    const labelH = fontPx + 5;
    const stripeW = 4; // vạch màu track bên trái nhãn, thay cho cả nền tô màu track
    const placed = [];
    const overlaps = (r) => placed.some((p) =>
        r.x < p.x + p.w && p.x < r.x + r.w && r.y < p.y + p.h && p.y < r.y + r.h);
    const fitText = (text, maxW) => {
        if (ctx.measureText(text).width <= maxW) return text;
        let t = text;
        while (t.length > 1 && ctx.measureText(t + '…').width > maxW) t = t.slice(0, -1);
        return t + '…';
    };

    // Nhãn tên vùng cấm (khớp draw_overlay() phía Python, "VÙNG CẤM · <tên>")
    // được vẽ SAU nhãn người (xem dưới) để biết trước những ô người đã chiếm
    // chỗ nào mà né, tránh đè chữ lên chữ như "VÙNG CẤM · Vùng ng..." lên
    // "Ngoại vùng". Ở đây chỉ gom toạ độ, vẽ chữ thật để cuối hàm.
    const pendingZoneLabels = [];
    (zonesMeta || []).filter((z) => z.enabled !== false).forEach((zone) => {
        const pts = zone.points || [];
        if (pts.length < 2) return;
        ctx.beginPath();
        ctx.moveTo(pts[0].x * w, pts[0].y * h);
        for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].x * w, pts[i].y * h);
        if (zone.rule !== 'crossing_line') ctx.closePath();
        ctx.strokeStyle = zone.rule === 'restricted_area' ? '#ff3c3c' : '#22dc5a';
        ctx.lineWidth = 2;
        ctx.stroke();

        if (zone.rule === 'restricted_area' && zone.name) {
            // Góc trên-trái của hình chữ nhật bao polygon — vị trí neo nhãn
            pendingZoneLabels.push({
                text: `VÙNG CẤM · ${zone.name}`,
                x: Math.min(...pts.map((p) => p.x * w)),
                y: Math.min(...pts.map((p) => p.y * h)),
            });
        }
    });

    const drawZoneLabels = () => {
        if (!pendingZoneLabels.length) return;
        ctx.font = `${fontPx}px "Segoe UI", sans-serif`;
        ctx.textBaseline = 'alphabetic';
        const padding = 3;
        pendingZoneLabels.forEach(({ text, x, y }) => {
            const textW = ctx.measureText(text).width;
            const boxW = textW + padding * 2;
            // Thử ngay sát đỉnh trên-trái polygon trước; đè nhãn người thì đẩy
            // lên cao hơn (ra ngoài polygon); vẫn đè thì đặt vào trong polygon
            const near = { x, y: y - labelH, w: boxW, h: labelH };
            const above = { x, y: y - labelH * 2.2, w: boxW, h: labelH };
            const inside = { x, y: y + 4, w: boxW, h: labelH };
            const r = !overlaps(near) ? near : (!overlaps(above) ? above : inside);
            placed.push(r);
            ctx.fillStyle = 'rgba(160, 20, 20, 0.88)';
            ctx.fillRect(r.x, r.y, r.w, r.h);
            ctx.fillStyle = '#fff';
            ctx.fillText(text, r.x + padding, r.y + labelH - 5);
        });
    };

    if (!result) { drawZoneLabels(); return; }

    (result.tracks || []).forEach((t) => {
        const [x1, y1, x2, y2] = t.box;
        const bx = x1 * w, by = y1 * h, bw = (x2 - x1) * w, bh = (y2 - y1) * h;
        ctx.strokeStyle = t.color || '#788692';
        ctx.lineWidth = t.violation ? 3 : 2;
        ctx.strokeRect(bx, by, bw, bh);

        if (t.label) {
            ctx.font = `${fontPx}px "Segoe UI", sans-serif`;
            ctx.textBaseline = 'alphabetic';
            const padding = 3;
            // Trừ luôn phần vạch màu bên trái khỏi bề ngang còn lại cho chữ
            const text = fitText(t.label, Math.max(bw, 70) - stripeW - padding * 2);
            const textW = ctx.measureText(text).width;
            const above = { x: bx, y: by - labelH, w: stripeW + textW + padding * 2, h: labelH };
            const inside = { x: bx, y: by, w: above.w, h: labelH };
            const r = !overlaps(above) && above.y >= 0 ? above : (!overlaps(inside) ? inside : null);
            if (!r) return;
            placed.push(r);
            // Nền chip tối đồng nhất (không nhuộm theo màu track) + chữ trắng —
            // đạt tương phản ≥4.5:1 với mọi màu track, màu track chỉ còn ở vạch
            // bên trái để vẫn phân biệt được track nào với track nào.
            ctx.fillStyle = 'rgba(11, 18, 32, 0.9)';
            ctx.fillRect(r.x, r.y, r.w, r.h);
            ctx.fillStyle = t.color || '#788692';
            ctx.fillRect(r.x, r.y, stripeW, r.h);
            ctx.fillStyle = '#fff';
            ctx.fillText(text, r.x + stripeW + padding, r.y + labelH - 5);
        }
    });

    drawZoneLabels();

    const hud = result.hud || {};
    ctx.font = '13px "Segoe UI", sans-serif';
    ctx.textBaseline = 'top';
    // Nền tối sau chữ: camera tự in OSD (giờ, tên) ở góc trên, chữ HUD đè lên
    // nền sáng/OSD sẽ không đọc được
    const label = (text, x, y, color, align = 'left') => {
        const tw = ctx.measureText(text).width;
        const left = align === 'right' ? x - tw : x;
        ctx.fillStyle = 'rgba(0, 0, 0, 0.55)';
        ctx.fillRect(left - 4, y - 2, tw + 8, 18);
        ctx.fillStyle = color;
        ctx.fillText(text, left, y);
        return tw;
    };
    const nameW = hud.camera_name ? label(hud.camera_name, 10, 8, HUD_COLORS.text) : 0;
    if (hud.time_str) label(hud.time_str, 10, 28, HUD_COLORS.text);
    if (hud.roll_line) label(hud.roll_line, 10, 48, HUD_COLORS.roll);
    if (hud.stat_line) {
        // Khung nhỏ không đủ chỗ cho cả tên camera và dòng thống kê trên một
        // hàng thì đưa dòng thống kê xuống đáy để không chồng chữ
        const statW = ctx.measureText(hud.stat_line).width;
        if (nameW + statW + 40 <= w) label(hud.stat_line, w - 10, 8, HUD_COLORS.stat, 'right');
        else label(hud.stat_line, 10, h - 24, HUD_COLORS.stat);
    }
}

// Ghép hình với kết quả AI: AI chạy chậm hơn video nên phải chọn bản ``ts``
// (mốc chụp, epoch ms) gần nhất với "giờ đang hiển thị" ước lượng, không
// phải cứ lấy bản mới nhất — làm đơn giản theo đúng yêu cầu: trễ không đổi
// ước lượng bằng (buffered.end - currentTime) của <video>, rồi chọn kết quả
// gần ``now - trễ`` nhất trong một bộ đệm ngắn.
function pickResult(state) {
    const buf = state.resultBuffer;
    if (!buf.length) return null;
    const videoEl = state.video && state.video.video;
    let latencyMs = 150; // ước lượng mặc định cho WebRTC (gần như trực tiếp)
    try {
        if (videoEl && videoEl.buffered && videoEl.buffered.length) {
            const end = videoEl.buffered.end(videoEl.buffered.length - 1);
            latencyMs = Math.max(0, (end - videoEl.currentTime) * 1000);
        }
    } catch (e) { /* MSE chưa sẵn sàng */ }

    const targetTs = Date.now() - latencyMs;
    let best = buf[buf.length - 1];
    let bestDiff = Math.abs(best.ts - targetTs);
    for (let i = buf.length - 2; i >= 0; i--) {
        const diff = Math.abs(buf[i].ts - targetTs);
        if (diff < bestDiff) { best = buf[i]; bestDiff = diff; }
    }
    // Lệch quá 2s thì dữ liệu cũ, không gắn nhầm vào khung đang chiếu
    return bestDiff <= 2000 ? best : buf[buf.length - 1];
}

function startRenderLoop(state) {
    const render = () => {
        if (!_state.has(state.imgEl)) return; // đã detach
        const videoEl = state.video && state.video.video;
        if (state.overlayEnabled && videoEl && state.canvas.isConnected) {
            const w = state.canvas.clientWidth || 1, h = state.canvas.clientHeight || 1;
            if (state.canvas.width !== w) state.canvas.width = w;
            if (state.canvas.height !== h) state.canvas.height = h;
            drawDetections(state.ctx, w, h, pickResult(state), state.zonesMeta);
            state.canvas.style.display = '';
        } else if (state.canvas) {
            state.canvas.style.display = 'none';
        }
        if (videoEl && videoEl.requestVideoFrameCallback) {
            state.rvfcHandle = videoEl.requestVideoFrameCallback(() => { state.lastProgressAt = Date.now(); render(); });
        } else {
            if (videoEl && !videoEl.paused) state.lastProgressAt = Date.now();
            state.rafId = requestAnimationFrame(render);
        }
    };
    render();
}

// Chỉ nhận kết quả AI khi ô đang hiện trên màn hình và tab đang mở
function setDetActive(state, on) {
    if (on && !state.detCb) {
        state.detCb = (payload) => {
            state.resultBuffer.push(payload);
            if (state.resultBuffer.length > 12) state.resultBuffer.shift();
        };
        detSubscribe(state.cameraId, state.detCb);
    } else if (!on && state.detCb) {
        detUnsubscribe(state.cameraId, state.detCb);
        state.detCb = null;
    }
}

// Theo dõi ô có đang nhìn thấy không: ẩn (cuộn khỏi màn hình / đổi tab) thì
// video-stream tự ngắt WS+PC (không tốn băng thông/CPU), hiện lại thì nối lại.
function startVisibilityWatch(state) {
    state.visible = true;
    const update = () => {
        const on = state.visible && !document.hidden;
        state.active = on;
        setDetActive(state, on);
    };
    state.io = new IntersectionObserver((entries) => {
        state.visible = entries[entries.length - 1].isIntersecting;
        update();
    }, { threshold: 0.05 });
    state.io.observe(state.video);
    state.onVis = update;
    document.addEventListener('visibilitychange', update);
    state.visCleanup = () => document.removeEventListener('visibilitychange', update);
    update();
}

function startDetections(state) { startVisibilityWatch(state); }

function startStatusWatch(state) {
    state.statusTimer = setInterval(() => {
        if (state.active === false) { setBadge(state, 'connecting'); return; }
        const sinceMs = Date.now() - (state.lastProgressAt || 0);
        if (sinceMs > 8000) setBadge(state, 'lost');
        else if (sinceMs > 2500) setBadge(state, 'stale');
        else setBadge(state, 'live');
    }, 1000);

    // go2rtc không gọi được / camera không có nguồn hợp lệ: chưa từng thấy một
    // khung nào sau một khoảng hợp lý thì rơi về MJPEG, thay vì treo mãi.
    const watch = () => {
        if (state.active === false) { state.watchdog = setTimeout(watch, 10000); return; }
        if (!state.lastProgressAt) {
            console.warn(`[player] go2rtc không lên hình cho ${state.cameraId}, rơi về MJPEG`);
            const { imgEl, cameraId, overlayEnabled } = state;
            detachPlayer(imgEl);
            attachMjpeg(imgEl, cameraId, overlayEnabled);
        }
    };
    state.watchdog = setTimeout(watch, 10000);
}

async function fetchZonesMeta(cameraId) {
    try {
        const res = await fetch(`/api/v1/cameras/${cameraId}/zones`);
        if (!res.ok) return [];
        return await res.json();
    } catch (e) {
        return [];
    }
}

async function startGo2rtc(imgEl, cameraId, overlayEnabled, variant, cfg) {
    const container = imgEl.parentElement;
    if (!container) return attachMjpeg(imgEl, cameraId, overlayEnabled);

    imgEl.style.display = 'none';

    const video = document.createElement('video-stream');
    video.className = 'ai-player-stream';
    video.mode = 'webrtc,mse';
    // background=false: video-rtc.js tự ngắt kết nối khi tab ẩn / ô cuộn khỏi màn hình
    // (visibilityCheck + IntersectionObserver) và nối lại khi hiện — tiết kiệm CPU/băng thông khi nhiều camera.
    video.background = false;
    video.visibilityCheck = true;
    video.visibilityThreshold = 0.05;
    // LAN/offline: KHÔNG có STUN công cộng (mặc định của video-rtc.js trỏ tới
    // stun.cloudflare/google → treo chờ ICE khi không có Internet). Chỉ dùng
    // máy chủ ICE do server cấu hình (TURN khi xem từ xa); rỗng = chỉ host candidate.
    video.pcConfig = {
        bundlePolicy: 'max-bundle',
        iceServers: (cfg.ice_servers && cfg.ice_servers.length) ? cfg.ice_servers : [],
        sdpSemantics: 'unified-plan',
    };
    // Nối lại nhanh khi rớt (mặc định 15s): WebRTC và MSE được đàm phán song
    // song trên cùng một WS nên MSE tự thế chỗ ngay khi WebRTC không lên.
    video.RECONNECT_TIMEOUT = 3000;

    const canvas = document.createElement('canvas');
    canvas.className = 'ai-overlay-canvas';
    const badge = buildBadge();

    container.insertBefore(video, container.firstChild);
    // video-rtc.js (vendor, không sửa) tự bật controls=true khi dựng <video>
    // trong oninit(); controls gốc của trình duyệt có nút/bấm-đúp vào toàn màn
    // hình RIÊNG của mình, bỏ qua lớp phủ canvas AI — tắt ngay sau khi chèn để
    // toàn màn hình luôn đi qua makeZoomable()/toggleFullscreen() của app.js,
    // trên CONTAINER (video+canvas), không phải trên một mình thẻ <video>.
    disableNativeVideoControls(video.video);
    container.insertBefore(canvas, video.nextSibling);
    container.insertBefore(badge, canvas.nextSibling);

    const state = {
        mode: 'go2rtc', imgEl, cameraId, variant, overlayEnabled,
        video, canvas, badge, ctx: canvas.getContext('2d'),
        resultBuffer: [], zonesMeta: [], lastProgressAt: 0,
    };
    _state.set(imgEl, state);

    // Zone polygon dùng để vẽ, lấy một lần — vùng hiếm khi đổi khi đang xem.
    const zonesMeta = await fetchZonesMeta(cameraId);
    // Có thể đã bị attachPlayer/detachPlayer gọi lại (đổi camera) trong lúc
    // chờ fetch ở trên — bỏ nếu state này không còn là bản hiện hành.
    if (_state.get(imgEl) !== state) return;
    state.zonesMeta = zonesMeta;

    const name = streamName(cameraId, variant);
    video.src = `${cfg.go2rtc_proxy_base}/api/ws?src=${encodeURIComponent(name)}`;
    watchHevcFallback(state, cfg, name);

    startDetections(state);
    startRenderLoop(state);
    startStatusWatch(state);
}

// Luồng HEVC mà trình duyệt không giải được (MEDIA_ERR_SRC_NOT_SUPPORTED) →
// chờ một nhịp xem WebRTC có tự lên hình không; vẫn chưa có khung hình thì
// chuyển sang bản chuyển mã "_h264" và nhớ cho cả phiên.
function watchHevcFallback(state, cfg, name) {
    if (name.endsWith('_h264')) return;
    const el = state.video && state.video.video;
    if (!el) return;
    const onError = () => {
        const err = el.error;
        if (!err || err.code !== 4) return; // 4 = MEDIA_ERR_SRC_NOT_SUPPORTED
        // Chỉ tính lỗi khi MSE đang nạp luồng (src = blob:). Ngắt luồng (ô cuộn
        // khỏi màn hình, ẩn tab, WebRTC thay MSE) không phải "không giải được HEVC".
        const src = el.getAttribute('src') || '';
        if (!src.startsWith('blob:') || el.srcObject) return;
        if (!(state.video.mseCodecs || '').includes('hvc1')) return;
        setTimeout(() => {
            if (_state.get(state.imgEl) !== state) return;
            if (el.readyState >= 2 && !el.error) return; // WebRTC đã có hình
            try { sessionStorage.setItem(HEVC_BROKEN_KEY, '1'); } catch (e) { /* storage bị chặn */ }
            el.removeEventListener('error', onError);
            state.video.src = `${cfg.go2rtc_proxy_base}/api/ws?src=${encodeURIComponent(`${name}_h264`)}`;
        }, 4000);
    };
    el.addEventListener('error', onError);
}

// ---------------------------------------------------------------- API công khai

export function setOverlayEnabled(imgEl, enabled) {
    const state = _state.get(imgEl);
    if (!state) return;
    state.overlayEnabled = enabled;
    if (state.mode === 'mjpeg') {
        attachMjpeg(imgEl, state.cameraId, enabled);
    }
}

/**
 * Gắn trình phát vào ``imgEl`` (giữ nguyên để tương thích: các màn hiện có chỉ
 * có sẵn một <img>, player chèn <video-stream>+<canvas> làm anh em trước nó).
 * ``variant``: 'sub' cho ô lưới (ưu tiên luồng phụ), 'main' cho màn chi tiết.
 */
export function attachPlayer(imgEl, cameraId, overlayEnabled, variant = 'main') {
    if (!imgEl) return;
    const existing = _state.get(imgEl);
    // Cùng camera+variant: chỉ đổi cờ lớp phủ, không gắn lại từ đầu (tránh
    // mở lại kết nối WebRTC/MSE mỗi lần bấm nút "Bật/Tắt lớp phủ AI" hay mỗi
    // lần loadCameraWall() chạy lại — cả hai gọi attachStream() vô điều kiện).
    if (existing && existing.cameraId === cameraId && existing.variant === variant) {
        setOverlayEnabled(imgEl, overlayEnabled);
        return;
    }

    detachPlayer(imgEl);
    // Đánh dấu "đang gắn" NGAY (đồng bộ) trước khi chờ fetch config/probe —
    // nếu loadCameraWall() gọi lại lần nữa trong lúc đang chờ, nhánh ở trên
    // sẽ nhận ra cameraId/variant khớp và bỏ qua, không mở hai kết nối chồng.
    _state.set(imgEl, { mode: 'pending', imgEl, cameraId, variant, overlayEnabled });

    const stillPending = () => {
        const cur = _state.get(imgEl);
        return !!cur && cur.mode === 'pending' && cur.cameraId === cameraId && cur.variant === variant;
    };

    systemConfig().then(async (cfg) => {
        if (!stillPending()) return; // có lần gọi mới hơn đã thay chỗ

        if (!cfg.go2rtc_enabled) return attachMjpeg(imgEl, cameraId, overlayEnabled);

        const reachable = await probeGo2rtc(cfg.go2rtc_proxy_base);
        if (!stillPending()) return;
        if (!reachable) return attachMjpeg(imgEl, cameraId, overlayEnabled);

        startGo2rtc(imgEl, cameraId, overlayEnabled, variant, cfg);
    });
}

window.AiPlayer = { attachPlayer, detachPlayer, setOverlayEnabled };
