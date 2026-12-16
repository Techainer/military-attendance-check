/* HORUS — lớp an toàn phía trình duyệt. Nạp TRƯỚC mọi script khác.
 *
 * 1) CSRF: gắn "X-Requested-With: XMLHttpRequest" vào mọi fetch() cùng gốc có
 *    phương thức thay đổi dữ liệu (máy chủ từ chối POST/PUT/PATCH/DELETE thiếu header này).
 * 2) CSP không cho chạy thuộc tính onclick="..." (script-src-attr 'none').
 *    Mã nguồn đã đổi onclick/onchange/oninput/onsubmit thành data-onclick/...
 *    (trình duyệt không coi là mã). Thay vì viết lại ~140 chỗ gọi hàm, uỷ quyền
 *    sự kiện ở đây: đọc thuộc tính data-on*="..." và gọi hàm tương ứng bằng một
 *    bộ phân tích nhỏ — KHÔNG dùng eval/new Function. Chỉ hiểu dạng gọi hàm: a.b(arg, ...) nối bằng
 *    ".", đối số là chuỗi/số/true/false/null/JSON/this/event/this.value.
 */
(function () {
    'use strict';

    // ---------------------------------------------------------------- 1) CSRF
    const SAFE = new Set(['GET', 'HEAD', 'OPTIONS']);
    const nativeFetch = window.fetch.bind(window);
    window.fetch = function (input, init) {
        try {
            const req = input instanceof Request ? input : null;
            const method = String((init && init.method) || (req && req.method) || 'GET').toUpperCase();
            if (!SAFE.has(method)) {
                const url = new URL(req ? req.url : String(input), location.href);
                if (url.origin === location.origin) {
                    const headers = new Headers((init && init.headers) || (req && req.headers) || undefined);
                    headers.set('X-Requested-With', 'XMLHttpRequest');
                    init = Object.assign({}, init, { headers });
                }
            }
        } catch (e) { /* để fetch gốc báo lỗi */ }
        return nativeFetch(input, init);
    };

    // ---------------------------------------------------------------- 2) data-on*="..." không eval
    const EVENTS = ['click', 'change', 'input', 'submit'];

    // Chỉ các hàm giao diện đã khai trong index.html/app.js mới gọi được qua data-on*="...".
    // Không có alert/fetch/eval/location...: nếu ai đó chèn được thuộc tính onclick
    // vào trang (XSS lưu trữ) thì cũng không gọi được gì ngoài danh sách này.
    // tests/test_security.py đối chiếu danh sách với mọi data-on*= trong mã nguồn.
    const ALLOWED_FUNCS = new Set([
        'ackActiveIntrusion', 'ackEvent', 'assignUnknownFace', 'backFromSessionDetail',
        'captureFrameForRoi', 'captureWebcamSnapshot', 'closeAccountModal', 'closeAlert',
        'closeCameraModal', 'closeCameraStreamModal', 'closeClipModal', 'closeLogModal',
        'closePersonModal', 'closeScheduleModal', 'closeZoomModal', 'deleteCamera',
        'deletePerson', 'deletePersonFromModal', 'deleteSchedule', 'deleteZone',
        'editPerson', 'editSchedule', 'editZone', 'exportAttendanceLogsCsv',
        'fillDemoLogin', 'filterAttendanceLogsByStatus', 'filterPersonnelTable', 'goCameraWallPage',
        'goViolationHistoryPage', 'handleCreateSchedule', 'handleFaceRegister', 'handleLogin',
        'handleLogout', 'hideGlobalAlert', 'loadAttendanceLogs', 'loadCameraWall',
        'loadTrainingSchedule', 'loadUnknownFaces', 'loadViolationHistory', 'onSourceCameraChange',
        'onZoneRuleChange', 'openAccountModal', 'openCameraModal', 'openCameraStreamModal',
        'openEvidence', 'openEvidenceModal', 'openLogModal', 'openSafetyDetail',
        'openSafetyFromAlert', 'openSafetyFromNotification', 'openScheduleModal', 'openSessionDetail',
        'pickFaceSample', 'previewUploadedPhoto', 'renderSafetyCameraTable', 'renderSessionAttendance',
        'resetRoiCanvas', 'resetViolationHistoryFilters', 'resetZoneForm', 'savePersonCapture',
        'saveZoneRules', 'setDrawingMode', 'setRtspDemo', 'setTrainingFilter',
        'startPersonCapture', 'startRtspStream', 'submitCameraForm', 'submitPasswordForm',
        'submitPersonForm', 'submitProfileForm', 'switchMediaMode', 'switchMode',
        'switchNavTab', 'switchZoneCamera', 'syncCameraClock', 'toggleAccountMenu',
        'toggleAiOverlay', 'toggleCameraRun', 'togglePersonCapture', 'toggleSafetySiren',
        'toggleSourceModal', 'toggleZone', 'uploadFaceSample', 'viewEventClip',
        'zoomStageBy', 'zoomStageReset'
    ]);
    const CALLABLE_MEMBERS = new Set(['getElementById', 'click', 'focus', 'toggle',
        'stopPropagation', 'preventDefault']);

    function parseHandler(src, thisArg, evt) {
        let i = 0;
        const s = src;
        const ws = () => { while (i < s.length && /\s/.test(s[i])) i++; };
        const fail = (m) => { throw new Error(m + ' @' + i + ' in: ' + s); };

        function str(q) {
            let out = '';
            i++;
            while (i < s.length && s[i] !== q) {
                if (s[i] === '\\') {
                    i++;
                    const c = s[i];
                    out += c === 'n' ? '\n' : c === 't' ? '\t' : c === 'u' ? (() => { const h = s.substr(i + 1, 4); i += 4; return String.fromCharCode(parseInt(h, 16)); })() : c;
                } else out += s[i];
                i++;
            }
            if (s[i] !== q) fail('chuỗi chưa đóng');
            i++;
            return out;
        }

        function json() {
            const open = s[i], close = open === '{' ? '}' : ']';
            let depth = 0, j = i, inStr = false;
            for (; j < s.length; j++) {
                const c = s[j];
                if (inStr) { if (c === '\\') j++; else if (c === '"') inStr = false; continue; }
                if (c === '"') inStr = true;
                else if (c === open) depth++;
                else if (c === close && --depth === 0) break;
            }
            if (depth !== 0) fail('JSON chưa đóng');
            const v = JSON.parse(s.slice(i, j + 1));
            i = j + 1;
            return v;
        }

        function args() {
            const out = [];
            i++; ws();
            if (s[i] === ')') { i++; return out; }
            for (;;) {
                out.push(expr());
                ws();
                if (s[i] === ',') { i++; ws(); continue; }
                if (s[i] === ')') { i++; return out; }
                fail('thiếu , hoặc )');
            }
        }

        function expr() {
            ws();
            let v, base = null, last = '', top = false;
            const c = s[i];
            if (c === '"' || c === "'") v = str(c);
            else if (c === '{' || c === '[') v = json();
            else if (c === '!') { i++; return !expr(); }
            else if (/[-0-9.]/.test(c)) {
                const m = /^-?\d*\.?\d+(?:e[-+]?\d+)?/i.exec(s.slice(i));
                if (!m) fail('số không hợp lệ');
                v = parseFloat(m[0]); i += m[0].length;
            } else if (/[A-Za-z_$]/.test(c)) {
                const m = /^[A-Za-z_$][\w$]*/.exec(s.slice(i))[0];
                i += m.length;
                if (m === 'this') v = thisArg;
                else if (m === 'event') v = evt;
                else if (m === 'true') v = true;
                else if (m === 'false') v = false;
                else if (m === 'null') v = null;
                else if (m === 'undefined') v = undefined;
                else if (m === 'document') v = document;
                else {
                    ws();
                    if (s[i] === '(') {
                        if (!ALLOWED_FUNCS.has(m)) fail('hàm không nằm trong danh sách cho phép: ' + m);
                        base = window; v = window[m]; top = true;
                    } else fail('không hỗ trợ biểu thức: ' + m);
                }
            } else fail('ký tự lạ ' + c);

            for (;;) {
                ws();
                if (s[i] === '.') {
                    i++; ws();
                    const m = /^[A-Za-z_$][\w$]*/.exec(s.slice(i));
                    if (!m) fail('thiếu tên thuộc tính');
                    i += m[0].length;
                    base = v; v = v == null ? undefined : v[m[0]];
                    last = m[0]; top = false;
                } else if (s[i] === '(') {
                    if (!top && !CALLABLE_MEMBERS.has(last)) fail('không cho gọi .' + last + '()');
                    const a = args();
                    if (typeof v !== 'function') fail('không phải hàm');
                    v = v.apply(base, a); base = null; top = false;
                } else break;
            }
            return v;
        }

        for (;;) {
            ws();
            if (i >= s.length) return;
            expr();
            ws();
            if (s[i] === ';') { i++; continue; }
            if (i < s.length) fail('ký tự thừa');
        }
    }

    function dispatch(e) {
        const attr = 'data-on' + e.type;
        let stopped = false;
        const origStop = e.stopPropagation.bind(e);
        e.stopPropagation = function () { stopped = true; origStop(); };
        for (let el = e.target; el && el.nodeType === 1 && !stopped; el = el.parentElement) {
            const code = el.getAttribute(attr);
            if (!code) continue;
            try { parseHandler(code, el, e); }
            catch (err) { console.error('[HORUS] lỗi ' + attr + ':', err); }
        }
    }
    EVENTS.forEach((t) => document.addEventListener(t, dispatch));
})();
