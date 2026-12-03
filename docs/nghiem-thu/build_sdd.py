# -*- coding: utf-8 -*-
"""Dựng Tài liệu thiết kế chi tiết (SDD_TL_TKCT) cho phần mềm Camera giám sát (AI giám sát huấn luyện, điểm danh).
Điền mẫu reference/docs/1.SDD_TL_TKCT_v0.1 -> out/1.SDD_TL_TKCT_CameraGiamSat_v0.1.docx. Chạy lại được nhiều lần.
Chạy: python3 docs/nghiem-thu/build_sdd.py   (cần python-docx, pyyaml, Graphviz `dot`, LibreOffice, poppler)
Đánh số đề mục là CHỮ TĨNH trong văn bản (không dùng tự đánh số của Word); mục lục dựng từ đúng các chuỗi đó,
số trang lấy từ một lượt dựng PDF bằng LibreOffice."""
import copy, os, re, sys, glob, zipfile, shutil, subprocess, unicodedata
import yaml
from docx import Document
from docx.shared import Cm
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.text.paragraph import Paragraph

COMPANY = "Công ty Cổ phần Techainer"
PROJECT = "Phần mềm Camera giám sát ứng dụng AI giám sát huấn luyện và điểm danh quân số"
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import sdd_cam_diagrams
from fmt_std import apply_standard

def _find_template():
    pats = glob.glob(os.path.join(REPO, "reference", "docs", "*"))
    for p in pats:
        n = unicodedata.normalize("NFC", os.path.basename(p))
        if n.startswith("1.SDD_TL_TKCT") and n.endswith(".docx"):
            return p
    raise SystemExit("Không thấy mẫu SDD trong reference/docs")
TEMPLATE = _find_template()
OUT = os.path.join(HERE, "out", "1.SDD_TL_TKCT_CameraGiamSat_v0.1.docx")
BUILD = os.path.join(HERE, "_build")
OPENAPI = os.path.join(REPO, "docs", "api", "openapi.yaml")
SCREENS = os.path.join(HERE, "assets", "screens_sdd")

IMG = sdd_cam_diagrams.build_all(BUILD)
doc = Document(TEMPLATE)
body = doc.element.body
B = list(body)                      # ảnh chụp các phần tử của mẫu (chỉ số theo khảo sát mẫu)
TBL = doc.tables
P = lambda i: B[i]

# ------------------------------------------------------------------ helpers
TBL = doc.tables
P = lambda i: B[i]

# ------------------------------------------------------------------ helpers
def strip_fmt(el):
    for tag in ("w:highlight", "w:noProof"):
        for x in el.iter(qn(tag)):
            x.getparent().remove(x)

def clear_runs(p):
    for ch in list(p):
        if ch.tag != qn("w:pPr"):
            p.remove(ch)
    ppr = p.find(qn("w:pPr"))
    if ppr is not None:
        for sp in ppr.findall(qn("w:sectPr")):
            pass

def mk_run(text, bold=False, italic=False, hl=False, size_cs=True):
    r = OxmlElement("w:r"); rpr = OxmlElement("w:rPr")
    if bold: rpr.append(OxmlElement("w:b"))
    if italic: rpr.append(OxmlElement("w:i"))
    if size_cs:
        s = OxmlElement("w:szCs"); s.set(qn("w:val"), "26"); rpr.append(s)
    if hl:
        h = OxmlElement("w:highlight"); h.set(qn("w:val"), "yellow"); rpr.append(h)
    r.append(rpr)
    t = OxmlElement("w:t"); t.set(qn("xml:space"), "preserve"); t.text = text
    r.append(t); return r

def fill(p, text, bold=False, italic=False, hl=False):
    """replace p's runs with `text`; **x** marks bold inline."""
    if isinstance(p, Paragraph): p = p._p
    clear_runs(p)
    parts = re.split(r"(\*\*.+?\*\*)", text)
    for part in parts:
        if not part: continue
        if part.startswith("**") and part.endswith("**"):
            p.append(mk_run(part[2:-2], True, italic, hl))
        else:
            p.append(mk_run(part, bold, italic, hl))
    return p

def clone(i, text=None, **kw):
    p = copy.deepcopy(B[i])
    for x in list(p):
        if x.tag in (qn("w:bookmarkStart"), qn("w:bookmarkEnd"), qn("w:proofErr")):
            p.remove(x)
    strip_fmt(p)
    if text is not None: fill(p, text, **kw)
    return p

class Cursor:
    def __init__(self, el): self.el = el
    def add(self, el): self.el.addnext(el); self.el = el; return el

def body_p(text, indent_first=True, left=None):
    p = clone(156)             # template paragraph: justified, first-line indent
    fill(p, text)
    ppr = p.find(qn("w:pPr")); ind = ppr.find(qn("w:ind"))
    if not indent_first:
        ind.attrib.pop(qn("w:firstLine"), None); ind.set(qn("w:firstLine"), "0")
    if left is not None: ind.set(qn("w:left"), str(left))
    return p

def bullet(text): return body_p("- " + text, indent_first=False, left=284)

def picture_p(path, width_cm=16.0, max_h_cm=21.0):
    from PIL import Image
    w, h = Image.open(path).size
    wc = min(width_cm, max_h_cm * w / h)
    para = doc.add_paragraph(); para.alignment = 1
    para.add_run().add_picture(path, width=Cm(wc))
    el = para._p; body.remove(el)
    ppr = el.find(qn("w:pPr"))
    kn = OxmlElement("w:keepNext"); ppr.insert(0, kn)
    return el

