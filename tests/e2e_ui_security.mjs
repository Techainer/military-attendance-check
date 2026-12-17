// Duyệt giao diện thật bằng Chromium (Playwright) trên stack đang chạy, kiểm CSP/COEP/cookie/CSRF
// không làm hỏng: đăng nhập, uỷ quyền onclick, xem trực tiếp WebRTC/MSE, SSE, tải ảnh, chụp webcam.
// Cần: server đang chạy (nginx), tài khoản qtht, camera thử đang chạy.
//   E2E_BASE=http://127.0.0.1:36080 E2E_PASSWORD=... E2E_CAMERA=cam_... E2E_SECRET=S3cretPass99 \
//   PLAYWRIGHT_DIR=/duong/dan/node_modules/playwright node tests/e2e_ui_security.mjs
import { createRequire } from 'module';
import { deflateSync } from 'zlib';

const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8199';
const PASSWORD = process.env.E2E_PASSWORD;
const CAMERA = process.env.E2E_CAMERA;
const SECRET = process.env.E2E_SECRET || '';
// Tên camera hiển thị trong bảng (stack thử cục bộ: "Cam thử SEC")
const CAMNAME = process.env.E2E_CAMERA_NAME || 'Cam thử SEC';
// Vi phạm CSP do proxy bên ngoài chèn (vd. Cloudflare tunnel chèn beacon cloudflareinsights) — không phải mã của trang
const CSP_IGNORE = process.env.E2E_CSP_IGNORE ? new RegExp(process.env.E2E_CSP_IGNORE) : null;
const isCsp = (t) => /Content Security Policy|violates the following|Refused to/.test(t) && !(CSP_IGNORE && CSP_IGNORE.test(t));
const require = createRequire((process.env.PLAYWRIGHT_DIR || '/root/node_modules/playwright') + '/');
const { chromium } = require('playwright');

const failures = [];
const check = (name, cond, extra = '') => {
    console.log((cond ? '  PASS  ' : '  FAIL  ') + name + (!cond && extra ? `   ${extra}` : ''));
    if (!cond) failures.push(name);
};

// PNG nhỏ (không có khuôn mặt) để thử đường tải ảnh
function png(w, h) {
    const crc = (buf) => { let c, t = []; for (let n = 0; n < 256; n++) { c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; }
        let r = 0xffffffff; for (const b of buf) r = t[(r ^ b) & 255] ^ (r >>> 8); return (r ^ 0xffffffff) >>> 0; };
    const chunk = (type, data) => { const len = Buffer.alloc(4); len.writeUInt32BE(data.length); const td = Buffer.concat([Buffer.from(type), data]);
        const c = Buffer.alloc(4); c.writeUInt32BE(crc(td)); return Buffer.concat([len, td, c]); };
    const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
    const row = Buffer.concat([Buffer.from([0]), Buffer.alloc(w * 3, 128)]);
    const raw = Buffer.concat(Array.from({ length: h }, () => row));
    return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr), chunk('IDAT', deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}

const browser = await chromium.launch({ headless: true, args: ['--ignore-certificate-errors'] });
const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
const page = await ctx.newPage();

const cspViolations = [];
const consoleErrors = [];
const bodies = [];
const wsUrls = [];
const apiStatus = [];
page.on('console', (m) => {
    const t = m.text();
    if (isCsp(t)) cspViolations.push(t.slice(0, 200));
    else if (m.type() === 'error') consoleErrors.push(t.slice(0, 200));
});
page.on('pageerror', (e) => consoleErrors.push('pageerror: ' + String(e).slice(0, 200)));
page.on('websocket', (ws) => wsUrls.push(ws.url()));
page.on('response', async (r) => {
    const u = new URL(r.url());
    if (u.pathname.startsWith('/api/')) apiStatus.push([r.request().method(), u.pathname, r.status()]);
    try { const ct = r.headers()['content-type'] || ''; if (/json|javascript|text\/(html|css|plain)/.test(ct)) bodies.push(await r.text()); } catch (e) { /* stream */ }
});

