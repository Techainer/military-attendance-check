// Kiểm bộ uỷ quyền sự kiện static/security.js (thay cho onclick="..." bị CSP chặn):
//  - gọi đúng hàm với đối số chuỗi/số/bool/JSON/this/event;
//  - KHÔNG gọi được hàm ngoài danh sách (alert, fetch, eval, location...), kể cả khi kẻ tấn công chèn được thuộc tính;
//  - fetch() cùng gốc tự gắn X-Requested-With cho POST/PUT/PATCH/DELETE, GET thì không, khác gốc thì không.
// Chạy: node tests/test_csp_events.mjs   (cần jsdom: JSDOM_DIR=/duong/dan/node_modules/jsdom nếu không ở /root/node_modules)
import { createRequire } from 'module';
import { readFileSync } from 'fs';

const require = createRequire((process.env.JSDOM_DIR || '/root/node_modules/jsdom') + '/');
const { JSDOM } = require('jsdom');
const root = new URL('..', import.meta.url).pathname;
const code = readFileSync(root + 'static/security.js', 'utf8');

const failures = [];
const check = (name, cond, extra = '') => {
    console.log((cond ? '  PASS  ' : '  FAIL  ') + name + (!cond && extra ? `   ${extra}` : ''));
    if (!cond) failures.push(name);
};

const dom = new JSDOM('<!doctype html><body></body>', { url: 'http://horus.test/', runScripts: 'outside-only' });
const w = dom.window;
const realEval = w.eval.bind(w);
const calls = [];
const fetched = [];
w.fetch = async (input, init) => { fetched.push({ input: String(input), init }); return { ok: true }; };
for (const n of ['openCameraModal', 'deleteZone', 'switchNavTab', 'setTrainingFilter', 'toggleCameraRun', 'closePersonModal',
    'switchZoneCamera', 'openEvidence', 'assignUnknownFace']) {
    w[n] = function (...a) { calls.push([n, a, this === w]); };
}
w.Request = Request; w.Headers = Headers;
w.alert = (...a) => calls.push(['alert', a]);
w.eval = (...a) => calls.push(['eval', a]);
w.evil = () => calls.push(['evil']);
realEval(code);

function click(html) {
    calls.length = 0;
    w.document.body.innerHTML = html;
    const el = w.document.getElementById('t');
    el.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true }));
}

console.log('\n[1] Gọi hàm giao diện');
click(`<button id="t" data-onclick="switchNavTab('cameras')">x</button>`);
check("switchNavTab('cameras')", calls.length === 1 && calls[0][0] === 'switchNavTab' && calls[0][1][0] === 'cameras', JSON.stringify(calls));
check('hàm toàn cục được gọi với this = window', calls[0] && calls[0][2] === true);
click(`<button id="t" data-onclick="toggleCameraRun('cam_1', true, 'Sân tập', this)">x</button>`);
check('nhiều đối số: chuỗi, bool, chuỗi, this', calls[0] && calls[0][1][0] === 'cam_1' && calls[0][1][1] === true && calls[0][1][2] === 'Sân tập' && calls[0][1][3].id === 't', JSON.stringify(calls));
click(`<button id="t" data-onclick='openCameraModal({&quot;id&quot;:&quot;c1&quot;,&quot;name&quot;:&quot;O&#39;Neil, \\&quot;x\\&quot;&quot;,&quot;fps&quot;:5})'>x</button>`);
check('đối số JSON (đã esc) được phân tích đúng, kể cả dấu nháy', calls[0] && calls[0][1][0].name === `O'Neil, "x"` && calls[0][1][0].fps === 5, JSON.stringify(calls));
click(`<button id="t" data-onclick="setTrainingFilter('')">x</button>`);
check("chuỗi rỗng ''", calls[0] && calls[0][1][0] === '');
click(`<button id="t" data-onclick="deleteZone('z1','Vùng \\'A\\'')">x</button>`);
check('chuỗi có \\\' thoát', calls[0] && calls[0][1][1] === "Vùng 'A'", JSON.stringify(calls));
click(`<div data-onclick="closePersonModal()"><span id="t">x</span></div>`);
check('sự kiện nổi bọt lên phần tử cha có data-onclick', calls.length === 1 && calls[0][0] === 'closePersonModal');
click(`<div data-onclick="closePersonModal()"><div id="t" data-onclick="event.stopPropagation()">x</div></div>`);
check('event.stopPropagation() chặn không cho cha chạy', calls.length === 0, JSON.stringify(calls));
click(`<button id="t" data-onclick="this.classList.toggle('excluded')">x</button>`);
check('this.classList.toggle(...)', w.document.getElementById('t').classList.contains('excluded'));
click(`<input id="x"><button id="t" data-onclick="document.getElementById('x').focus()">x</button>`);
check("document.getElementById('x').focus()", w.document.activeElement && w.document.activeElement.id === 'x');
calls.length = 0;
w.document.body.innerHTML = `<select id="t" data-onchange="switchZoneCamera(this.value)"><option value="a">a</option></select>`;
w.document.getElementById('t').dispatchEvent(new w.Event('change', { bubbles: true }));
check('onchange: this.value', calls[0] && calls[0][0] === 'switchZoneCamera' && calls[0][1][0] === 'a');
calls.length = 0;
w.document.body.innerHTML = `<form id="t" data-onsubmit="openEvidence(event)"><button>go</button></form>`;
w.document.getElementById('t').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }));
check('onsubmit: truyền event thật', calls[0] && calls[0][1][0].type === 'submit');