def caption(text): return clone(166, text)
def keep_next(p):
    ppr = p.find(qn("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr"); p.insert(0, ppr)
    if ppr.find(qn("w:keepNext")) is None:
        k = OxmlElement("w:keepNext")
        st = ppr.find(qn("w:pStyle"))
        if st is not None: st.addnext(k)
        else: ppr.insert(0, k)
    return p
def label(text): return keep_next(clone(161, text))
FIG = [0]
def next_fig():
    FIG[0] += 1
    return FIG[0]
SCREEN_MAP = {   # khóa màn hình -> [(tệp, chú thích)]
 "login": [("01_login.png", "Màn hình đăng nhập")],
 "progress": [("02_schedule_progress.png", "Màn hình Lịch và Tiến độ huấn luyện")],
 "logs": [("06_logs.png", "Màn hình Nhật ký và lịch sử điểm danh quân số")],
 "logdetail": [("04_log_detail.png", "Cửa sổ chi tiết biên bản điểm danh: đối chiếu đầu buổi và cuối buổi")],
 "safety": [("05_safety.png", "Màn hình Trung tâm giám sát an toàn bắn đạn thật")],
 "violations": [("07_violations.png", "Màn hình Lịch sử vi phạm an toàn")],
 "schedulecfg": [("09_schedule_cfg.png", "Màn hình Cấu hình thời khoá biểu và ca điểm danh")],
 "zones": [("10_zones.png", "Màn hình Vùng giám sát trên camera")],
 "cameras": [("11_cameras.png", "Màn hình Thiết bị camera")],
 "faces": [("12_registration.png", "Màn hình Đăng ký khuôn mặt")],
}
USED_SCREENS = []
def screen_block(key):
    """danh sách phần tử (ảnh + chú thích); rỗng nếu không có ảnh chụp thật."""
    items = SCREEN_MAP.get(key)
    if not items or not all(os.path.exists(os.path.join(SCREENS, f)) for f, _ in items):
        return []
    out = []
    for f, cap in items:
        n = next_fig(); USED_SCREENS.append(f)
        out.append(picture_p(os.path.join(SCREENS, f), 15.5, 12.0))
        out.append(caption("Hình %d: %s" % (n, cap)))
    return out


def page_break_before(p):
    ppr = p.find(qn("w:pPr")); e = OxmlElement("w:pageBreakBefore"); ppr.insert(1, e)

# ---- table helpers
def set_cell(tc, text, bold=None):
    ps = tc.findall(qn("w:p"))
    proto = copy.deepcopy(ps[0])
    for p in ps[1:]: tc.remove(p)
    first = ps[0]
    rpr_src = None
    for r in first.findall(qn("w:r")):
        rp = r.find(qn("w:rPr"))
        if rp is not None: rpr_src = copy.deepcopy(rp); break
    for x in list(first):
        if x.tag != qn("w:pPr"): first.remove(x)
    lines = str(text).split("\n")
    def addrun(p, line):
        r = OxmlElement("w:r")
        if rpr_src is not None:
            rp = copy.deepcopy(rpr_src); strip_fmt(rp)
            if bold is not None:
                for b_ in rp.findall(qn("w:b")): rp.remove(b_)
                if bold: rp.insert(0, OxmlElement("w:b"))
            r.append(rp)
        t = OxmlElement("w:t"); t.set(qn("xml:space"), "preserve"); t.text = line; r.append(t); p.append(r)
    addrun(first, lines[0])
    for line in lines[1:]:
        np_ = copy.deepcopy(first)
        for x in list(np_):
            if x.tag != qn("w:pPr"): np_.remove(x)
        addrun(np_, line); tc.append(np_)

def row_texts(tr, texts, bold=None):
    tcs = tr.findall(qn("w:tc"))
    assert len(tcs) == len(texts), (len(tcs), texts)
    for tc, tx in zip(tcs, texts): set_cell(tc, tx, bold)

def rebuild_rows(tbl, header_rows, data, proto_row=None, bold_first=None):
    trs = tbl.findall(qn("w:tr"))
    proto = copy.deepcopy(proto_row if proto_row is not None else trs[header_rows])
    for tr in trs[header_rows:]: tbl.remove(tr)
    for d in data:
        r = copy.deepcopy(proto); strip_fmt(r); row_texts(r, d); tbl.append(r)


def set_widths(tbl, cms):
    """đặt độ rộng cột (cm) cho bảng: tblGrid, tcW từng ô, tblW và bố cục cố định."""
    tw = [int(round(c * 567)) for c in cms]
    tblPr = tbl.find(qn("w:tblPr"))
    w = tblPr.find(qn("w:tblW"))
    if w is None:
        w = OxmlElement("w:tblW"); tblPr.append(w)
    w.set(qn("w:type"), "dxa"); w.set(qn("w:w"), str(sum(tw)))
    lay = tblPr.find(qn("w:tblLayout"))
    if lay is None:
        lay = OxmlElement("w:tblLayout"); tblPr.append(lay)
    lay.set(qn("w:type"), "fixed")
    grid = tbl.find(qn("w:tblGrid"))
    for g in list(grid): grid.remove(g)
    for x in tw:
        g = OxmlElement("w:gridCol"); g.set(qn("w:w"), str(x)); grid.append(g)
    for tr in tbl.findall(qn("w:tr")):
        tcs = tr.findall(qn("w:tc"))
        if len(tcs) != len(tw): continue
        for tc, x in zip(tcs, tw):
            pr = tc.find(qn("w:tcPr"))
            if pr is None:
                pr = OxmlElement("w:tcPr"); tc.insert(0, pr)
            cw = pr.find(qn("w:tcW"))
            if cw is None:
                cw = OxmlElement("w:tcW"); pr.insert(0, cw)
            cw.set(qn("w:type"), "dxa"); cw.set(qn("w:w"), str(x))
            for gs in pr.findall(qn("w:gridSpan")): pass

def new_table(proto_idx, header, data, widths=None):
    t = copy.deepcopy(TBL[proto_idx]._tbl)
    trs = t.findall(qn("w:tr"))
    row_texts(trs[0], header)
    rebuild_rows(t, 1, data)
    if widths: set_widths(t, widths)
    return t


# ------------------------------------------------------------------ cover / branding
def para_set_value(el, value):
    """giữ run đầu (nhãn), thay phần còn lại."""
    p = Paragraph(el, doc)
    runs = p.runs
    runs[1].text = value
    for r in runs[2:]: r.text = ""
    strip_fmt(el)

for i in (10, 43, 15, 48, 17, 50):   # Hợp đồng số / Gói thầu / Chủ đầu tư: bỏ
    body.remove(B[i])
for i in (16, 49):  para_set_value(B[i], " " + PROJECT)
for i in (18, 51):
    p = Paragraph(B[i], doc); p.runs[1].text = " " + COMPANY
for i in (30, 35):
    Paragraph(B[i], doc).runs[0].text = "Hà Nội, tháng 12 năm 2026"
    for r in Paragraph(B[i], doc).runs[1:]: r.text = ""
sig = TBL[0]
for c in sig.rows[0].cells:
    for p in list(c.paragraphs):
        if "<" in p.text: p._p.getparent().remove(p._p)
# bảng ghi nhận thay đổi: một dòng v0.1
cl = TBL[1]
vals = ["03/12/2026", "Toàn bộ tài liệu", "A", "Mã nguồn", "-", "Khởi tạo tài liệu", "v0.1"]
for c, v in zip(cl.rows[1].cells, vals):
    p = c.paragraphs[0]
    if p.runs:
        p.runs[0].text = v
        for r in p.runs[1:]: r.text = ""
    else: p.add_run(v)
for tr in cl._tbl.findall(qn("w:tr"))[2:]:
    cl._tbl.remove(tr)
set_widths(cl._tbl, [3.0, 2.4, 1.3, 1.8, 1.5, 4.1, 1.9])

# ------------------------------------------------------------------ Phần I
fill(Paragraph(B[91], doc), "- Tài liệu Thiết kế chi tiết phần mềm (Software Detail Design – SDD) mô tả thiết kế chi tiết của %s: kiến trúc, quy trình nghiệp vụ, giao diện lập trình ứng dụng (API), các thành phần và chức năng theo từng phân hệ cùng các yêu cầu phi chức năng. Thiết kế cơ sở dữ liệu được trình bày riêng tại Quyển Thiết kế Cơ sở dữ liệu; hướng dẫn cài đặt, quản trị được trình bày tại Quyển Hướng dẫn cài đặt và quản trị." % PROJECT)

terms = [
 ["CBQH", "Cán bộ quản lý", "Vai trò người dùng nghiệp vụ: xem lịch, tiến độ, kết quả điểm danh, vi phạm và xác nhận xử lý sự kiện."],
 ["QTHT", "Quản trị hệ thống", "Vai trò quản trị: ngoài chức năng của CBQH còn quản lý camera, vùng giám sát, thời khoá biểu và đăng ký khuôn mặt."],
 ["CSDL", "Cơ sở dữ liệu", ""],
 ["API", "Application Programming Interface", "Giao diện lập trình ứng dụng."],
 ["AI", "Artificial Intelligence", "Trí tuệ nhân tạo."],
 ["RTSP", "Real Time Streaming Protocol", "Giao thức truyền luồng hình ảnh thời gian thực từ camera giám sát."],
 ["go2rtc", "Bộ chuyển tiếp luồng hình", "Thành phần nhận luồng RTSP của camera và phát lại cho trình duyệt qua WebRTC hoặc MSE, không đi qua tiến trình AI."],
 ["WebRTC / MSE", "Web Real-Time Communication / Media Source Extensions", "Công nghệ phát video trực tiếp trên trình duyệt, độ trễ thấp."],
 ["WebSocket", "Kênh hai chiều qua HTTP", "Kênh đẩy khung hình và kết quả nhận diện tới giao diện theo thời gian thực."],
 ["SSE", "Server-Sent Events", "Kênh một chiều đẩy sự kiện (cảnh báo, vi phạm) từ máy chủ tới giao diện."],
 ["ISAPI", "Giao diện lập trình của camera Hikvision", "Dùng để đọc và chỉnh giờ của camera."],
 ["NTP", "Network Time Protocol", "Giao thức đồng bộ giờ; camera được trỏ về máy chủ NTP để giữ giờ đúng."],
 ["Mô hình phát hiện người", "Person detection model", "Mô hình học sâu phát hiện và bám vết người trong từng khung hình, cho biết khung bao và độ tin cậy."],
 ["Mô hình nhận diện khuôn mặt", "Face recognition model", "Mô hình học sâu phát hiện khuôn mặt, trích đặc trưng và so khớp với kho khuôn mặt đã đăng ký để định danh quân nhân."],
 ["Embedding", "Vectơ đặc trưng khuôn mặt", "Chuỗi số đại diện cho khuôn mặt, dùng để so khớp; không phải ảnh gốc."],
 ["Vùng giám sát", "Zone", "Vùng vẽ trên khung hình camera: vùng điểm danh (đếm quân số), vùng cấm (khối chắn trường bắn) hoặc vạch an toàn (đường hai điểm)."],
 ["Ca huấn luyện", "Schedule", "Một mục của thời khoá biểu: nội dung, giờ bắt đầu, giờ kết thúc, đơn vị, sĩ số yêu cầu, dung sai và camera áp dụng."],
 ["Cửa sổ điểm danh", "Check window", "Khoảng N phút đầu giờ và N phút cuối giờ của ca, trong đó hệ thống quét khuôn mặt để chốt quân số."],
 ["Dấu vết hiện diện", "Presence trace", "Mốc thấy đầu tiên, mốc thấy cuối cùng và số lượt quét của từng quân nhân trong cả buổi, dùng để suy ra đi chậm, về sớm, không tham gia."],
 ["Sự kiện", "Event", "Bản ghi cảnh báo thống nhất cho mọi loại: ABSENT, LATE, EARLY_LEAVE, INTRUSION, SYSTEM."],
 ["Xác nhận xử lý", "Acknowledge", "Thao tác của người dùng ghi nhận đã xử lý một sự kiện (kèm người xác nhận, giờ và ghi chú)."],
 ["Retention", "Chính sách lưu trữ", "Quy tắc tự động dọn clip, ảnh cũ và tệp mồ côi để không đầy ổ đĩa."],
 ["GPU", "Graphics Processing Unit", "Bộ xử lý đồ họa NVIDIA dùng tăng tốc suy luận của hai mô hình AI."],
 ["CPS 4.0", "Kiến trúc Chính phủ số 4.0", "Khung kiến trúc áp dụng cho mô hình ứng dụng tổng thể."],
]
rebuild_rows(TBL[2]._tbl, 1, terms)
refs = [
 ["Hợp đồng giao tiếp API (OpenAPI 3.1): docs/api/openapi.yaml", "2026", "Techainer", "Đường dẫn, tham số, mã lỗi của REST API v1"],
 ["Cấu trúc bản tin sự kiện: docs/api/events.schema.json", "2026", "Techainer", "JSON Schema của sự kiện trên kênh SSE"],
 ["Danh mục chức năng AI Giám sát & Chat Bot v0.3 (phần AI Giám sát)", "2026", "Chủ đầu tư", "Danh sách use-case của Cán bộ quản lý và Quản trị hệ thống"],
 ["Tài liệu Thiết kế cơ sở dữ liệu", "2026", "Techainer", "Quyển riêng"],
 ["Tài liệu Hướng dẫn cài đặt và quản trị", "2026", "Techainer", "Quyển riêng"],
]
rebuild_rows(TBL[4]._tbl, 1, refs)

# ------------------------------------------------------------------ Phần II
fill(Paragraph(B[108], doc), "\t" + "%s là phần mềm ứng dụng trí tuệ nhân tạo trên hình ảnh camera giám sát thao trường, giúp Cán bộ quản lý theo dõi huấn luyện đào tạo và huấn luyện chiến đấu mà không phải có mặt tại hiện trường. Phần mềm nhận luồng hình từ camera, đồng thời phát hiện người và nhận diện khuôn mặt, lọc theo vùng điểm danh; tự điểm danh đầu giờ và cuối giờ theo thời khoá biểu và lưu ảnh bằng chứng; suy ra vi phạm giờ giấc (đi chậm, về sớm, không tham gia) từ dấu vết hiện diện cả buổi; phát hiện người đi vào vùng cấm (khối chắn) hoặc vượt vạch an toàn khi bắn đạn thật. Mọi cảnh báo được gom về một kho sự kiện thống nhất, đẩy tới giao diện theo thời gian thực và có thao tác xác nhận xử lý. Quản trị hệ thống khai báo camera, vùng giám sát, thời khoá biểu và đăng ký khuôn mặt quân nhân." % PROJECT)
cur = Cursor(B[110])
cur.add(bullet("Trong phạm vi: nhận luồng hình camera (RTSP), chuyển tiếp xem trực tiếp (go2rtc), phát hiện người, nhận diện khuôn mặt, lọc vùng điểm danh, điểm danh theo thời khoá biểu và ảnh bằng chứng, vi phạm giờ giấc, giám sát vùng cấm và vạch an toàn, kho sự kiện thống nhất (SSE, xác nhận xử lý, clip), đồng bộ giờ camera, chính sách lưu trữ, giao diện web cho Cán bộ quản lý và Quản trị hệ thống, REST API v1."))
cur.add(bullet("Ngoài phạm vi: hệ thống quản lý nghiệp vụ đào tạo bên ngoài (duyệt biên bản của chỉ huy, quản lý lớp, đội học), thiết bị camera và mạng truyền dẫn, hạ tầng kỹ thuật – công nghệ dùng chung và các phần mềm khác thuộc dự án (Dashboard, Trợ lý ảo, phần mềm mô phỏng)."))
cp = Cursor(B[118])
cp.add(body_p("Phần mềm được mô tả trong tài liệu này là **Phần mềm Camera giám sát ứng dụng AI giám sát huấn luyện**, thuộc tầng ứng dụng; nhận dữ liệu cấu hình và hình ảnh từ thiết bị camera ở tầng hạ tầng, và cung cấp sự kiện, kết quả điểm danh cho hệ thống quản lý nghiệp vụ qua API và kênh SSE."))

# kiến trúc
body.remove(B[130])
arch_cur = Cursor(B[129])
arch_cur.add(body_p("Hệ thống gồm các thành phần sau (tên thành phần dùng thống nhất trong toàn tài liệu):"))
for t in [
 "**Camera giám sát và go2rtc**: camera phát luồng RTSP; go2rtc nhận luồng và phát lại cho trình duyệt qua WebRTC/MSE nên hình trực tiếp không đi qua tiến trình AI.",
 "**Lớp API và xác thực**: dịch vụ FastAPI cung cấp REST API v1, WebSocket (khung hình, kết quả), SSE (sự kiện); xác thực bằng phiên cookie HttpOnly ký HMAC; phân quyền Cán bộ quản lý và Quản trị hệ thống.",
 "**Bộ xử lý video theo camera**: mỗi camera đang chạy có một bộ xử lý riêng, đọc khung hình và điều phối vòng AI; các camera chạy song song.",
 "**Hai mô hình AI chạy song song** trên cùng khung hình: mô hình phát hiện người (kèm bám vết) và mô hình nhận diện khuôn mặt (định danh quân nhân).",
 "**Lõi nghiệp vụ**: lọc theo vùng; dấu vết hiện diện; điểm danh theo thời khoá biểu; giám sát an toàn (vùng cấm, vạch an toàn); kho sự kiện thống nhất; đồng bộ giờ camera; chính sách lưu trữ.",
 "**Tầng dữ liệu**: thư mục data/ chứa cấu hình (camera, vùng, thời khoá biểu, tài khoản), hồ sơ và mẫu khuôn mặt, biên bản điểm danh, ảnh bằng chứng, kho sự kiện, ảnh và đoạn video (clip) của sự kiện.",
 "**Giao diện web (Web UI)**: giao diện HTML/CSS/JS phục vụ trực tiếp từ dịch vụ; mở trên trình duyệt, xem hình trực tiếp, bảng, biểu đồ, thẻ cảnh báo.",
]:
    arch_cur.add(bullet(t))
arch_cur.add(picture_p(IMG["arch"], 15.5, 16))
arch_cur.add(caption("Hình %d: Mô hình kiến trúc tổng thể của hệ thống" % next_fig()))
arch_cur.add(body_p("Luồng xử lý mỗi khung hình trong dịch vụ AI được tổ chức theo thứ tự sau:"))
for t in [
 "Nhận khung hình từ RTSP (hoặc tệp video khi chạy thử).",
 "Phát hiện người (kèm bám vết) và nhận diện khuôn mặt chạy song song trên cùng khung hình.",
 "Lọc theo vùng điểm danh để có sĩ số trong vùng.",
 "Ghi dấu vết hiện diện từng quân nhân trong cả buổi (không chỉ hai mốc đầu giờ, cuối giờ).",
 "Soi vùng cấm và vạch an toàn, phát sự kiện INTRUSION khi vi phạm.",
 "Chốt mốc điểm danh khi hết cửa sổ, lập biên bản và bảng vi phạm giờ giấc.",
 "Ghi mọi cảnh báo vào kho sự kiện thống nhất; đẩy khung hình qua WebSocket và sự kiện qua SSE tới Web UI.",
]:
    arch_cur.add(bullet(t))
arch_cur.add(picture_p(IMG["pipe"], 11.5, 14))
arch_cur.add(caption("Hình %d: Luồng xử lý mỗi khung hình" % next_fig()))

tech = [
 "Dịch vụ AI giám sát: Python 3.10, FastAPI (REST, WebSocket, SSE), Pydantic kiểm tra dữ liệu vào, tiến trình đơn chạy nhiều camera song song.",
 "Phát hiện người và bám vết: mô hình học sâu phát hiện người cùng bộ bám vết nhiều đối tượng (ByteTrack); chạy trên GPU NVIDIA (CUDA) hoặc CPU, chọn tự động theo phần cứng lúc khởi động.",
 "Nhận diện khuôn mặt: mô hình phát hiện và trích đặc trưng khuôn mặt chạy trên ONNX Runtime (GPU hoặc CPU); so khớp độ tương đồng cosin với ngưỡng cấu hình; cho phép nhiều mẫu mỗi người, gồm mẫu chụp từ chính camera.",
 "Xử lý hình ảnh: OpenCV, NumPy; ffmpeg dựng clip sự kiện (5 giây trước và 5 giây sau thời điểm vi phạm).",
 "Chuyển tiếp xem trực tiếp: go2rtc (RTSP sang WebRTC/MSE); dự phòng cuối là luồng MJPEG thu nhỏ khi go2rtc không khả dụng. Tiến trình AI làm proxy cho API và WebSocket của go2rtc dưới tiền tố /go2rtc/.",
 "Lưu trữ: tệp JSON và ảnh/video trong thư mục data/ (cấu hình, kho sự kiện tối đa 500 sự kiện gần nhất, biên bản điểm danh); mật khẩu băm PBKDF2; chính sách retention tự dọn.",
 "Giao diện: HTML, CSS, JavaScript thuần phục vụ từ dịch vụ; trình phát player.js dùng go2rtc; vẽ lớp phủ AI và vùng giám sát trên canvas.",
 "Triển khai: Docker Compose gồm dịch vụ horus-ai và go2rtc chạy network host; bản GPU dùng thêm tệp docker-compose.gpu.yml (yêu cầu NVIDIA Container Toolkit); cổng web mặc định 8199, cấu hình bằng biến môi trường (tệp .env).",
]
tc_ = Cursor(B[131])
for t in tech: tc_.add(bullet(t))
body.remove(B[132])
conn = [
 "**Camera giám sát**: kết nối RTSP (TCP) từ dịch vụ tới camera; camera Hikvision còn cung cấp ISAPI (HTTP, xác thực digest) để đọc và chỉnh giờ. Mật khẩu camera nằm trong địa chỉ nguồn, được che khi hiển thị và khi ghi nhật ký.",
 "**go2rtc**: API nội bộ chỉ nghe địa chỉ localhost (cổng 1984); luồng RTSP restream nghe localhost; WebRTC dùng cổng 8555 cho mạng nội bộ. Trình duyệt không gọi thẳng go2rtc mà đi qua proxy /go2rtc/ của dịch vụ.",
 "**Máy chủ NTP**: camera được trỏ tới máy chủ NTP (địa chỉ IP, cấu hình được) để tự giữ giờ đúng; ảnh bằng chứng điểm danh mang giờ trên đồng hồ camera.",
 "**Hệ thống quản lý bên ngoài**: nhận sự kiện qua kênh SSE /api/v1/events/stream hoặc tra cứu qua REST /api/v1/events; cấu hình hiện do dịch vụ tự giữ, khi nối hệ thống quản lý chỉ cần đồng bộ xuống các tệp cấu hình. Kết nối LGSP/NGSP/SSO không thuộc phạm vi hiện tại.",
 "**Trình duyệt**: HTTPS (hoặc HTTP trong mạng nội bộ), WebSocket /ws, SSE; phiên đăng nhập bằng cookie HttpOnly, cờ Secure tự bật khi truy cập qua HTTPS.",
]
cc = Cursor(B[133])
for t in conn: cc.add(bullet(t))
body.remove(B[134])
actors = [
 ["1", "Cán bộ quản lý (CBQH)", "Theo dõi lịch và tiến độ huấn luyện; xem giám sát quân số, ảnh điểm danh đầu buổi và cuối buổi, vi phạm giờ giấc; xem giám sát an toàn bắn đạn thật, ảnh và clip vi phạm; xác nhận xử lý sự kiện.", "Người dùng nội bộ"],
 ["2", "Quản trị hệ thống (QTHT)", "Có đầy đủ quyền của CBQH; khai báo thiết bị camera, vùng giám sát, thời khoá biểu và ca điểm danh; đăng ký khuôn mặt; bật, tắt xử lý AI từng camera; đồng bộ giờ camera.", "Người dùng nội bộ"],
 ["3", "Camera giám sát", "Thiết bị cung cấp luồng hình RTSP (và ISAPI để đọc, chỉnh giờ).", "Thiết bị ngoài"],
 ["4", "Hệ thống quản lý nghiệp vụ bên ngoài", "Nhận sự kiện và kết quả điểm danh qua SSE, REST API.", "Hệ thống ngoài"],
]
rebuild_rows(TBL[5]._tbl, 1, actors)

# ------------------------------------------------------------------ đặc tả chức năng
def fspec(**k): return k
U = []
A = []
U.append(fspec(
 name="Đăng nhập, đăng xuất và thông tin cá nhân", actor="CBQH, QTHT",
 desc="Người dùng đăng nhập bằng tài khoản và mật khẩu; hệ thống cấp phiên (cookie HttpOnly) và hiển thị menu theo vai trò. Người dùng đổi mật khẩu và tên hiển thị của chính mình, đăng xuất khi kết thúc.",
 pre="Tài khoản đã được tạo; máy chủ đang chạy.", post="Người dùng vào màn Lịch và Tiến độ với menu đúng vai trò; hoặc quay về màn đăng nhập sau khi đăng xuất.",
 main=[("(1) Nhập tài khoản và mật khẩu, bấm Đăng nhập", "(1) POST /api/v1/auth/login: kiểm tra mật khẩu (băm PBKDF2), cấp cookie phiên ký HMAC, trả vai trò và tên hiển thị"),
       ("(2) Xem menu theo vai trò", "(2) Giao diện gọi GET /api/v1/auth/me, ẩn nhóm Quản trị hệ thống với CBQH"),
       ("(3) Mở Thông tin cá nhân, đổi tên hiển thị hoặc mật khẩu", "(3) PATCH /api/v1/auth/profile; POST /api/v1/auth/password (cần mật khẩu cũ)"),
       ("(4) Bấm Đăng xuất", "(4) POST /api/v1/auth/logout xoá cookie phiên")],
 alt=[("", "(1.1) Sai tài khoản hoặc mật khẩu: HTTP 401; đăng nhập sai nhiều lần liên tiếp: HTTP 429 (giới hạn tần suất theo địa chỉ IP)"),
      ("", "(3.1) Mật khẩu cũ sai: HTTP 400; mật khẩu mới không hợp lệ: HTTP 422"),
      ("", "(*) Phiên hết hạn (12 giờ) hoặc bị vô hiệu: mọi API trả HTTP 401, giao diện quay về màn đăng nhập")],
 rules=["BR1: Mọi API (trừ trang chủ, tệp tĩnh, đăng nhập, tình trạng hệ thống, giờ máy chủ, cấu hình công khai) đều yêu cầu phiên hợp lệ.", "BR2: Chỉ QTHT được tạo, sửa, xoá camera, vùng, ca, đăng ký khuôn mặt, bật tắt camera và điểm danh thủ công; CBQH gọi các API này nhận HTTP 403.", "BR3: Đổi mật khẩu tăng số phiên bản (token_version) của tài khoản nên mọi phiên cũ lập tức vô hiệu."],
 logic=["Phiên là chuỗi ký HMAC bằng khoá bí mật của máy chủ, gồm tên tài khoản, vai trò, hạn dùng và số phiên bản; middleware kiểm tra ở mọi request HTTP, kênh WebSocket tự kiểm cookie ở bước bắt tay.", "Tài khoản lưu trong data/users.json, mật khẩu băm PBKDF2 (120.000 vòng); hai tài khoản mặc định được dựng lần chạy đầu, mật khẩu ban đầu lấy từ biến môi trường và phải đổi ngay sau khi cài.", "Cookie đặt cờ Secure khi trình duyệt truy cập qua HTTPS (đọc tiêu đề X-Forwarded-Proto khi đứng sau proxy)."],
 ui=[("1", "Tài khoản", "Ô nhập", "Tên tài khoản", "Bắt buộc"), ("2", "Mật khẩu", "Ô nhập (ẩn)", "Mật khẩu", "Bắt buộc"), ("3", "Đăng nhập", "Nút", "Gửi thông tin xác thực", "Khoá khi đang xử lý"), ("4", "Thông tin cá nhân", "Menu ở góc trái dưới", "Đổi tên hiển thị, đổi mật khẩu", "Cần mật khẩu cũ"), ("5", "Đăng xuất", "Mục menu", "Kết thúc phiên", "-")],
 fig="login"))
U.append(fspec(
 name="Theo dõi lịch và tiến độ huấn luyện", actor="CBQH, QTHT",
 desc="Màn Lịch và Tiến độ tổng hợp các ca huấn luyện toàn đơn vị: ngày, ca, loại (đào tạo hoặc chiến đấu), nội dung, đơn vị, khung giờ, trạng thái (chưa tới giờ, đang điểm danh đầu giờ, đang diễn ra, đang điểm danh cuối giờ, đã kết thúc), tiến độ thực tế và quân số. Mở chi tiết từng ca để xem thông tin bài học, sĩ số đầu buổi và cuối buổi, hình ảnh trực tiếp của ca đang diễn ra.",
 pre="Đã đăng nhập; thời khoá biểu đã có ca.", post="Hiển thị tổng hợp và chi tiết ca theo bộ lọc.",
 main=[("(1) Mở màn Lịch và Tiến độ, chọn tab Tất cả, Huấn luyện đào tạo hoặc Huấn luyện chiến đấu", "(1) GET /api/v1/summary/training (date_from, date_to, training_type, shift, state, q) trả chỉ số và danh sách ca"),
       ("(2) Chọn khoảng ngày, ca, trạng thái hoặc nhập từ khoá", "(2) Làm mới danh sách theo bộ lọc; thẻ chỉ số cập nhật"),
       ("(3) Xem tiến độ thực tế từng ca", "(3) Tiến độ tính theo thời gian ca thực sự diễn ra so với khung giờ kế hoạch"),
       ("(4) Bấm Xem chi tiết", "(4) Hiển thị màn chi tiết ca: bài học, giáo viên, thao trường, đội học, sĩ số chuẩn, đầu buổi, cuối buổi và khung hình trực tiếp nếu ca đang diễn ra")],
 alt=[("", "(4.1) Ca đã kết thúc hoặc camera không chạy: khung hình hiển thị thông báo Ca không diễn ra, camera không chạy"),
      ("", "(*) Ca đã kết thúc nhưng chưa có biên bản: dòng ca hiển thị Không có biên bản")],
 rules=["BR1: Ca hiển thị theo phạm vi ngày đã khai (date_from, date_to, weekdays); không khai thì lặp mọi ngày.", "BR2: Ca đêm vắt qua nửa đêm (ví dụ 21:00 đến 05:00) được gắn vào ngày bắt đầu ca; mốc cuối giờ ghi vào biên bản của ngày bắt đầu.", "BR3: Thẻ Quân số thực tế / yêu cầu lấy theo số người camera đang thấy trong vùng điểm danh."],
 logic=["Trạng thái ca tính từ giờ hiện tại và cửa sổ điểm danh: chưa tới giờ, check_start, running, check_end, finished.", "Các thẻ chỉ số: số lớp đang huấn luyện, số camera trực tuyến trên tổng số, quân số thực tế trên yêu cầu, số vi phạm giờ giấc trong phạm vi lọc.", "Số liệu cập nhật khi mở màn và theo chu kỳ làm mới; giờ máy chủ hiển thị ở góc trên phải."],
 ui=[("1", "Tab loại huấn luyện", "Tab", "Tất cả, Huấn luyện đào tạo, Huấn luyện chiến đấu", "-"), ("2", "Bộ lọc", "Ô chọn ngày, danh sách, ô tìm", "Từ ngày, Đến ngày, ca, trạng thái, tìm theo tên ca, bài học, đơn vị", "-"), ("3", "Thẻ chỉ số", "Hiển thị", "Lớp đang huấn luyện; Camera trực tuyến / tổng số; Quân số thực tế / yêu cầu; Vi phạm giờ giấc", "-"), ("4", "Bảng lịch", "Bảng", "Ngày, ca, loại, nội dung, đơn vị, khung giờ, trạng thái, tiến độ, quân số", "-"), ("5", "Xem chi tiết", "Nút theo dòng", "Mở màn chi tiết ca", "-")],
 fig="progress"))
U.append(fspec(
 name="Giám sát quân số: điểm danh đầu buổi và cuối buổi", actor="CBQH, QTHT",
 desc="Hệ thống tự mở phiên điểm danh N phút đầu giờ và N phút cuối giờ của từng ca theo thời khoá biểu, nhận diện khuôn mặt quân nhân trong vùng điểm danh, chốt số có mặt, số vắng và lưu ảnh bằng chứng. Cán bộ xem nhật ký, đối chiếu đầu buổi và cuối buổi, mở ảnh bằng chứng, xuất báo cáo CSV.",
 pre="Ca đã khai trong thời khoá biểu; camera của ca đang chạy; quân nhân đã đăng ký khuôn mặt.", post="Biên bản điểm danh của ca được ghi kèm ảnh bằng chứng từng mốc.",
 main=[("(1) Mở Nhật ký điểm danh", "(1) GET /api/attendance-logs trả danh sách biên bản, tổng lượt điểm danh, tỷ lệ đủ quân số"),
       ("(2) Lọc theo đơn vị, ca, ngày, trạng thái, từ khoá", "(2) Lọc phía giao diện trên dữ liệu đã tải"),
       ("(3) Bấm Xem chi tiết một dòng", "(3) Hiển thị cửa sổ chi tiết: thông tin ca, sĩ số yêu cầu, đủ giờ, đi chậm, về sớm, không tham gia, chỉ huy duyệt, bảng đối chiếu Đầu giờ và Cuối giờ"),
       ("(4) Xem ảnh bằng chứng đầu giờ và cuối giờ", "(4) GET /api/v1/sessions/{id}/checks trả các mốc và đường dẫn ảnh bằng chứng"),
       ("(5) Bấm Xuất báo cáo CSV", "(5) Giao diện kết xuất nhật ký đang lọc ra tệp CSV")],
 alt=[("", "(*) Quân số thiếu: dòng nhật ký mang trạng thái Thiếu N quân nhân, liệt kê tên quân nhân vắng theo từng mốc"),
      ("", "(*) Không có khung hình trong 5 giây cuối cửa sổ: dùng khung tốt nhất trong toàn cửa sổ làm bằng chứng"),
      ("", "(*) Cửa sổ còn lại dưới 15 giây khi tới giờ mở: bỏ qua, không mở phiên")],
 rules=["BR1: Quân nhân chỉ tính là có mặt khi được nhận diện tối thiểu 3 lượt quét trong cửa sổ.", "BR2: Cửa sổ mặc định 5 phút (khai riêng từng ca bằng check_window_mins); đầu giờ bắt đầu từ giờ vào ca, cuối giờ kết thúc đúng giờ ra ca.", "BR3: Ảnh bằng chứng lấy từ 5 giây cuối cửa sổ, vẽ nhãn và đóng dấu giờ theo đồng hồ camera.", "BR4: Điểm danh đột xuất do QTHT kích hoạt thủ công (POST /api/attendance/start) được ghi là mốc Đột xuất."],
 logic=["AttendanceManager tính cửa sổ điểm danh của từng ca (kể cả ca đêm), mở phiên khi tới giờ, nhận danh sách quân nhân nhận diện được từ mỗi khung hình và cộng dồn trong suốt cửa sổ.", "Khi hết cửa sổ, phiên được chốt thành một mốc (check) ghi vào attendance_logs.json: số có mặt, danh sách vắng, số lượt quét, đường dẫn ảnh bằng chứng.", "Chi tiết quy trình xem Quy trình 1 (mục III)."],
 ui=[("1", "Thẻ chỉ số", "Hiển thị", "Tổng lượt điểm danh; Tỷ lệ đủ quân số; Lượt vắng mặt / cảnh báo", "-"), ("2", "Bộ lọc", "Danh sách, ô chọn ngày, ô tìm", "Đơn vị, ca, từ ngày, đến ngày, tên bài học, trạng thái", "-"), ("3", "Bảng nhật ký", "Bảng", "Thời gian, ca, bài học, đơn vị, sĩ số yêu cầu, đầu giờ, cuối giờ, bằng chứng, quân nhân vắng, trạng thái", "-"), ("4", "Xem chi tiết", "Nút theo dòng", "Mở cửa sổ chi tiết biên bản", "-"), ("5", "Xuất báo cáo CSV", "Nút", "Tải nhật ký điểm danh dạng CSV", "-")],
 fig="logs"))
U.append(fspec(
 name="Giám sát vi phạm giờ giấc: đi chậm, về sớm, không tham gia", actor="CBQH, QTHT",
 desc="Từ dấu vết hiện diện của từng quân nhân trong cả buổi, hệ thống xác định Đi chậm, Về sớm hoặc Không tham gia và tổng hợp thành bảng vi phạm của ca. Người vừa đi chậm vừa về sớm vẫn được ghi đúng cả hai, không bị xếp nhầm thành không tham gia.",
 pre="Ca có biên bản điểm danh hoặc đang diễn ra; quân nhân đã đăng ký khuôn mặt.", post="Bảng vi phạm giờ giấc của ca hiển thị đúng từng quân nhân; sự kiện LATE, EARLY_LEAVE được ghi vào kho sự kiện.",
 main=[("(1) Mở chi tiết ca (từ Lịch và Tiến độ hoặc Nhật ký điểm danh)", "(1) GET /api/v1/sessions/{id}/attendance (violation, q) trả tổng hợp và từng quân nhân"),
       ("(2) Lọc theo loại vi phạm (đi chậm, về sớm, vắng) hoặc tìm tên", "(2) Trả các dòng gồm trạng thái, loại vi phạm, mốc thấy đầu tiên, mốc thấy cuối cùng, số phút chậm, số phút về sớm"),
       ("(3) Xem tổng hợp đủ giờ, đi chậm, về sớm, không tham gia", "(3) AttendanceSummary: required, present, absent, late, early_leave")],
 alt=[("", "(*) Máy chủ khởi động lại giữa buổi: không kết luận đi chậm cho quân nhân vì không biết ai có mặt từ trước"),
      ("", "(*) Buổi chưa tới giờ kết luận về sớm: chưa đánh giá về sớm")],
 rules=["BR1: Quân nhân phải có tối thiểu 3 lượt quét trải trên ít nhất 2 giây mới được coi là có mặt thật.", "BR2: Đi chậm khi mốc thấy đầu tiên sau (giờ bắt đầu cộng dung sai đi chậm); số phút chậm tính từ giờ bắt đầu.", "BR3: Về sớm khi đã qua (giờ kết thúc trừ dung sai về sớm) mà mốc thấy cuối cùng trước thời điểm đó.", "BR4: Không tham gia khi không đủ dấu vết hiện diện; dung sai mặc định 5 phút, khai riêng từng ca."],
 logic=["SessionPresence ghi mỗi lượt quét: mốc đầu, mốc cuối, số lượt quét theo từng người; build_records suy ra trạng thái present, violation hoặc absent.", "Sự kiện LATE phát đúng một lần cho mỗi người khi vừa xác định đi chậm; EARLY_LEAVE phát khi chốt cuối buổi.", "Chi tiết quy trình xem Quy trình 2 (mục III)."],
 ui=[("1", "Bảng đối chiếu đầu buổi, cuối buổi", "Bảng", "Mốc, giờ chốt, số có mặt, số vắng, tên quân nhân vắng, số lượt quét", "-"), ("2", "Ô tổng hợp", "Hiển thị", "Đủ giờ, Đi chậm, Về sớm, Không tham gia", "-"), ("3", "Bảng quân số tham gia trong ca", "Bảng", "Quân nhân, trạng thái, mốc thấy đầu, mốc thấy cuối, số phút chậm, số phút về sớm", "-"), ("4", "Bộ lọc loại vi phạm", "Danh sách", "Tất cả, đi chậm, về sớm, vắng", "-")],
 fig="logdetail"))
U.append(fspec(
 name="Giám sát bảo đảm an toàn bắn đạn thật", actor="CBQH, QTHT",
 desc="Trung tâm giám sát an toàn hiển thị tình trạng từng camera trường bắn (Bình thường hoặc có xâm nhập), phát hiện đối tượng đi vào khu vực trường bắn, vào vùng cấm (khối chắn) hoặc vượt vạch an toàn; có ảnh và đoạn video quanh thời điểm vi phạm.",
 pre="Đã khai vùng cấm hoặc vạch an toàn trên camera; camera đang chạy.", post="Cảnh báo xâm nhập hiển thị tức thời, kèm ảnh và clip.",
 main=[("(1) Mở An toàn bắn đạn thật", "(1) GET /api/v1/summary/safety (date) trả tình trạng chung, số sự kiện chờ xử lý, từng camera"),
       ("(2) Chọn tab Tất cả, Huấn luyện đào tạo hoặc Huấn luyện chiến đấu; tìm theo camera, khu vực, trạng thái", "(2) Lọc danh sách camera"),
       ("(3) Bấm Xem chi tiết một camera", "(3) Hiển thị khung hình trực tiếp, danh sách Phát hiện xâm nhập và Nhật ký vi phạm đã xử lý"),
       ("(4) Khi có xâm nhập, xem cảnh báo đỏ", "(4) Sự kiện INTRUSION đẩy qua SSE và WebSocket; giao diện hiện thẻ cảnh báo và tăng số chuông thông báo")],
 alt=[("", "(*) Camera chưa chạy: trạng thái ngoại tuyến, không có phát hiện"),
      ("", "(*) Cùng một người ra vào vùng nhiều lần trong 60 giây: không báo lặp")],
 rules=["BR1: Vùng cấm: có người ở bên trong là vi phạm; vạch an toàn: có người cắt qua vạch là vi phạm.", "BR2: Chống rung nhiễu: biên độ trễ quanh mép vùng (12 px ở khung rộng chuẩn), tối thiểu 2 khung liên tục ở trạng thái mới.", "BR3: Mỗi vùng chỉ có một biên bản mở tại một thời điểm; người vào thêm hoặc vừa định danh được thì cập nhật biên bản, không tạo sự kiện mới.", "BR4: Hai lần báo của cùng một vùng cách nhau tối thiểu 3 giây; cùng một track không báo lại trong 60 giây."],
 logic=["SafetyMonitor lấy điểm chân của khung bao người, so với đa giác vùng cấm hoặc đoạn vạch an toàn đã quy đổi theo kích thước khung hình.", "Khi mở biên bản: lưu ảnh, quay clip 5 giây trước và 5 giây sau, ghi sự kiện INTRUSION mức nghiêm trọng, đẩy SSE tức thời; biên bản đóng khi vùng trống đủ thời gian chờ.", "Chi tiết quy trình xem Quy trình 3 (mục III)."],
 ui=[("1", "Trạng thái chung", "Nhãn", "Bình thường hoặc có xâm nhập", "-"), ("2", "Tab loại huấn luyện", "Tab", "Tất cả, đào tạo, chiến đấu", "-"), ("3", "Bộ lọc", "Ô tìm, danh sách", "Tìm theo camera, khu vực, bài học; lọc trạng thái", "-"), ("4", "Bảng camera", "Bảng", "STT, vị trí camera, tên bài học, loại, trạng thái", "-"), ("5", "Xem chi tiết", "Nút", "Mở chi tiết camera: Phát hiện xâm nhập, Nhật ký vi phạm đã xử lý", "-")],
 fig="safety"))
U.append(fspec(
 name="Lịch sử vi phạm an toàn và xác nhận xử lý", actor="CBQH, QTHT",
 desc="Tra lại toàn bộ cảnh báo xâm nhập vùng cấm và vượt vạch an toàn, xem ảnh và clip, xác nhận đã xử lý kèm ghi chú. Thẻ cảnh báo ở màn Giám sát trực tiếp và chuông thông báo cũng cho phép xác nhận nhanh.",
 pre="Đã đăng nhập; có sự kiện trong kho.", post="Sự kiện được đánh dấu đã xử lý, lưu người xác nhận, giờ và ghi chú.",
 main=[("(1) Mở Lịch sử vi phạm, chọn khoảng ngày, loại, camera, trạng thái, bấm Lọc", "(1) GET /api/v1/events (type, camera_id, acked, date_from, date_to, zone_rule, page) trả danh sách phân trang"),
       ("(2) Xem ảnh vi phạm và bấm Clip", "(2) Ảnh lấy từ snapshot_url; GET /api/v1/events/{id}/clip trả đoạn video"),
       ("(3) Bấm Xác nhận xử lý, nhập ghi chú", "(3) POST /api/v1/events/{id}/ack lưu acked, acked_by, acked_at, ack_note"),
       ("(4) Theo dõi cảnh báo mới theo thời gian thực", "(4) Giao diện nghe kênh SSE /api/v1/events/stream (có thể bắt đầu từ since_event_id)")],
 alt=[("", "(3.1) Sự kiện không tồn tại: HTTP 404; sự kiện đã xác nhận trước đó: HTTP 409"),
      ("", "(2.1) Clip chưa dựng xong (sự kiện còn mới): giao diện tự thử lại sau ít giây; không có clip: HTTP 404")],
 rules=["BR1: Mọi người dùng đã đăng nhập (CBQH, QTHT) đều được xác nhận xử lý.", "BR2: Mỗi sự kiện chỉ xác nhận một lần.", "BR3: Kho giữ tối đa 500 sự kiện gần nhất; clip giữ 7 ngày, ảnh giữ 30 ngày (chính sách retention)."],
 logic=["EventStore dùng chung cho mọi loại sự kiện (ABSENT, LATE, EARLY_LEAVE, INTRUSION, SYSTEM) theo events.schema.json; ghi ảnh và JSON ở luồng nền, chỉ phần đẩy SSE chạy ngay.", "Chi tiết quy trình xem Quy trình 6 (mục III)."],
 ui=[("1", "Bộ lọc", "Ô chọn ngày, danh sách", "Từ ngày, Đến ngày, loại, camera, trạng thái", "-"), ("2", "Lọc, Làm mới", "Nút", "Áp dụng bộ lọc, nạp lại", "-"), ("3", "Bảng vi phạm", "Bảng", "Thời gian, camera, vùng, người vi phạm, ảnh, clip, trạng thái, người xử lý, giờ xử lý", "-"), ("4", "Xác nhận xử lý", "Nút theo dòng", "Ghi nhận đã xử lý kèm ghi chú", "Một lần mỗi sự kiện")],
 fig="violations"))

A.append(fspec(
 name="Giám sát trực tiếp và điều khiển xử lý AI", actor="QTHT",
 desc="QTHT xem hình trực tiếp của từng camera (WebRTC/MSE, dự phòng MJPEG), bật hoặc tắt lớp phủ AI (khung bao, vùng), bật và dừng xử lý AI của từng camera; theo dõi dòng sự kiện thời gian thực ở khung bên phải và xác nhận xử lý.",
 pre="Camera đã khai báo; go2rtc chạy (hoặc dùng MJPEG dự phòng).", post="Camera được bật hoặc dừng xử lý; hình trực tiếp hiển thị.",
 main=[("(1) Mở Giám sát trực tiếp", "(1) Liệt kê camera (GET /api/v1/cameras) và dựng ô hình; nối WebSocket /ws nhận khung hình và kết quả"),
       ("(2) Bấm Chạy trên ô camera", "(2) POST /api/v1/cameras/{id}/start (HTTP 202): mở nguồn RTSP, kiểm tra đọc được khung hình, tạo bộ xử lý AI riêng"),
       ("(3) Bấm Xem luồng hoặc phóng to", "(3) Trình phát nối go2rtc qua proxy /go2rtc/; nếu go2rtc tắt thì dùng /api/v1/cameras/{id}/stream.mjpg"),
       ("(4) Bật hoặc tắt lớp phủ AI", "(4) Thêm hoặc bỏ tham số overlay; lớp phủ AI lấy từ /api/v1/cameras/{id}/detections (SSE)"),
       ("(5) Bấm Dừng", "(5) POST /api/v1/cameras/{id}/stop (HTTP 202)")],
 alt=[("", "(2.1) Không mở được nguồn: HTTP 422 hoặc 502 kèm lý do; camera đã chạy: HTTP 409"),
      ("", "(3.1) Camera chưa chạy: lấy luồng hoặc ảnh trả HTTP 409")],
 rules=["BR1: Chỉ QTHT được bật, dừng camera.", "BR2: Luồng MJPEG gửi bản thu nhỏ (rộng tối đa 960 px, chất lượng JPEG 65) để xem mượt qua mạng chậm; ảnh chụp và ảnh bằng chứng vẫn giữ bản gốc.", "BR3: Mật khẩu trong địa chỉ RTSP bị che trong mọi thông báo và nhật ký."],
 logic=["Mỗi camera chạy một CameraRuntime độc lập (bộ xử lý video, quản lý điểm danh, giám sát sĩ số); bật camera thứ hai không phải tắt camera thứ nhất.", "Nguồn RTSP có bộ đọc riêng tự mở lại khi mất kết nối; sự kiện SYSTEM được ghi khi camera mất hoặc nối lại."],
 ui=[("1", "Ô camera", "Thẻ", "Tên camera, trạng thái trực tuyến/ngoại tuyến, hình trực tiếp, khu vực", "-"), ("2", "Chạy / Dừng", "Nút", "Bật hoặc dừng xử lý AI của camera", "Chỉ QTHT"), ("3", "Nguồn video", "Nút", "Chọn nguồn (camera hoặc tệp chạy thử)", "-"), ("4", "Tắt lớp phủ AI", "Nút", "Ẩn khung bao, vùng", "-"), ("5", "Khung Trực tiếp", "Danh sách thẻ", "Sự kiện mới, nút Xác nhận xử lý, liên kết Xem tất cả lịch sử vi phạm", "-")],
 fig="monitoring"))
A.append(fspec(
 name="Cấu hình thời khoá biểu và ca điểm danh", actor="QTHT",
 desc="QTHT khai báo các ca huấn luyện: nội dung, đơn vị, sĩ số yêu cầu, giờ bắt đầu và kết thúc, phạm vi ngày, thứ trong tuần, cửa sổ điểm danh, dung sai đi chậm và về sớm, camera áp dụng. Hệ thống tự kích hoạt giám sát và điểm danh theo cấu hình đã lưu.",
 pre="Đã khai báo ít nhất một camera.", post="Ca được lưu; vòng AI tự mở cửa sổ điểm danh theo ca.",
 main=[("(1) Mở Cấu hình thời khoá biểu, xem danh sách ca và trạng thái", "(1) GET /api/v1/schedules (training_type, unit, enabled)"),
       ("(2) Bấm Thêm ca huấn luyện, nhập thông tin, Lưu", "(2) POST /api/v1/schedules kiểm tra dữ liệu (name, start_time, end_time bắt buộc), lưu schedules.json"),
       ("(3) Sửa một ca", "(3) PATCH /api/v1/schedules/{id}"),
       ("(4) Xoá ca", "(4) DELETE /api/v1/schedules/{id} sau khi xác nhận")],
 alt=[("", "(2.1) Dữ liệu sai (giờ không hợp lệ, thiếu tên): HTTP 422 kèm tên trường sai để giao diện đánh dấu ô nhập"),
      ("", "(3.1) Ca không tồn tại: HTTP 404")],
 rules=["BR1: Không khai phạm vi ngày thì ca lặp mọi ngày; khai date_from, date_to hoặc weekdays (0 = thứ Hai đến 6 = Chủ nhật) thì ca chỉ chạy trong phạm vi đó.", "BR2: Ca có giờ kết thúc nhỏ hơn giờ bắt đầu là ca đêm, vắt qua nửa đêm.", "BR3: Dung sai đi chậm, về sớm và cửa sổ điểm danh mặc định 5 phút khi không khai.", "BR4: Ngoài phạm vi đã khai, hệ thống không mở cửa sổ điểm danh và ca không hiện trong Lịch và Tiến độ."],
 logic=["Ca được chuẩn hoá tại một chỗ (normalize_schedule): điền loại huấn luyện mặc định, camera mặc định, các trường hiển thị còn thiếu.", "Cấu hình lưu trong data/schedules.json và áp dụng ngay cho vòng AI, không cần khởi động lại."],
 ui=[("1", "Thêm ca huấn luyện", "Nút", "Mở biểu mẫu khai ca", "-"), ("2", "Bảng ca", "Bảng", "Ca/nội dung, đơn vị và sĩ số, khung giờ, ngày áp dụng, camera, trạng thái từng mốc", "-"), ("3", "Biểu mẫu ca", "Biểu mẫu", "Tên, đơn vị, ca, loại, giờ, phạm vi ngày, thứ, cửa sổ, dung sai, sĩ số, camera, bật/tắt", "Tên, giờ bắt đầu, giờ kết thúc bắt buộc"), ("4", "Sửa / Xoá", "Biểu tượng", "Cập nhật hoặc xoá ca", "Xác nhận khi xoá")],
 fig="schedulecfg"))
A.append(fspec(
 name="Quản lý vùng giám sát", actor="QTHT",
 desc="QTHT vẽ trên khung hình camera: vùng điểm danh (đếm quân số), vùng cấm (khối chắn trường bắn) hoặc vạch an toàn (đường hai điểm); đặt luật, đối tượng cần phát hiện, bật hoặc tắt vùng.",
 pre="Camera đã khai báo; có khung hình tĩnh (chạy camera hoặc Lấy khung hình Camera).", post="Vùng được lưu và áp dụng ngay cho vòng AI.",
 main=[("(1) Chọn camera, bấm Lấy khung hình Camera", "(1) GET /api/v1/cameras/{id}/snapshot lấy ảnh tĩnh làm nền"),
       ("(2) Bấm Vẽ Vùng Polygon hoặc Vẽ Đường Ranh Giới Tripwire, nhấp các điểm trên khung hình", "(2) Giao diện chuẩn hoá toạ độ về khoảng 0 đến 1 theo khung hình"),
       ("(3) Nhập tên vùng, chọn luật (đếm quân số điểm danh, vùng cấm, cắt qua vạch), đối tượng phát hiện", "(3) Kiểm tra: polygon tối thiểu 3 điểm, vạch đúng 2 điểm, luật khớp loại hình"),
       ("(4) Bấm Lưu vùng", "(4) POST /api/v1/cameras/{id}/zones (hoặc PATCH /api/v1/zones/{id} khi sửa)"),
       ("(5) Bấm Xoá Vùng", "(5) DELETE /api/v1/zones/{id}")],
 alt=[("", "(4.1) Dữ liệu sai (ít điểm, điểm trùng, luật sai loại hình, không bật phát hiện nào): HTTP 422 kèm tên trường"),
      ("", "(4.2) Xung đột (đã có vùng điểm danh trên camera): HTTP 409"),
      ("", "(5.1) Vùng không tồn tại: HTTP 404")],
 rules=["BR1: Mỗi camera có một vùng điểm danh để đếm quân số; có thể có nhiều vùng cấm và vạch an toàn.", "BR2: Vùng tắt vẫn được lưu nhưng không sinh cảnh báo.", "BR3: Hiện bộ phát hiện chỉ nhận diện người; cờ phát hiện vật thể chỉ mang ý nghĩa hiển thị."],
 logic=["ZoneStore giữ cấu hình trong data/zone_rules.json; API cũ /api/zones và API v1 dùng chung kho nên cấu hình không bị lệch.", "Vòng AI lấy hộp bao của các vùng để cắt vùng quan tâm (ROI), giảm tải suy luận.", "Chi tiết quy trình xem Quy trình 5 (mục III)."],
 ui=[("1", "Chọn camera", "Danh sách", "Camera cần vẽ vùng", "-"), ("2", "Vẽ Vùng Polygon / Tripwire", "Nút", "Chế độ vẽ đa giác hoặc vạch", "Polygon tối thiểu 3 điểm; vạch 2 điểm"), ("3", "Lấy khung hình Camera", "Nút", "Lấy ảnh tĩnh làm nền", "-"), ("4", "Tên vùng, luật, đối tượng phát hiện, bật vùng", "Ô nhập, danh sách, ô chọn", "Thuộc tính của vùng", "Tên bắt buộc"), ("5", "Toạ độ chuẩn hoá (JSON)", "Ô văn bản", "Danh sách điểm x, y", "0 ≤ x, y ≤ 1"), ("6", "Lưu vùng / Xoá Vùng", "Nút", "Lưu hoặc xoá vùng", "-")],
 fig="zones"))
A.append(fspec(
 name="Quản lý thiết bị camera", actor="QTHT",
 desc="QTHT thêm, sửa, xoá thiết bị camera (mã, tên, nguồn RTSP hoặc tệp, khu vực, tốc độ xử lý FPS, bật dùng); đọc giờ camera, đồng bộ giờ camera theo giờ máy chủ; bật dừng xử lý.",
 pre="QTHT đã đăng nhập.", post="Danh sách camera được cập nhật; nguồn được đăng ký xuống go2rtc; giờ camera được theo dõi.",
 main=[("(1) Mở Thiết bị camera", "(1) GET /api/v1/cameras (area_name, status) trả danh sách kèm trạng thái"),
       ("(2) Bấm Thêm thiết bị, nhập thông tin, Lưu", "(2) POST /api/v1/cameras (name, source_type, source_uri bắt buộc), lưu cameras.json và đăng ký nguồn xuống go2rtc"),
       ("(3) Sửa thông tin", "(3) PATCH /api/v1/cameras/{id}"),
       ("(4) Xem Giờ camera, bấm Đồng bộ giờ", "(4) GET /api/v1/cameras/{id}/clock đo độ lệch; POST .../clock/sync chỉnh giờ camera theo giờ máy chủ (múi +07:00)"),
       ("(5) Xoá camera", "(5) DELETE /api/v1/cameras/{id}")],
 alt=[("", "(2.1) Dữ liệu sai: HTTP 422; xoá camera đang chạy: HTTP 409"),
      ("", "(4.1) Camera không phải Hikvision hoặc không đọc được giờ: hiển thị Không đọc được giờ camera; lỗi ISAPI: HTTP 502")],
 rules=["BR1: Camera chưa gán thì ca thuộc camera mặc định cam_01.", "BR2: Chế độ giờ camera (CAMERA_CLOCK_MODE): ntp (mặc định, trỏ camera về máy chủ NTP), manual (ghi giờ máy chủ), off (chỉ đọc).", "BR3: Khi camera lệch quá 2 giây mà không tự chỉnh được, hệ thống bù độ lệch khi ghi ảnh bằng chứng để khớp đồng hồ trên camera."],
 logic=["camera_clock đọc và ghi giờ qua ISAPI (HTTP digest), chạy nền: đo độ lệch mỗi 60 giây, đồng bộ mỗi 3600 giây; NTP được kiểm tra mỗi phút.", "Nguồn RTSP được đẩy xuống go2rtc bằng API nội bộ; mật khẩu camera không ra khỏi mạng nội bộ."],
 ui=[("1", "Thêm thiết bị", "Nút", "Mở biểu mẫu thêm camera", "-"), ("2", "Bảng camera", "Bảng", "Mã, tên, nguồn tín hiệu (đã che mật khẩu), khu vực, FPS, trạng thái, giờ camera", "-"), ("3", "Đồng bộ giờ", "Nút", "Chỉnh giờ camera theo giờ máy chủ", "-"), ("4", "Chạy / Xem luồng / Sửa / Xoá", "Nút theo dòng", "Điều khiển và chỉnh sửa camera", "Xác nhận khi xoá")],
 fig="cameras"))
A.append(fspec(
 name="Đăng ký và quản lý khuôn mặt quân nhân", actor="QTHT",
 desc="QTHT đăng ký hồ sơ quân nhân (họ tên, số hiệu, cấp bậc, đơn vị) cùng ảnh khuôn mặt chụp từ webcam hoặc tải lên; bổ sung mẫu chụp từ chính camera giám sát; gán các mặt chưa xác định cho quân nhân; sửa, xoá hồ sơ.",
 pre="QTHT đã đăng nhập.", post="Hồ sơ và đặc trưng khuôn mặt được lưu; vòng AI dùng ngay để định danh.",
 main=[("(1) Nhập họ tên, số hiệu, cấp bậc, đơn vị", "(1) Kiểm tra bắt buộc ở giao diện"),
       ("(2) Chọn Webcam hoặc Tải ảnh, bấm Chụp ảnh khuôn mặt", "(2) Lấy ảnh khuôn mặt"),
       ("(3) Bấm Lưu thông tin và Đăng ký Face ID", "(3) POST /api/faces/register (quyền QTHT): mô hình nhận diện khuôn mặt phát hiện mặt, trích đặc trưng, lưu hồ sơ và ảnh đại diện"),
       ("(4) Chụp nhanh từ camera (khoảng 20 giây) rồi gán cho quân nhân", "(4) POST /api/faces/capture gom mặt rõ nhất; POST /api/faces/{id}/samples gán làm mẫu bổ sung"),
       ("(5) Xem Mặt chưa xác định từ camera và gán cho đúng người", "(5) GET /api/faces/unknown liệt kê; ảnh qua /api/faces/unknown/{uid}/image"),
       ("(6) Sửa hoặc xoá hồ sơ, xoá mẫu", "(6) PUT /api/faces/{id}; DELETE /api/faces/{id}; DELETE /api/faces/{id}/samples")],
 alt=[("", "(3.1) Không có ảnh hợp lệ hoặc không tìm thấy khuôn mặt rõ: HTTP 400, yêu cầu chụp lại"),
      ("", "(4.1) Camera chưa chạy: HTTP 404; không thu được mặt đủ rõ: HTTP 400"),
      ("", "(*) Không mở được webcam: giao diện gợi ý chuyển sang Tải ảnh")],
 rules=["BR1: Mỗi người có tối đa 30 mẫu, trong đó tối đa 10 mẫu tự bổ sung; mẫu quá giống nhau (độ tương đồng từ 0,95) bị loại.", "BR2: Quân nhân được định danh khi độ tương đồng đạt ngưỡng cấu hình (mặc định 0,36 theo tệp cấu hình mẫu).", "BR3: Đổi mô hình nhận diện khuôn mặt thì phải đăng ký lại toàn bộ khuôn mặt.", "BR4: Chỉ lưu đặc trưng và ảnh đại diện; ảnh gốc dùng xong không giữ."],
 logic=["Kho khuôn mặt do FaceEngine quản lý, lưu trong data/ và nạp lại khi có thay đổi; so khớp bằng độ tương đồng cosin kèm biên chống nhầm giữa hai người gần nhau.", "Camera đặt cao cho mặt rất nhỏ nên mẫu chụp từ chính camera giúp nhận diện ổn định hơn so với ảnh đăng ký chụp gần.", "Chi tiết quy trình xem Quy trình 4 (mục III)."],
 ui=[("1", "Họ và tên, Số hiệu quân nhân, Cấp bậc, Đơn vị", "Ô nhập, danh sách", "Thông tin hồ sơ", "Bắt buộc"), ("2", "Webcam / Tải ảnh", "Tab", "Chọn nguồn ảnh khuôn mặt", "-"), ("3", "Chụp ảnh khuôn mặt", "Nút", "Chụp từ webcam", "-"), ("4", "Lưu thông tin và Đăng ký Face ID", "Nút", "Lưu hồ sơ và đặc trưng", "-"), ("5", "Danh sách quân nhân đã đăng ký", "Bảng", "Ảnh, họ tên, số hiệu, cấp bậc, đơn vị, ngày đăng ký, trạng thái, thao tác; có tìm kiếm và lọc", "-"), ("6", "Mặt chưa xác định từ camera", "Khung", "Các mặt camera bắt được nhưng chưa gán", "-")],
 fig="faces"))

fn_rows = []
n = 1
for grp, lst in (("Cán bộ quản lý", U), ("Quản trị hệ thống", A)):
    for f in lst:
        fn_rows.append([str(n), "%s – %s" % (grp, f["name"])]); n += 1
rebuild_rows(TBL[6]._tbl, 1, fn_rows)


# ------------------------------------------------------------------ dựng III..VII
PROC_PROTO = copy.deepcopy(B[141]); strip_fmt(PROC_PROTO)
for x in list(PROC_PROTO):
    if x.tag in (qn("w:bookmarkStart"), qn("w:bookmarkEnd")): PROC_PROTO.remove(x)
F1_PROTO = clone(159); H3_PROTO = clone(160)
T7_PROTO = copy.deepcopy(TBL[7]._tbl); T9_PROTO = copy.deepcopy(TBL[9]._tbl)
htxt = ["CÁC QUY TRÌNH NGHIỆP VỤ", "THIẾT KẾ CƠ SỞ DỮ LIỆU", "THIẾT KẾ GIAO DIỆN LẬP TRÌNH ỨNG DỤNG (API)",
        "THIẾT KẾ CHI TIẾT CÁC THÀNH PHẦN VÀ GIAO DIỆN NGƯỜI DÙNG", "YÊU CẦU PHI CHỨC NĂNG"]
H1 = {k: clone(i, t) for k, i, t in zip(["III", "IV", "V", "VI", "VII"], [140, 152, 155, 158, 204], htxt)}
for k in H1:
    if k != "IV": page_break_before(H1[k])
for el in B[140:206]:
    if el.getparent() is body: body.remove(el)
cur = Cursor(B[139])

def proc_head(text):
    p = copy.deepcopy(PROC_PROTO)
    for x in list(p):
        if x.tag != qn("w:pPr"): p.remove(x)
    p.append(mk_run(text, True))
    return p
def f1(text): return fill(copy.deepcopy(F1_PROTO), text)
def h3(num, text):
    p = copy.deepcopy(H3_PROTO); clear_runs(p)
    p.append(mk_run("%d. %s" % (num, text), True)); return p
def t7(header, rows, proto_idx=7, widths=None): return new_table(proto_idx, header, rows, widths)
def spacer(): return clone(85)

# ---- III
cur.add(H1["III"])
cur.add(body_p("Mục này mô tả sáu quy trình nghiệp vụ cốt lõi của hệ thống. Mỗi quy trình gồm sơ đồ và bảng mô tả từng bước.", indent_first=True))
procs = [
 ("Quy trình điểm danh theo thời khoá biểu", "p1", "Quy trình điểm danh theo thời khoá biểu", [
   ["1", "Khai ca huấn luyện", "QTHT khai ca trong thời khoá biểu: giờ vào ca, giờ ra ca, sĩ số yêu cầu, cửa sổ điểm danh (mặc định 5 phút), dung sai, phạm vi ngày, camera áp dụng.", "Thông tin ca", "Ca lưu trong schedules.json"],
   ["2", "Xác định ca hiệu lực", "Vòng nền kiểm tra các ca có hiệu lực hôm nay (phạm vi ngày, thứ trong tuần, ca đêm vắt qua nửa đêm) và tính hai cửa sổ: đầu giờ và cuối giờ.", "Danh sách ca, giờ hiện tại", "Các cửa sổ điểm danh"],
   ["3", "Mở phiên điểm danh", "Tới giờ cửa sổ thì mở phiên gắn camera của ca; không mở nếu cửa sổ còn dưới 15 giây.", "Cửa sổ, camera", "Phiên điểm danh đang mở"],
   ["4", "Quét khuôn mặt", "Mỗi khung hình: nhận diện khuôn mặt, chỉ tính quân nhân nằm trong vùng điểm danh; cộng dồn lượt quét của từng người.", "Khung hình, kho khuôn mặt, vùng điểm danh", "Tập quân nhân có mặt, số lượt quét"],
   ["5", "Giữ ảnh bằng chứng", "Giữ khung hình tốt nhất trong 5 giây cuối cửa sổ; vẽ nhãn và đóng dấu giờ theo đồng hồ camera.", "Khung hình, độ lệch giờ camera", "Ảnh bằng chứng"],
   ["6", "Chốt mốc", "Hết cửa sổ: quân nhân có tối thiểu 3 lượt quét là có mặt; còn lại là vắng; lập mốc đầu giờ hoặc cuối giờ.", "Số lượt quét", "Mốc điểm danh (có mặt, vắng)"],
   ["7", "Ghi biên bản", "Ghi biên bản ca vào attendance_logs, đối chiếu đầu giờ và cuối giờ; kèm bảng vi phạm giờ giấc (Quy trình 2).", "Các mốc, ảnh", "Biên bản điểm danh"],
   ["8", "Xem kết quả", "Cán bộ xem Lịch và Tiến độ, Nhật ký điểm danh, chi tiết ca và ảnh bằng chứng.", "Bộ lọc", "Danh sách, chi tiết, báo cáo CSV"]]),
 ("Quy trình xác định vi phạm giờ giấc", "p2", "Quy trình xác định vi phạm giờ giấc", [
   ["1", "Ghi dấu vết hiện diện", "Trong cả buổi, mỗi lượt quét ghi mốc thấy đầu tiên, mốc thấy cuối cùng và số lượt quét của từng quân nhân.", "Quân nhân nhận diện được trong vùng", "Dấu vết hiện diện"],
   ["2", "Xác nhận có mặt thật", "Chỉ coi là có mặt khi đủ tối thiểu 3 lượt quét, trải ít nhất 2 giây và từ các khung hình khác nhau.", "Dấu vết", "Có mặt / không đủ căn cứ"],
   ["3", "Xét đi chậm", "Nếu mốc thấy đầu tiên sau (giờ bắt đầu cộng dung sai) thì ghi Đi chậm và số phút chậm; phát sự kiện LATE một lần. Không kết luận nếu hệ thống chỉ bắt đầu quan sát sau hạn có mặt.", "Mốc đầu, giờ bắt đầu, dung sai", "Vi phạm đi chậm"],
   ["4", "Xét về sớm", "Đã qua (giờ kết thúc trừ dung sai) mà mốc thấy cuối cùng trước đó thì ghi Về sớm và số phút; phát sự kiện EARLY_LEAVE.", "Mốc cuối, giờ kết thúc, dung sai", "Vi phạm về sớm"],
   ["5", "Xét không tham gia", "Không đủ dấu vết hiện diện thì xếp Không tham gia.", "Dấu vết", "Trạng thái vắng"],
   ["6", "Tổng hợp", "Lập bảng từng quân nhân (trạng thái, loại vi phạm, mốc đầu, mốc cuối, tổng thời gian) và tổng hợp đủ giờ, đi chậm, về sớm, không tham gia.", "Kết quả bước 3 đến 5", "Bảng vi phạm giờ giấc"],
   ["7", "Hiển thị", "Cán bộ xem bảng trong chi tiết ca và nhật ký điểm danh; lọc theo loại vi phạm.", "Mã phiên, bộ lọc", "Bảng và tổng hợp"]]),
 ("Quy trình giám sát vùng cấm và vạch an toàn", "p3", "Quy trình giám sát vùng cấm và vạch an toàn", [
   ["1", "Khai vùng", "QTHT vẽ vùng cấm (đa giác) hoặc vạch an toàn (hai điểm) trên khung hình camera và đặt luật.", "Toạ độ chuẩn hoá, luật", "Vùng lưu trong zone_rules.json"],
   ["2", "Phát hiện và bám vết", "Mỗi khung hình: phát hiện người, bám vết, lấy điểm chân của khung bao.", "Khung hình", "Khung bao, mã track"],
   ["3", "Kiểm tra vùng và vạch", "Điểm chân trong vùng cấm, hoặc đoạn di chuyển cắt qua vạch.", "Điểm chân, vùng", "Ứng viên vi phạm"],
   ["4", "Lọc rung nhiễu", "Áp biên độ trễ quanh mép (12 px ở khung rộng chuẩn), tối thiểu 2 khung liên tục, thời gian đứng tối thiểu; chặn báo lặp cùng vùng 3 giây, cùng track 60 giây.", "Ứng viên", "Vi phạm đã xác nhận"],
   ["5", "Mở hoặc gộp biên bản", "Chưa có biên bản mở của vùng: mở mới, ghi sự kiện INTRUSION (nghiêm trọng), lưu ảnh, quay clip, đẩy SSE và WebSocket. Đã có: cập nhật tên người vừa định danh, số người tăng.", "Vi phạm, danh tính", "Sự kiện INTRUSION"],
   ["6", "Cảnh báo", "Trung tâm giám sát hiện cảnh báo đỏ; thẻ cảnh báo kèm nút Xác nhận xử lý.", "Sự kiện", "Cảnh báo trên giao diện"],
   ["7", "Đóng biên bản", "Vùng trống đủ thời gian chờ thì đóng biên bản.", "Trạng thái vùng", "Biên bản đóng"]]),
 ("Quy trình đăng ký khuôn mặt quân nhân", "p4", "Quy trình đăng ký khuôn mặt quân nhân", [
   ["1", "Nhập hồ sơ", "QTHT nhập họ tên, số hiệu, cấp bậc, đơn vị.", "Thông tin quân nhân", "Hồ sơ nháp"],
   ["2", "Lấy ảnh", "Chụp từ webcam hoặc tải ảnh lên.", "Ảnh", "Ảnh khuôn mặt"],
   ["3", "Gửi đăng ký", "POST /api/faces/register (quyền QTHT): giải mã ảnh, kiểm tra hợp lệ.", "Ảnh, hồ sơ", "Khung ảnh hợp lệ hoặc lỗi 400"],
   ["4", "Trích đặc trưng", "Mô hình nhận diện khuôn mặt phát hiện mặt, căn chỉnh, trích đặc trưng và chuẩn hoá.", "Khung ảnh", "Vectơ đặc trưng"],
   ["5", "Lưu hồ sơ", "Lưu hồ sơ, ảnh đại diện và mẫu đặc trưng vào kho khuôn mặt.", "Đặc trưng, hồ sơ", "Quân nhân đã đăng ký"],
   ["6", "Tăng cường mẫu", "Chụp nhanh khoảng 20 giây từ chính camera, hoặc gán mặt chưa xác định cho quân nhân, để nhận diện ổn định hơn.", "Mặt camera bắt được", "Mẫu bổ sung"],
   ["7", "Áp dụng", "Vòng AI dùng kho mới ngay để định danh; danh sách quân nhân cập nhật.", "Kho khuôn mặt", "Danh sách đăng ký"]]),
 ("Quy trình cấu hình camera, vùng và thời khoá biểu", "p5", "Quy trình cấu hình camera, vùng giám sát và thời khoá biểu", [
   ["1", "Khai camera", "QTHT nhập mã, tên, nguồn (RTSP hoặc tệp), khu vực, FPS; API kiểm tra dữ liệu (422 nếu sai) và lưu cameras.json.", "Thông tin camera", "Camera đã lưu"],
   ["2", "Đăng ký nguồn", "Đẩy nguồn xuống go2rtc để xem trực tiếp; đọc giờ camera qua ISAPI và đo độ lệch với giờ máy chủ.", "Địa chỉ nguồn", "Luồng xem, độ lệch giờ"],
   ["3", "Đồng bộ giờ", "Lệch quá ngưỡng: trỏ camera về máy chủ NTP (hoặc ghi giờ máy chủ, hoặc bù lệch khi ghi ảnh bằng chứng).", "Độ lệch", "Camera đúng giờ"],
   ["4", "Bật xử lý AI", "QTHT bấm Chạy: kiểm tra đọc được khung hình, tạo bộ xử lý AI riêng cho camera.", "Camera", "Bộ xử lý đang chạy"],
   ["5", "Vẽ vùng", "QTHT vẽ vùng điểm danh, vùng cấm, vạch an toàn và lưu.", "Toạ độ, luật", "Vùng đang hiệu lực"],
   ["6", "Lập thời khoá biểu", "QTHT khai ca, giờ, dung sai, phạm vi ngày và camera áp dụng.", "Thông tin ca", "Ca đã lưu"],
   ["7", "Áp dụng", "Cấu hình lưu trong data/ và có hiệu lực ngay với vòng AI, không cần khởi động lại.", "Cấu hình", "Hệ thống chạy theo cấu hình mới"]]),
 ("Quy trình xác nhận xử lý sự kiện và tra cứu lịch sử vi phạm", "p6", "Quy trình xác nhận xử lý sự kiện và tra cứu lịch sử vi phạm", [
   ["1", "Phát sinh sự kiện", "Vòng AI phát sự kiện ABSENT, LATE, EARLY_LEAVE, INTRUSION hoặc SYSTEM.", "Kết quả AI", "Sự kiện mới"],
   ["2", "Lưu sự kiện", "EventStore gán mã, lưu ảnh và clip, ghi events.json (giữ tối đa 500 sự kiện gần nhất).", "Sự kiện, khung hình", "Bản ghi sự kiện"],
   ["3", "Đẩy thời gian thực", "Đẩy qua SSE /api/v1/events/stream và WebSocket tới các trình duyệt đang mở.", "Sự kiện", "Luồng sự kiện"],
   ["4", "Hiển thị", "Giao diện hiện thẻ cảnh báo, tăng số chuông thông báo.", "Sự kiện", "Thẻ cảnh báo"],
   ["5", "Xem bằng chứng", "Cán bộ mở ảnh và đoạn clip (5 giây trước, 5 giây sau) để đánh giá.", "Mã sự kiện", "Ảnh, clip"],
   ["6", "Xác nhận xử lý", "Cán bộ bấm Xác nhận xử lý, nhập ghi chú; POST /api/v1/events/{id}/ack. Không tồn tại: 404; đã xác nhận: 409.", "Mã sự kiện, ghi chú", "Sự kiện đã xử lý (người, giờ, ghi chú)"],
   ["7", "Tra cứu lịch sử", "Lọc theo ngày, loại, camera, trạng thái; xem lại ảnh và clip.", "Bộ lọc", "Danh sách vi phạm"]]),
]
for i, (title, key, cap, steps) in enumerate(procs, 1):
    cur.add(proc_head(title))
    cur.add(label("Sơ đồ quy trình"))
    cur.add(picture_p(IMG[key], 15.0, 19.5))
    cur.add(caption("Hình %d: %s" % (next_fig(), cap)))
    cur.add(label("Mô tả quy trình"))
    cur.add(t7(["TT", "Tên bước", "Mô tả", "Thông tin đầu vào", "Thông tin đầu ra"], steps, widths=[1.0, 3.0, 6.0, 3.2, 2.8]))
    cur.add(spacer())

# ---- IV
cur.add(H1["IV"])
cur.add(body_p("(Chi tiết tại Quyển Thiết kế Cơ sở dữ liệu). Dữ liệu của phần mềm được lưu dạng tệp trong thư mục data/ gồm: cameras.json (camera), zone_rules.json (vùng giám sát), schedules.json (thời khoá biểu), users.json (tài khoản, mật khẩu băm), kho khuôn mặt và ảnh đại diện (face_avatars, face_samples), attendance_logs.json cùng ảnh bằng chứng (attendance_evidence), events.json cùng ảnh và clip sự kiện (events). Cấu trúc sự kiện thống nhất theo docs/api/events.schema.json.", indent_first=False))

# ---- V: API
cur.add(H1["V"])
cur.add(body_p("API là các phương thức, giao thức kết nối với các thư viện và ứng dụng khác. API là viết tắt của Application Programming Interface – giao diện lập trình ứng dụng. Phần mềm cung cấp REST API (JSON) phiên bản v1 theo hợp đồng OpenAPI 3.1 (docs/api/openapi.yaml), tiền tố /api/v1; hình ảnh đi qua luồng MJPEG hoặc WebSocket, dữ liệu sự kiện đi qua SSE, không nhồi khung hình vào kênh sự kiện. Mọi tài nguyên gắn với camera_id. Xác thực bằng cookie phiên horus_session; thao tác tạo, sửa, xoá cấu hình yêu cầu vai trò QTHT (mã 403 nếu không đủ quyền)."))
oa = yaml.safe_load(open(OPENAPI, encoding="utf-8"))
TAG_DESC = {t["name"]: (t.get("description") or "").split("\n")[0] for t in oa.get("tags", [])}
ops = []
for path, item in oa["paths"].items():
    for m, o in item.items():
        if m not in ("get", "post", "patch", "put", "delete"): continue
        params = [x["name"] for x in (o.get("parameters", []) + item.get("parameters", [])) if "name" in x]
        refs_ = [x["$ref"].split("/")[-1] for x in (o.get("parameters", []) + item.get("parameters", [])) if "$ref" in x]
        rb = o.get("requestBody", {}).get("content", {})
        rbs = [v.get("schema", {}).get("$ref", "").split("/")[-1] for v in rb.values()]
        codes = ", ".join(o.get("responses", {}).keys())
        ops.append(dict(method=m.upper(), path="/api/v1" + path, tag=(o.get("tags") or ["Khác"])[0], summary=o.get("summary", ""), params=params, refs=refs_, body=[b for b in rbs if b], codes=codes))
TAG_ORDER = ["Camera", "Vùng giám sát", "Thời khoá biểu", "Kết quả điểm danh", "Tổng hợp", "Sự kiện", "Đăng nhập", "Hệ thống"]
TAG_SHOW = {"Camera": "Camera và xử lý AI", "Vùng giám sát": "Vùng giám sát", "Thời khoá biểu": "Thời khoá biểu", "Kết quả điểm danh": "Kết quả điểm danh", "Tổng hợp": "Tổng hợp", "Sự kiện": "Sự kiện và xác nhận xử lý", "Đăng nhập": "Đăng nhập và tài khoản", "Hệ thống": "Hệ thống"}
rows = []
for i, tg in enumerate(TAG_ORDER, 1):
    cnt = sum(1 for o in ops if o["tag"] == tg)
    ex = next((o["path"] for o in ops if o["tag"] == tg), "")
    rows.append([str(i), TAG_SHOW[tg], TAG_DESC.get(tg, "") or "Thông tin hệ thống", str(cnt), ex])
rows.append(["", "Tổng", "", str(len(ops)), ""])
cur.add(label("1. Nhóm API"))
cur.add(t7(["TT", "Nhóm API", "Phạm vi", "Số thao tác", "Ví dụ"], rows, widths=[1.0, 3.2, 5.6, 1.8, 4.4]))
cur.add(spacer())
QTHT_PREFIX = ("/api/v1/cameras", "/api/v1/zones", "/api/v1/schedules")
def perm(o):
    if o["method"] == "GET":
        if o["path"].endswith("/clock"): return "QTHT"
        return "Đã đăng nhập" if o["tag"] != "Hệ thống" and not o["path"].endswith("/auth/login") else "Công khai"
    if o["path"].endswith("/auth/login"): return "Công khai"
    if o["path"].startswith(QTHT_PREFIX): return "QTHT"
    return "Đã đăng nhập"
api_rows = []
for i, o in enumerate(ops, 1):
    pr = ", ".join(o["params"] + o["refs"]) or "-"
    if o["body"]: pr = ("Body: " + ", ".join(o["body"]) + ("; " + pr if pr != "-" else ""))
    shown = re.sub(r"\{(camera|zone|schedule|session|event)_id\}", "{id}", o["path"])
    api_rows.append([str(i), "%s %s" % (o["method"], shown), o["summary"] + " (quyền: " + perm(o) + ")", pr, "HTTP " + o["codes"]])
cur.add(label("2. Danh sách API v1"))
cur.add(t7(["TT", "Phương thức và đường dẫn", "Mục đích", "Tham số", "Phản hồi"], api_rows, widths=[1.0, 5.6, 4.2, 3.3, 1.9]))
cur.add(spacer())
legacy = [
 ["1", "WS /ws", "Kênh WebSocket đẩy khung hình, kết quả nhận diện và sự kiện tới giao diện (kiểm cookie phiên ở bước bắt tay).", "Cookie horus_session", "Bản tin JSON: status, frame, event"],
 ["2", "GET/POST /api/faces; POST /api/faces/register", "Danh sách và đăng ký khuôn mặt quân nhân (quyền QTHT khi ghi).", "name, military_id, rank, unit, image hoặc image_base64", "Hồ sơ quân nhân; 400 nếu ảnh không hợp lệ"],
 ["3", "PUT/DELETE /api/faces/{person_id}; POST/DELETE /api/faces/{person_id}/samples", "Sửa, xoá hồ sơ; thêm hoặc xoá mẫu khuôn mặt.", "person_id; unknown_id, indices", "Hồ sơ cập nhật; số mẫu"],
 ["4", "POST /api/faces/capture; GET /api/faces/unknown", "Chụp nhanh khuôn mặt từ camera; liệt kê mặt chưa xác định.", "camera_id, seconds (5 đến 60)", "Mục mặt chưa xác định; 404 nếu camera chưa chạy"],
 ["5", "GET /api/attendance-logs; POST /api/attendance/start; POST /api/attendance/cancel; GET /api/attendance/status", "Nhật ký điểm danh; kích hoạt, huỷ và xem điểm danh thủ công (đột xuất).", "schedule_id", "Biên bản và trạng thái phiên"],
 ["6", "GET /api/zones; GET /api/snapshot; GET /api/events/clip", "Đường dẫn cũ dùng chung kho với API v1, giữ cho giao diện hiện có.", "-", "Tương ứng API v1"],
]
cur.add(label("3. Các điểm cuối bổ sung phục vụ giao diện"))
cur.add(t7(["TT", "Phương thức và đường dẫn", "Mục đích", "Tham số", "Phản hồi"], legacy, widths=[1.0, 5.6, 4.2, 3.3, 1.9]))
cur.add(spacer())
cur.add(body_p("Ghi chú: mã lỗi thông dụng 400 (tham số sai), 401 (chưa đăng nhập hoặc phiên hết hạn), 403 (không đủ quyền), 404, 409 (xung đột trạng thái), 422 (dữ liệu sai, kèm tên trường), 429 (đăng nhập sai nhiều lần), 502 (lỗi giao tiếp camera). Lỗi trả theo dạng Problem gồm title, status, detail và errors.", indent_first=False))

# ---- VI
cur.add(H1["VI"])
def render_phan_he(head, funcs, start_no):
    cur.add(f1(head))
    no = start_no
    for f in funcs:
        cur.add(h3(no, f["name"]))
        cur.add(label("a. Thông tin chức năng"))
        t = copy.deepcopy(T9_PROTO); trs = t.findall(qn("w:tr"))
        kv, sec, two, flow, br = trs[0], trs[5], trs[6], trs[7], trs[13]
        for tr in trs: t.remove(tr)
        def kvrow(a, b_):
            r = copy.deepcopy(kv); row_texts(r, [a, b_]); t.append(r)
        kvrow("Tên chức năng", f["name"]); kvrow("Mô tả", f["desc"]); kvrow("Tác nhân", f["actor"])
        kvrow("Điều kiện trước", f["pre"]); kvrow("Điều kiện sau", f["post"])
        def secrow(tx):
            r = copy.deepcopy(sec); row_texts(r, [tx]); t.append(r)
        def tworow():
            r = copy.deepcopy(two); row_texts(r, ["Tác nhân", "Hệ thống"]); t.append(r)
        def flowrow(a, s):
            r = copy.deepcopy(flow); row_texts(r, [a, s]); t.append(r)
        secrow("Luồng sự kiện chính"); tworow()
        for a_, s_ in f["main"]: flowrow(a_, s_)
        secrow("Luồng sự kiện thay thế"); tworow()
        for a_, s_ in f["alt"]: flowrow(a_, s_)
        secrow("Quy tắc nghiệp vụ")
        for rl in f["rules"]:
            k, v = rl.split(": ", 1)
            r = copy.deepcopy(br); row_texts(r, [k, v]); t.append(r)
        strip_fmt(t)
        cur.add(t); cur.add(spacer())
        cur.add(label("b. Mô tả xử lý"))
        for lg in f["logic"]: cur.add(bullet(lg))
        cur.add(label("c. Giao diện hệ thống"))
        for el_ in screen_block(f["fig"]): cur.add(el_)
        cur.add(body_p("Các thành phần giao diện và hành động:", indent_first=False))
        cur.add(t7(["TT", "Thành phần", "Loại", "Mô tả / hành động", "Ràng buộc"], [list(x) for x in f["ui"]], widths=[1.0, 3.6, 2.6, 5.6, 3.2]))
        cur.add(spacer())
        no += 1
    return no
nxt = render_phan_he("VI.1. PHÂN HỆ NGHIỆP VỤ GIÁM SÁT HUẤN LUYỆN", U, 1)
cur.add(spacer())
render_phan_he("VI.2. PHÂN HỆ QUẢN TRỊ GIÁM SÁT KHU VỰC", A, nxt)

# ---- VII
cur.add(H1["VII"])
NFR = [
 ["1", "Phần cứng và tăng tốc GPU", "Chạy được hai mô hình AI song song trên nhiều camera; hỗ trợ GPU để đạt tốc độ cao.", "Tự dò CPU hoặc GPU NVIDIA lúc khởi động (app/hw.py) và áp mặc định phù hợp; ghi đè bằng biến môi trường (AI_DEVICE, AI_FPS và các biến cỡ ảnh đầu vào của hai mô hình); bản GPU triển khai bằng docker-compose.gpu.yml với NVIDIA Container Toolkit, mỗi dịch vụ giữ 1 GPU; có thể đo trên đúng máy bằng scripts/bench_hw.py và ghi hồ sơ data/hw_profile.json (tự vô hiệu nếu đổi phần cứng).", "AI_FPS mặc định 10 (GPU) hoặc 4 (CPU); cỡ ảnh phát hiện người 1280 (GPU) hoặc 960 (CPU)"],
 ["2", "Đồng bộ giờ camera (NTP)", "Giờ trên ảnh bằng chứng khớp đồng hồ camera và giờ máy chủ.", "Đọc giờ camera qua ISAPI mỗi 60 giây; chế độ ntp (mặc định) trỏ camera về máy chủ NTP, kiểm tra mỗi phút; chế độ manual ghi giờ máy chủ; chế độ off chỉ đọc; lệch quá ngưỡng mà camera không tự chỉnh được thì bù độ lệch khi ghi ảnh bằng chứng; múi giờ ứng dụng APP_TZ mặc định Asia/Ho_Chi_Minh.", "Ngưỡng bù lệch 2 giây"],
 ["3", "Lưu trữ và retention", "Không đầy ổ đĩa khi chạy dài ngày.", "Vòng dọn nền chạy mỗi 60 phút: xoá clip quá 7 ngày, ảnh quá 30 ngày, tệp mồ côi (không còn trong kho sự kiện) quá 1 giờ; nếu ổ đĩa trống dưới 10 % thì xoá tệp cũ nhất; giới hạn số tệp xoá mỗi lần; kho sự kiện giữ 500 bản ghi gần nhất; cấu hình bằng RETENTION_*.", "Clip 7 ngày; ảnh 30 ngày; trống tối thiểu 10 %"],
 ["4", "Hiệu năng xem trực tiếp", "Xem mượt kể cả qua mạng chậm, không làm nghẽn AI.", "go2rtc relay thẳng RTSP sang WebRTC/MSE nên không tốn CPU mã hoá ở tiến trình AI; luồng MJPEG dự phòng thu nhỏ (rộng 960 px, JPEG 65); khung hình phát ra tách khỏi tốc độ AI (STREAM_FPS mặc định 12); mỗi camera một bộ xử lý riêng.", "STREAM_FPS 12; chiều rộng luồng dự phòng 960 px"],
 ["5", "Bảo mật truy cập", "Chỉ người được phép mới xem và thao tác.", "Phiên cookie HttpOnly ký HMAC, hạn 12 giờ; mật khẩu băm PBKDF2; giới hạn tần suất đăng nhập; kiểm tra phiên ở mọi API và ở WebSocket; thao tác cấu hình chỉ QTHT; đổi mật khẩu vô hiệu hoá mọi phiên cũ; API và RTSP của go2rtc chỉ nghe localhost, trình duyệt đi qua proxy có kiểm phiên.", "Hạn phiên 12 giờ"],
 ["6", "Bảo vệ thông tin nhạy cảm", "Không lộ mật khẩu camera và dữ liệu sinh trắc.", "Che mật khẩu trong địa chỉ RTSP ở giao diện và nhật ký; chỉ lưu đặc trưng và ảnh đại diện khuôn mặt; tài khoản ban đầu đổi mật khẩu ngay sau cài đặt; khoá bí mật ký phiên sinh riêng cho từng máy.", "-"],
 ["7", "Độ chính xác nhận diện", "Hạn chế nhận nhầm và báo giả.", "Cần tối thiểu 3 lượt quét trải trên ít nhất 2 giây mới coi là có mặt; ngưỡng tương đồng khuôn mặt cấu hình được (FACE_SIM_THRESHOLD) kèm biên chống nhầm; quét lại vùng đầu cho người chưa định danh; hysteresis và thời gian chờ chống báo lặp vùng cấm.", "-"],
 ["8", "Tin cậy bằng chứng", "Ảnh và clip khớp sự việc.", "Ảnh điểm danh lấy từ 5 giây cuối cửa sổ; clip gồm 5 giây trước và 5 giây sau vi phạm; ảnh, clip lưu theo sự kiện kèm giờ.", "Clip 10 giây quanh sự kiện"],
 ["9", "Sẵn sàng và phục hồi", "Vận hành liên tục.", "Đóng gói Docker, tự khởi động lại (restart: unless-stopped); bộ đọc RTSP tự mở lại khi mất kết nối và ghi sự kiện SYSTEM; điểm cuối /api/v1/system/health; nhật ký dịch vụ xoay vòng (50 MB, 5 tệp).", "-"],
 ["10", "Truy vết", "Biết sự kiện nào, ai xử lý, khi nào.", "Mỗi sự kiện ghi loại, mức, camera, vùng, người, giờ, ảnh, clip; xác nhận xử lý ghi người, giờ, ghi chú; biên bản điểm danh lưu từng mốc kèm ảnh.", "-"],
 ["11", "Khả năng mở rộng", "Thêm camera, vùng, ca; nối hệ thống quản lý.", "Mọi tài nguyên gắn camera_id; nhiều camera chạy song song; hợp đồng OpenAPI và JSON Schema cố định; hệ thống quản lý bên ngoài nhận sự kiện qua SSE hoặc REST.", "-"],
 ["12", "Tương thích giao diện", "Dùng được trên trình duyệt hiện đại.", "Giao diện web đáp ứng nhiều kích thước màn hình, tiếng Việt có dấu; giờ hiển thị theo máy chủ.", "Trình duyệt hiện đại"],
 ["13", "Chuẩn bảo mật cấp cao", "Theo yêu cầu bảo mật của khách hàng.", "Các chuẩn bảo mật cấp cao (mã hoá đường truyền nội bộ, tích hợp SSO) thuộc giai đoạn sau.", "Giai đoạn sau"],
]
cur.add(t7(["TT", "Nhóm yêu cầu", "Yêu cầu", "Giải pháp đáp ứng", "Chỉ tiêu định lượng"], NFR, widths=[1.0, 2.8, 3.0, 6.6, 2.6]))


# ------------------------------------------------------------------ rà soát thương hiệu
def sweep(root):
    for t in root.iter(qn("w:t")):
        if t.text and "Trí Nam" in t.text:
            t.text = t.text.replace("Công ty Cổ phần Tập đoàn Trí Nam", COMPANY).replace("Trí Nam", "Techainer")
sweep(body)
for s in doc.sections:
    for part in (s.header, s.footer, s.first_page_header, s.first_page_footer, s.even_page_header, s.even_page_footer):
        try: sweep(part._element)
        except Exception: pass

# ------------------------------------------------------------------ ĐÁNH SỐ ĐỀ MỤC BẰNG CHỮ TĨNH + MỤC LỤC
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII"]
def _set_text(p, full):
    ts = list(p.iter(qn("w:t")))
    if not ts:
        p.append(mk_run(full, True)); return
    ts[0].text = full; ts[0].set(qn("xml:space"), "preserve")
    for t in ts[1:]: t.text = ""
def _kill_auto_number(p):
    ppr = p.find(qn("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr"); p.insert(0, ppr)
    for old in ppr.findall(qn("w:numPr")): ppr.remove(old)
    npr = OxmlElement("w:numPr")
    il = OxmlElement("w:ilvl"); il.set(qn("w:val"), "0"); ni = OxmlElement("w:numId"); ni.set(qn("w:val"), "0")
    npr.append(il); npr.append(ni)
    # numPr phải đứng đúng thứ tự trong pPr: sau pStyle/keepNext/keepLines/pageBreakBefore...
    anchor = None
    for tag in ("w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr", "w:widowControl"):
        e = ppr.find(qn(tag))
        if e is not None: anchor = e
    if anchor is not None: anchor.addnext(npr)
    else: ppr.insert(0, npr)
    ind = ppr.find(qn("w:ind"))
    if ind is not None:
        for a in ("w:left", "w:hanging", "w:firstLine", "w:start"):
            if ind.get(qn(a)) is not None: del ind.attrib[qn(a)]
        ind.set(qn("w:left"), "0"); ind.set(qn("w:firstLine"), "0")

def number_headings(root):
    """Đánh số tĩnh mọi đề mục và trả về [(mức, chuỗi đầy đủ)] đúng như hiển thị trong thân văn bản."""
    ents = []; h1 = 0; c2 = 0; c3 = 0; proc = 0; started = False
    for el in root:
        if el.tag != qn("w:p"): continue
        ppr = el.find(qn("w:pPr")); st = ppr.find(qn("w:pStyle")) if ppr is not None else None
        sv = st.get(qn("w:val")) if st is not None else ""
        txt = "".join(t.text or "" for t in el.iter(qn("w:t"))).strip()
        numid = None
        if ppr is not None and ppr.find(qn("w:numPr")) is not None:
            ni = ppr.find(qn("w:numPr")).find(qn("w:numId")); numid = ni.get(qn("w:val")) if ni is not None else None
        if sv in ("Style1", "Style2", "Style3", "ListParagraph", "Heading3") and ppr is not None and sv != "ListParagraph" or (sv == "ListParagraph" and ppr is not None and ppr.find(qn("w:outlineLvl")) is not None):
            pass
        if sv == "Style1" and numid != "0":
            if not txt:
                _kill_auto_number(el); continue
            if txt == "MỤC LỤC": continue
            full = "%s. %s" % (ROMAN[h1], txt); h1 += 1; c2 = c3 = proc = 0; started = True
            _kill_auto_number(el); _set_text(el, full); ents.append((1, full))
        elif sv == "Style1" and numid == "0" and txt and started:
            _kill_auto_number(el); ents.append((2, txt))
        elif sv == "Style2" and started and txt:
            c2 += 1; c3 = 0; full = "%d. %s" % (c2, txt)
            _kill_auto_number(el); _set_text(el, full); ents.append((2, full))
        elif sv == "Style3" and started and txt:
            c3 += 1; full = "%d.%d. %s" % (c2, c3, txt)
            _kill_auto_number(el); _set_text(el, full); ents.append((3, full))
        elif sv == "ListParagraph" and numid == "23" and ppr.find(qn("w:outlineLvl")) is not None and txt:
            proc += 1; full = "%d. %s" % (proc, txt)
            _kill_auto_number(el); _set_text(el, full); ents.append((2, full))
        elif sv == "Heading3" and started and txt:
            ents.append((3, txt))
    return ents

def build_toc(sdt, ents, pages=None):
    sc = sdt.find(qn("w:sdtContent"))
    for ch in list(sc): sc.remove(ch)
    def para(lvl, text, pg, first=False, last=False):
        p = OxmlElement("w:p"); ppr = OxmlElement("w:pPr")
        ps = OxmlElement("w:pStyle"); ps.set(qn("w:val"), "TOC%d" % lvl); ppr.append(ps)
        tabs = OxmlElement("w:tabs")
        tb = OxmlElement("w:tab"); tb.set(qn("w:val"), "right"); tb.set(qn("w:leader"), "dot"); tb.set(qn("w:pos"), "9071")
        tabs.append(tb); ppr.append(tabs)
        ind = OxmlElement("w:ind"); ind.set(qn("w:left"), str({1: 0, 2: 340, 3: 794}[lvl])); ind.set(qn("w:firstLine"), "0"); ppr.append(ind)
        p.append(ppr)
        def fld(kind):
            r = OxmlElement("w:r"); f = OxmlElement("w:fldChar"); f.set(qn("w:fldCharType"), kind); r.append(f); return r
        if first:
            p.append(fld("begin"))
            r = OxmlElement("w:r"); it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve"); it.text = ' TOC \\o "1-4" \\h \\z \\u '; r.append(it); p.append(r)
            p.append(fld("separate"))
        p.append(mk_run(text, False, False, False, False))
        r = OxmlElement("w:r"); r.append(OxmlElement("w:tab")); p.append(r)
        p.append(mk_run(str(pg) if pg else "", False, False, False, False))
        if last: p.append(fld("end"))
        sc.append(p)
    for i, (lvl, text) in enumerate(ents):
        para(lvl, text, pages[i] if pages else "", first=(i == 0), last=(i == len(ents) - 1))

def pdf_pages(pdf, ents):
    """số trang in ở chân trang của từng đề mục, đọc từ PDF do LibreOffice dựng."""
    n = int(re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout).group(1))
    texts = [subprocess.run(["pdftotext", "-f", str(pg), "-l", str(pg), "-layout", pdf, "-"], capture_output=True, text=True).stdout for pg in range(1, n + 1)]
    norm = lambda x: re.sub(r"\s+", "", x).lower()
    labels = []
    for t in texts:
        lines = [l.strip() for l in t.splitlines() if l.strip()]
        labels.append(lines[-1] if lines and lines[-1].isdigit() else "")
    first = norm(ents[0][1])[:24]
    hits = [i for i, t in enumerate(texts) if first in norm(t)]
    pos = hits[1] if len(hits) > 1 else hits[0]
    out = []
    for lvl, text in ents:
        key = norm(text)[:26]
        j = pos
        while j < n and key not in norm(texts[j]): j += 1
        if j >= n: j = pos; print("CẢNH BÁO không thấy đề mục trong PDF:", text)
        pos = j; out.append(labels[j] or "")
    return out, n

# ------------------------------------------------------------------ thay đối tượng Visio OLE bằng ảnh PNG (trình xem Drive không hiển thị OLE)
for _p in list(body.iter(qn("w:p"))):
    _objs = _p.findall(".//" + qn("w:object"))
    if not _objs: continue
    for _o in _objs:
        _r = _o.getparent(); _r.getparent().remove(_r)
    _para = Paragraph(_p, doc)
    _para.add_run().add_picture(os.path.join(HERE, "assets", "cps40_model.png"), width=Cm(16.0))
    _ppr = _p.find(qn("w:pPr"))
    if _ppr is not None:
        _ind = _ppr.find(qn("w:ind"))
        if _ind is not None: _ppr.remove(_ind)
    _para.alignment = 1

from lxml import etree
doc_xml = etree.tostring(body).decode()
used = set(re.findall(r'r:(?:embed|id|link|pict)="(rId\d+)"', doc_xml))
for rid, rel in list(doc.part.rels.items()):
    if any(k in rel.reltype for k in ("/image", "/oleObject", "/package", "/embeddedPackage")) and rid not in used:
        del doc.part.rels[rid]

st = doc.settings.element
for uf in st.findall(qn("w:updateFields")): st.remove(uf)   # không bắt Word hỏi cập nhật: mục lục đã có số trang

cp_ = doc.core_properties
cp_.title = "Tài liệu thiết kế chi tiết phần mềm – " + PROJECT
cp_.author = COMPANY; cp_.last_modified_by = COMPANY
cp_.subject = PROJECT; cp_.comments = ""
for _part in doc.part.package.iter_parts():
    if str(_part.partname) == "/docProps/app.xml":
        _b = _part.blob.decode("utf8")
        _b = re.sub(r"<Company>.*?</Company>|<Company\s*/>", "<Company>%s</Company>" % COMPANY, _b)
        if "<Company>" not in _b: _b = _b.replace("</Properties>", "<Company>%s</Company></Properties>" % COMPANY)
        _part._blob = _b.encode("utf8")

ents = number_headings(body)
sdt = body.find(qn("w:sdt"))
build_toc(sdt, ents)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
apply_standard(doc)
doc.save(OUT)

# lượt 2: dựng PDF để biết số trang rồi điền mục lục
pages = None
try:
    tmp = os.path.join(BUILD, "pdf"); shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
    subprocess.run(["soffice", "-env:UserInstallation=file:///tmp/lo_sdd_cam_profile", "--headless", "--convert-to", "pdf", "--outdir", tmp, OUT], check=True, capture_output=True, timeout=600)
    pages, npg = pdf_pages(os.path.join(tmp, os.path.basename(OUT).replace(".docx", ".pdf")), ents)
    build_toc(sdt, ents, pages)
    apply_standard(doc)
    doc.save(OUT)
    print("Đã điền số trang mục lục:", len(pages), "đề mục;", npg, "trang")
except Exception as e:
    print("BỎ QUA số trang mục lục:", e)
print("Hình ảnh chụp màn hình dùng:", USED_SCREENS)
print("saved", OUT)