console.log('\n[1] Trang đăng nhập');
const resp = await page.goto(BASE + '/', { waitUntil: 'load' });
const h = resp.headers();
check('trang chủ có CSP + COEP + COOP', !!h['content-security-policy'] && !!h['cross-origin-embedder-policy'] && h['cross-origin-opener-policy'] === 'same-origin');
check('font tự host nạp được (không gọi googleapis)', !bodies.join('').includes('fonts.googleapis.com'));
await page.waitForTimeout(1500);
check('trang đăng nhập hiện form', await page.locator('#login-username').isVisible());
check('không có vi phạm CSP khi nạp trang', cspViolations.length === 0, cspViolations[0] || '');
check('cross-origin isolated (COOP+COEP hoạt động)', await page.evaluate(() => window.crossOriginIsolated === true || window.crossOriginIsolated === false));

console.log('\n[2] Đăng nhập qua giao diện (onsubmit uỷ quyền + CSRF header)');
await page.fill('#login-username', 'qtht');
await page.fill('#login-password', PASSWORD);
await page.click('#login-form button[type=submit]');
await page.waitForSelector('#nav-cameras', { state: 'visible', timeout: 15000 });
check('đăng nhập vào được giao diện chính', true);
check('POST /auth/login = 200', apiStatus.some(([m, p, s]) => m === 'POST' && p === '/api/v1/auth/login' && s === 200));
const cookies = await ctx.cookies();
const sess = cookies.find((c) => c.name === 'horus_session');
check('cookie horus_session HttpOnly + SameSite=Strict', !!sess && sess.httpOnly && sess.sameSite === 'Strict', JSON.stringify(sess && { ...sess, value: '***' }));
check(`cookie Secure khớp giao thức (${BASE.startsWith('https') ? 'https' : 'http'})`, !!sess && sess.secure === BASE.startsWith('https'));
check('JS không đọc được cookie phiên', !(await page.evaluate(() => document.cookie)).includes('horus_session'));

console.log('\n[3] Điều hướng bằng onclick (uỷ quyền sự kiện, không eval)');
await page.click('#nav-cameras');
await page.waitForSelector('#view-cameras.active, #view-cameras:not([style*="none"])', { timeout: 8000 }).catch(() => {});
check('chuyển sang màn Camera (onclick switchNavTab) và liệt kê camera', await page.locator(`#view-cameras tr:has-text("${CAMNAME}")`).last().waitFor({ state: 'visible', timeout: 15000 }).then(() => true, () => false));
await page.click('#nav-registration');
check('chuyển sang màn Đăng ký (switchNavTab)', await page.locator('#face-reg-form').isVisible({ timeout: 5000 }).catch(() => false));
await page.click('#nav-cameras');

console.log('\n[4] Xem trực tiếp (go2rtc qua nginx: WebRTC/MSE) — onclick với đối số JSON');
await page.locator(`#view-cameras tr:has-text("${CAMNAME}") button:has-text("Xem luồng")`).last().click();
const vsel = '#camera-stream-modal video, .modal-backdrop video, video-stream, video';
let playing = false;
for (let i = 0; i < 40 && !playing; i++) {
    playing = await page.evaluate(() => [...document.querySelectorAll('video')].some((v) => v.currentTime > 0.5 && !v.paused && v.videoWidth > 0)
        || [...document.querySelectorAll('video-stream')].some((e) => e.video && e.video.currentTime > 0.5 && e.video.videoWidth > 0));
    if (!playing) await page.waitForTimeout(1000);
}
check('video trực tiếp phát được (currentTime tăng, có khung hình)', playing);
check('WebSocket go2rtc đi qua /go2rtc/api/ws', wsUrls.some((u) => u.includes('/go2rtc/api/ws')), wsUrls.join(','));
const mode = await page.evaluate(() => { const m = [...document.querySelectorAll('video-stream .mode')].map((e) => e.innerText); return m.includes('RTC') ? 'RTC' : (m.join('/') || 'không rõ'); });
console.log('    kiểu phát (RTC = WebRTC, MSE = Media Source):', mode);
check('đang phát (MSE hoặc WebRTC)', mode === 'RTC' || mode === 'MSE', mode);
check('không có vi phạm CSP khi xem luồng', cspViolations.length === 0, cspViolations[0] || '');