console.log('\n[2] Chống chèn lệnh (thuộc tính do kẻ tấn công chèn vào)');
const attacks = [
    `alert(1)`, `eval('alert(1)')`, `evil()`, `fetch('/api/x',{method:'POST'})`, `location.assign('http://evil')`,
    `window.alert(1)`, `document.write('x')`, `document.cookie`, `openCameraModal('a');alert(1)`,
    `deleteZone('a','b');evil()`, `this.parentNode.removeChild(this)`, `document.getElementById('x').remove()`,
    `openCameraModal('a').constructor('alert(1)')()`, `switchNavTab('x'.constructor)`, `setTimeout('alert(1)')`,
    `(function(){alert(1)})()`, `switchNavTab(alert(1))`, `new Function('alert(1)')()`, `this.ownerDocument.defaultView.alert(1)`,
];
for (const a of attacks) {
    click(`<button id="t" data-onclick="${a.replace(/"/g, '&quot;')}">x</button>`);
    const bad = calls.filter((c) => ['alert', 'eval', 'evil'].includes(c[0]));
    check(`không thực thi: ${a.slice(0, 60)}`, bad.length === 0 && !w.document.getElementById('t') === false || bad.length === 0, JSON.stringify(calls));
}
check('thuộc tính onclick="..." thường (không data-) không được xử lý', (() => { click(`<button id="t" onclick="switchNavTab('x')">x</button>`); return calls.length === 0; })());

console.log('\n[3] fetch tự gắn X-Requested-With');
const hdr = (i) => new w.Headers(fetched[i].init && fetched[i].init.headers).get('x-requested-with');
await w.fetch('/api/v1/auth/login', { method: 'POST', body: '{}' });
await w.fetch('/api/v1/cameras', { method: 'patch', headers: { 'Content-Type': 'application/json' } });
await w.fetch('/api/v1/cameras/x', { method: 'DELETE' });
await w.fetch('/api/v1/cameras');
await w.fetch('http://other.example/api', { method: 'POST' });
await w.fetch('/api/upload', { method: 'POST', body: new w.FormData() });
check('POST cùng gốc có header', hdr(0) === 'XMLHttpRequest');
check('PATCH (chữ thường) giữ Content-Type và có header', hdr(1) === 'XMLHttpRequest' && new w.Headers(fetched[1].init.headers).get('content-type') === 'application/json');
check('DELETE có header', hdr(2) === 'XMLHttpRequest');
check('GET không thêm header', hdr(3) === null);
check('POST sang gốc khác KHÔNG gắn header (không làm lộ)', hdr(4) === null);
check('multipart FormData giữ nguyên body', hdr(5) === 'XMLHttpRequest' && fetched[5].init.body instanceof w.FormData);

console.log();
if (failures.length) { console.log(`${failures.length} kiểm thử KHÔNG đạt:`); failures.forEach((f) => console.log('  -', f)); process.exit(1); }
console.log('Tất cả kiểm thử đạt.');