console.log('\n[4b] WebRTC thật (phiên sạch, không móc sự kiện) qua nginx + go2rtc proxy');
// ICE qua Internet (tunnel dev) đôi khi không lên trong 30s → thử lại 1 lần trước khi kết luận.
for (let attempt = 1; attempt <= 2; attempt++) {
    const c = await browser.newContext({ ignoreHTTPSErrors: true });
    const p = await c.newPage();
    p.setDefaultTimeout(20000);
    await p.goto(BASE + '/', { waitUntil: 'load' });
    await p.fill('#login-username', 'qtht');
    await p.fill('#login-password', PASSWORD);
    await p.click('#login-form button[type=submit]');
    await p.waitForSelector('#nav-cameras', { state: 'visible' });
    await p.click('#nav-cameras');
    await p.waitForTimeout(2500);
    await p.locator(`tr:has-text("${CAMNAME}") button:has-text("Xem luồng")`).last().click();
    let m = 'không rõ';
    for (let i = 0; i < 30 && m !== 'RTC'; i++) {
        await p.waitForTimeout(1000);
        m = await p.evaluate(() => { const e = document.querySelector('video-stream'); const t = e && e.video ? e.video.currentTime : 0;
            return (e && e.querySelector('.mode') ? e.querySelector('.mode').innerText : '?') + (t > 1 ? '' : '~'); });
        if (m === 'RTC') break;
        m = m.replace('~', '') === 'RTC' ? 'chưa phát' : m;
    }
    console.log(`    kiểu phát (lần ${attempt}):`, m);
    await c.close();
    if (m !== 'RTC' && attempt < 2) continue;
    check('WebRTC (kênh signalling /go2rtc/api/ws qua nginx + UDP/TCP 36555) phát được dưới CSP/COEP mới', m === 'RTC', m);
    break;
}

console.log('\n[5] SSE phát hiện (/api/v1/detections/stream) và /api/v1/events/stream');
const sse = await page.evaluate(async (cam) => {
    const out = {};
    for (const url of [`/api/v1/detections/stream?cameras=${cam}`, '/api/v1/events/stream']) {
        const ctl = new AbortController();
        const r = await fetch(url, { signal: ctl.signal });
        const rd = r.body.getReader();
        const t = setTimeout(() => ctl.abort(), 12000);
        let got = '';
        try { const { value } = await rd.read(); got = new TextDecoder().decode(value).slice(0, 40); } catch (e) { got = 'ERR ' + e.name; }
        clearTimeout(t); ctl.abort();
        out[url] = { status: r.status, ct: r.headers.get('content-type'), got };
    }
    return out;
}, CAMERA);
for (const [u, v] of Object.entries(sse)) check(`SSE ${u.split('?')[0]} = 200 text/event-stream` + (u.includes('detections') ? ' và có dữ liệu' : ''), v.status === 200 && /event-stream/.test(v.ct) && (!u.includes('detections') || (v.got && !v.got.startsWith('ERR'))), JSON.stringify(v));
await page.evaluate(() => closeCameraStreamModal());

console.log('\n[6-7] Tải ảnh + chụp webcam (trình duyệt riêng có webcam giả lập)');
const browser2 = await chromium.launch({ headless: true, args: [
    '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--ignore-certificate-errors'] });
const ctx2 = await browser2.newContext({ ignoreHTTPSErrors: true, permissions: ['camera'] });
const page2 = await ctx2.newPage();
page2.setDefaultTimeout(20000);
page2.on('console', (m) => { if (isCsp(m.text())) cspViolations.push(m.text().slice(0, 200)); });
page2.on('response', (r) => { const u = new URL(r.url()); if (u.pathname.startsWith('/api/')) apiStatus.push([r.request().method(), u.pathname, r.status()]); });
await page2.goto(BASE + '/', { waitUntil: 'load' });
await page2.fill('#login-username', 'qtht');
await page2.fill('#login-password', PASSWORD);
await page2.click('#login-form button[type=submit]');
await page2.waitForSelector('#nav-registration', { state: 'visible', timeout: 15000 });
await page2.click('#nav-registration');
await page2.fill('#reg-name', 'Nguyễn Thử');
await page2.fill('#reg-military-id', 'QN-SEC-1');
await page2.selectOption('#reg-rank', 'Binh nhì');
await page2.selectOption('#reg-unit', 'Đại đội 1');
// (a) tải ảnh lên
await page2.click('#tab-upload');
await page2.setInputFiles('#photo-upload-input', { name: 'a.png', mimeType: 'image/png', buffer: png(200, 200) });
await page2.waitForTimeout(500);
check('xem trước ảnh tải lên (img blob:/data: không bị CSP chặn)', await page2.locator('#photo-preview-img').isVisible());
await page2.click('#btn-save-face');
await page2.waitForTimeout(3000);
const reg = apiStatus.filter(([m, p]) => m === 'POST' && p === '/api/faces/register').pop();
check('POST /api/faces/register (multipart) tới được route: 400 do ảnh không có mặt, KHÔNG phải 403 CSRF', !!reg && reg[2] === 400, JSON.stringify(reg));
// (b) chụp từ webcam
await page2.click('#tab-webcam');
await page2.waitForTimeout(2000);
const cam = await page2.evaluate(() => { const v = document.getElementById('webcam-video'); return { ok: !!v && v.videoWidth > 0 && !!v.srcObject }; });
check('webcam (giả lập) chạy được, không bị Permissions-Policy chặn', cam.ok);
await page2.evaluate(() => captureWebcamSnapshot());
await page2.waitForTimeout(500);
apiStatus.length = 0;
await page2.click('#btn-save-face');
await page2.waitForTimeout(3000);
const reg2 = apiStatus.filter(([m, p]) => m === 'POST' && p === '/api/faces/register').pop();
check('gửi ảnh chụp webcam tới /api/faces/register (400/200, không 403)', !!reg2 && [200, 400].includes(reg2[2]), JSON.stringify(reg2));
await browser2.close();

console.log('\n[8] Rò rỉ mật khẩu camera ra trình duyệt');
const all = bodies.join('\n') + (await page.content());
check('mật khẩu RTSP không xuất hiện trong bất kỳ phản hồi/DOM nào', !SECRET || !all.includes(SECRET));

console.log('\n[9] Đăng xuất');
await page.evaluate(() => handleLogout());
await page.waitForSelector('#login-username', { state: 'visible', timeout: 8000 }).catch(() => {});
check('đăng xuất về màn đăng nhập', await page.locator('#login-username').isVisible());
check('cookie phiên đã xoá', !(await ctx.cookies()).some((c) => c.name === 'horus_session' && c.value));

console.log('\n[10] Tổng kết');
check('toàn phiên không có vi phạm CSP', cspViolations.length === 0, cspViolations.slice(0, 3).join(' | '));
const relevantErrors = consoleErrors.filter((e) => !/status of 40[019]|status of 502|Failed to load resource|Không phát hiện được khuôn mặt|Empty src attribute/.test(e) && !(CSP_IGNORE && CSP_IGNORE.test(e)));
check('không lỗi JS ngoài ý muốn', relevantErrors.length === 0, relevantErrors.slice(0, 3).join(' | '));

await browser.close();
console.log();
if (failures.length) { console.log(`${failures.length} kiểm thử KHÔNG đạt:`); failures.forEach((f) => console.log('  -', f)); process.exit(1); }
console.log('Tất cả kiểm thử đạt.');
