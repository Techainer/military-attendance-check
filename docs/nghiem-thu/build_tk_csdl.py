#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build "Tài liệu thiết kế chi tiết cơ sở dữ liệu (TK_CSDL)" - Camera giám sát.

Idempotent: luôn dựng lại từ mẫu reference/docs/3.TaiLieu_TK_CSDL_v0.1*.docx.
Chỉ đọc mã nguồn/dữ liệu của dự án (không đọc giá trị dữ liệu thật), không ghi đâu ngoài docs/nghiem-thu/out.
Usage: python3 build_tk_csdl.py
"""
import copy
import glob
import os
import re
import subprocess
import sys
import shutil
import tempfile
import unicodedata
from collections import OrderedDict, defaultdict
from xml.sax.saxutils import escape

import docx
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Emu

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fmt_std import apply_standard, staticize_heading  # noqa: E402

COMPANY = "Công ty Cổ phần Techainer"
PROJECT = "Hệ thống Camera giám sát – AI giám sát huấn luyện và điểm danh quân số"

ROOT = os.path.dirname(os.path.dirname(HERE))
OUT_DIR = os.path.join(HERE, "out")
OUT = os.path.join(OUT_DIR, "3.TaiLieu_TK_CSDL_CameraGiamSat_v0.1.docx")
IMG_DIR = os.path.join(tempfile.gettempdir(), "tk_csdl_cam_img")
USABLE_TW = 14000  # khổ ngang A4 trừ lề 3,5 / 1,5 cm của chuẩn trình bày


def find_template():
    want = unicodedata.normalize("NFC", "3.TaiLieu_TK_CSDL_v0.1")
    for f in glob.glob(os.path.join(ROOT, "reference", "docs", "*")):
        if unicodedata.normalize("NFC", os.path.basename(f)).startswith(want) and f.endswith(".docx"):
            return f
    raise SystemExit("Không tìm thấy mẫu TK_CSDL trong reference/docs")


TEMPLATE = find_template()

# ------------------------------------------------------------------- XML utils
W = nsdecls("w")


def esc(s):
    return escape(str(s))


def rpr(b=False, i=False, sz=None, color=None):
    s = ""
    if b:
        s += "<w:b/><w:bCs/>"
    if i:
        s += "<w:i/><w:iCs/>"
    if color:
        s += f'<w:color w:val="{color}"/>'
    if sz:
        s += f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>'
    return f"<w:rPr>{s}</w:rPr>" if s else ""


def runs_xml(text, b=False, i=False, sz=None, color=None):
    out = []
    parts = str(text).split("\n")
    for k, part in enumerate(parts):
        br = "<w:br/>" if k else ""
        out.append(f'<w:r>{rpr(b, i, sz, color)}{br}<w:t xml:space="preserve">{esc(part)}</w:t></w:r>')
    return "".join(out)


def P(text="", b=False, i=False, sz=None, jc=None, first=None, left=None, before=60, after=60,
      keep=False, pagebreak=False, runs=None):
    ppr = ""
    if keep:
        ppr += "<w:keepNext/>"
    if pagebreak:
        ppr += "<w:pageBreakBefore/>"
    ppr += f'<w:spacing w:before="{before}" w:after="{after}"/>'
    ind = ""
    if first is not None:
        ind += f' w:firstLine="{first}"'
    if left is not None:
        ind += f' w:left="{left}"'
    if ind:
        ppr += f"<w:ind{ind}/>"
    if jc:
        ppr += f'<w:jc w:val="{jc}"/>'
    body = ""
    if runs:
        for t, fmt in runs:
            body += runs_xml(t, **fmt)
    else:
        body = runs_xml(text, b, i, sz) if text != "" else ""
    return parse_xml(f"<w:p {W}><w:pPr>{ppr}</w:pPr>{body}</w:p>")


def BODY(text):
    return P(text, first=720)


# --------------------------------------------------------------------- tables
def T(headers, rows, widths, sz=20, jc=None, cell_before=40, hdr_fill="D9D9D9", bold_first_col=False):
    tot = sum(widths)
    widths = [int(w * USABLE_TW / tot) for w in widths]
    jc = jc or ["left"] * len(headers)
    brd = "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                  for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
    x = [f'<w:tbl {W}><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/>'
         f'<w:tblBorders>{brd}</w:tblBorders><w:tblLayout w:type="fixed"/>'
         '<w:tblCellMar><w:left w:w="70" w:type="dxa"/><w:right w:w="70" w:type="dxa"/></w:tblCellMar>'
         '<w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" w:firstColumn="1" w:lastColumn="0" w:noHBand="0" w:noVBand="1"/>'
         "</w:tblPr><w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>"]

    def cell(w, text, bold=False, fill=None, j="left"):
        shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill else ""
        return (f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/>{shd}<w:vAlign w:val="{"center" if fill else "top"}"/></w:tcPr>'
                f'<w:p><w:pPr><w:spacing w:before="{cell_before}" w:after="{cell_before}"/><w:jc w:val="{j}"/></w:pPr>'
                f'{runs_xml(text, b=bold, sz=sz)}</w:p></w:tc>')

    x.append('<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>' +
             "".join(cell(w, h, True, hdr_fill, "center") for w, h in zip(widths, headers)) + "</w:tr>")
    for r in rows:
        x.append("<w:tr><w:trPr><w:cantSplit/></w:trPr>" +
                 "".join(cell(w, c, bold_first_col and k == 0, None, j)
                         for k, (w, c, j) in enumerate(zip(widths, r, jc))) + "</w:tr>")
    x.append("</w:tbl>")
    return parse_xml("".join(x))


# ------------------------------------------------------------------- doc build
class Builder:
    def __init__(self, doc):
        self.doc = doc
        self.body = doc.element.body
        self.sect = self.body.find(qn("w:sectPr"))
        self.toc = []            # (level, numtext, title, bookmark)
        self.bm_id = 9000
        self.counters = defaultdict(lambda: [0, 0, 0, 0])
        self.numbering = doc.part.numbering_part.element

    def add(self, el):
        self.sect.addprevious(el)
        return el

    def new_num(self, base_num):
        """Create a numbering instance restarting every level, based on base_num."""
        nums = self.numbering.findall(qn("w:num"))
        base = [n for n in nums if n.get(qn("w:numId")) == str(base_num)][0]
        absid = base.find(qn("w:abstractNumId")).get(qn("w:val"))
        nid = max(int(n.get(qn("w:numId"))) for n in nums) + 1
        ov = "".join(f'<w:lvlOverride w:ilvl="{k}"><w:startOverride w:val="1"/></w:lvlOverride>' for k in range(5))
        el = parse_xml(f'<w:num {W} w:numId="{nid}"><w:abstractNumId w:val="{absid}"/>{ov}</w:num>')
        self.numbering.append(el)
        return nid

    def heading(self, level, text, num_id, pagebreak=False, toc=True, style_dm=False):
        c = self.counters[num_id]
        c[level] += 1
        for k in range(level + 1, 4):
            c[k] = 0
        if num_id == 1:
            numtext = ["I", "II", "III", "IV", "V", "VI", "VII"][c[0] - 1] + "."
        else:
            numtext = ".".join(str(c[k]) for k in range(level + 1)) + ("." if level == 0 else "")
        self.bm_id += 1
        bm = f"_Toc9{self.bm_id:06d}"
        pb = "<w:pageBreakBefore/>" if pagebreak else ""
        if level == 0 and num_id == 1:
            ppr = (f'<w:keepNext/>{pb}<w:widowControl w:val="0"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="{num_id}"/></w:numPr>'
                   '<w:spacing w:before="60" w:after="60"/><w:ind w:left="0" w:firstLine="0"/><w:outlineLvl w:val="0"/>')
            rp = rpr(b=True)
        else:
            lv = level
            ppr = (f'<w:pStyle w:val="ListParagraph"/><w:keepNext/>{pb}<w:numPr><w:ilvl w:val="{lv}"/><w:numId w:val="{num_id}"/></w:numPr>'
                   f'<w:spacing w:before="120" w:after="60"/><w:ind w:left="0" w:firstLine="0"/><w:outlineLvl w:val="{lv + 1}"/>')
            if lv <= 1:
                rp = rpr(b=True, sz=26)
            elif lv == 2:
                rp = rpr(b=True, i=True)
            else:
                rp = rpr(i=True)
            if style_dm:
                rp = rpr(b=True, sz=26)
        lvl_out = {0: 1, 1: 2, 2: 3, 3: 4}[level] if num_id != 1 else 1
        if num_id != 1:
            lvl_out = level + 1 if level >= 0 else 1
            # in template: ilvl0 of numId3 is outline level 2 (TOC 2)
            lvl_out = level + 2
        el = parse_xml(f'<w:p {W}><w:pPr>{ppr}</w:pPr><w:bookmarkStart w:id="{self.bm_id}" w:name="{bm}"/>'
                       f'<w:r>{rp}<w:t xml:space="preserve">{esc(text)}</w:t></w:r><w:bookmarkEnd w:id="{self.bm_id}"/></w:p>')
        self.add(el)
        staticize_heading(el, numtext)
        if toc and lvl_out <= 4:
            self.toc.append((lvl_out, numtext, text, bm))
        return el

    def picture(self, path, max_w_cm=24.8, max_h_cm=14.2):
        from PIL import Image
        im = Image.open(path)
        w, h = im.size
        sc = min(max_w_cm / (w / 96 * 2.54), max_h_cm / (h / 96 * 2.54))
        cw = w / 96 * 2.54 * sc
        p = self.doc.add_paragraph()  # appended before sectPr
        pf = p.paragraph_format
        pf.alignment = 1
        pf.space_before = Emu(0)
        r = p.add_run()
        r.add_picture(path, width=Emu(int(cw * 360000)))
        return p

    def caption(self, text):
        self.add(P(text, i=True, jc="center", sz=22))


def set_text_keep_fmt(p_el, text, bold_label=None):
    """Replace all runs in paragraph with label (bold) + text, formatted like first text run."""
    runs = [r for r in p_el.findall(qn("w:r"))]
    base = None
    for r in runs:
        if r.find(qn("w:t")) is not None:
            base = r.find(qn("w:rPr"))
            break
    for ch in list(p_el):
        if ch.tag in (qn("w:r"), qn("w:proofErr")):
            p_el.remove(ch)

    def mk(t, bold):
        rp = copy.deepcopy(base) if base is not None else None
        if rp is not None:
            for tag in ("w:b", "w:bCs", "w:highlight"):
                for e in rp.findall(qn(tag)):
                    rp.remove(e)
            if bold:
                rp.insert(1 if rp.find(qn("w:rFonts")) is not None else 0, parse_xml(f"<w:b {W}/>"))
        r = parse_xml(f'<w:r {W}><w:t xml:space="preserve">{esc(t)}</w:t></w:r>')
        if rp is not None:
            r.insert(0, rp)
        return r

    if bold_label:
        p_el.append(mk(bold_label, True))
    if text:
        p_el.append(mk(text, False))


def set_cell(tc, text):
    ps = tc.findall(qn("w:p"))
    p = ps[0]
    for extra in ps[1:]:
        tc.remove(extra)
    base = None
    for r in p.findall(qn("w:r")):
        if r.find(qn("w:rPr")) is not None:
            base = copy.deepcopy(r.find(qn("w:rPr")))
            break
    if base is None:
        ppr = p.find(qn("w:pPr"))
        if ppr is not None and ppr.find(qn("w:rPr")) is not None:
            base = copy.deepcopy(ppr.find(qn("w:rPr")))
    for ch in list(p):
        if ch.tag != qn("w:pPr"):
            p.remove(ch)
    for k, part in enumerate(str(text).split("\n")):
        r = parse_xml(f'<w:r {W}>{"<w:br/>" if k else ""}<w:t xml:space="preserve">{esc(part)}</w:t></w:r>')
        if base is not None:
            b2 = copy.deepcopy(base)
            for tag in ("w:b", "w:bCs", "w:highlight"):
                for e in b2.findall(qn(tag)):
                    b2.remove(e)
            r.insert(0, b2)
        p.append(r)


def fill_table_rows(tbl_el, data):
    """Fill template table: row 0 header kept; rows 1.. = data (clone row 1 as needed)."""
    trs = tbl_el.findall(qn("w:tr"))
    proto = trs[1]
    for tr in trs[1:]:
        tbl_el.remove(tr)
    for row in data:
        tr = copy.deepcopy(proto)
        for tc, val in zip(tr.findall(qn("w:tc")), row):
            set_cell(tc, val)
        tbl_el.append(tr)


# ------------------------------------------------------------------- graphviz
def dot_render(src, name, dpi=110):
    os.makedirs(IMG_DIR, exist_ok=True)
    f = os.path.join(IMG_DIR, name + ".dot")
    out = os.path.join(IMG_DIR, name + ".png")
    open(f, "w", encoding="utf-8").write(src)
    subprocess.run(["dot", "-Tpng", f"-Gdpi={dpi}", f, "-o", out], check=True)
    return out


def q(s):
    return '"' + s.replace('"', "'") + '"'


FONT = 'fontname="DejaVu Sans"'


# =============================================================== MÔ HÌNH DỮ LIỆU
def F(name, typ, khuon, desc, opt=False, uniq="Không", key="–"):
    return [name, typ, khuon, "0..1" if opt else "1", uniq, key, desc]


STR = "Chuỗi ký tự"
INT = "Số nguyên"
NUM = "Số thực"
BOOL = "true / false"
ISO = "ISO 8601 (+07:00)"
ENUM = "Liệt kê"
ARR = "Mảng JSON"
OBJ = "Đối tượng JSON"
HHMM = "HH:MM"
YMD = "YYYY-MM-DD"

ENT = OrderedDict()


def E(name, vi, store, desc, fields):
    ENT[name] = dict(vi=vi, store=store, desc=desc, fields=fields)


# ---- 1. Người dùng và tài khoản
E("User", "Tài khoản người dùng", "data/users.json",
  "Tài khoản đăng nhập hệ thống. Tệp là một đối tượng JSON có khóa là tên đăng nhập, giá trị là hồ sơ tài khoản. Hệ thống dựng sẵn hai tài khoản mặc định (vai trò cbqh và qtht) ở lần chạy đầu; mật khẩu chỉ được lưu dưới dạng băm kèm muối, không lưu mật khẩu gốc.",
  [F("username", "string(60)", STR, "Tên đăng nhập, là khóa của đối tượng JSON (1–60 ký tự)", uniq="Có", key="PK"),
   F("role", "string(4)", ENUM, "Vai trò: cbqh (cán bộ quản lý) | qtht (quản trị hệ thống); xem DM_VAI_TRO", key="FK → DM_VAI_TRO"),
   F("display_name", "string(120)", STR, "Họ tên kèm cấp bậc hiển thị trên giao diện (người dùng tự sửa được)"),
   F("role_label", "string(60)", STR, "Nhãn vai trò hiển thị, ví dụ “Cán bộ quản lý”, “Quản trị hệ thống”"),
   F("avatar", "string(1)", STR, "Chữ cái đại diện vẽ trong ảnh đại diện mặc định"),
   F("salt", "string(32)", "Hex", "Muối ngẫu nhiên 16 byte (hex) dùng khi băm mật khẩu"),
   F("password_hash", "string(64)", "Hex", "Giá trị băm PBKDF2-HMAC-SHA256, 120.000 vòng, của mật khẩu (giá trị thật không thể hiện trong tài liệu: ***). Mật khẩu mới tối thiểu 8 ký tự"),
   F("token_version", "integer", INT, "Số phiên bản phiên đăng nhập, mặc định 0; tăng thêm 1 mỗi lần đổi mật khẩu để mọi phiên cũ mất hiệu lực ngay")])
E("SessionToken", "Phiên đăng nhập", "Cookie horus_session (không lưu trên đĩa)",
  "Phiên đăng nhập không có bảng riêng: máy chủ cấp một mã gồm nội dung JSON mã hóa base64 và chữ ký HMAC-SHA256, đặt trong cookie HttpOnly. Máy chủ chỉ kiểm tra chữ ký, thời hạn và số phiên bản của tài khoản, không lưu danh sách phiên.",
  [F("u", "string(60)", STR, "Tên đăng nhập của chủ phiên", key="FK → User.username"),
   F("r", "string(4)", ENUM, "Vai trò tại thời điểm cấp phiên"),
   F("v", "integer", INT, "Số phiên bản; phải bằng User.token_version hiện tại thì phiên còn hiệu lực"),
   F("exp", "integer", "Unix time (giây)", "Thời điểm hết hạn; mặc định cấp 12 giờ (biến AUTH_SESSION_HOURS)")])

# ---- 2. Camera
E("Camera", "Camera", "data/cameras.json",
  "Danh sách camera. Mỗi bản ghi mô tả nguồn hình (RTSP, tệp video hoặc webcam), luồng phụ cho lưới camera và tốc độ lấy mẫu của lõi AI. Chưa có camera nào thì hệ thống tự tạo camera mặc định cam_01. Bản ghi cho phép thêm trường mở rộng; trạng thái trực tuyến được tính khi truy vấn, không lưu.",
  [F("id", "string(24)", STR, "Mã camera: cam_01 (mặc định) hoặc cam_<mili-giây> sinh khi thêm mới", uniq="Có", key="PK"),
   F("code", "string(60)", STR, "Mã hiệu hiển thị, ví dụ CAM-01", opt=True),
   F("name", "string(120)", STR, "Tên camera (1–120 ký tự)"),
   F("source_type", "string(6)", ENUM, "Loại nguồn: rtsp | file | webcam; xem DM_LOAI_NGUON", key="FK → DM_LOAI_NGUON"),
   F("source_uri", "string(2000)", "URL / đường dẫn", "Địa chỉ nguồn hình; với rtsp phải là URL đầy đủ, ví dụ rtsp://10.0.0.21:554/stream1. URL có thể chứa tài khoản camera nên được xem là dữ liệu nhạy cảm, không hiển thị đầy đủ trong tài liệu và nhật ký"),
   F("substream_uri", "string(2000)", "URL / đường dẫn", "Luồng phụ độ phân giải thấp cho ô lưới camera; rỗng thì dùng lại source_uri", opt=True),
   F("area_name", "string(120)", STR, "Tên khu vực/thao trường mà camera quan sát, ví dụ “Thao trường số 1”", opt=True),
   F("enabled", "boolean", BOOL, "Bật/tắt xử lý camera; mặc định true"),
   F("target_fps", "integer", INT, "Số khung hình/giây lấy cho lõi AI, từ 1 đến 25; mặc định 5")])

# ---- 3. Vùng giám sát
E("Zone", "Vùng giám sát", "data/zone_rules.json",
  "Vùng và vạch giám sát vẽ trên khung hình của từng camera, gồm vùng điểm danh (đếm quân số), vùng cấm và vạch an toàn. Tệp có dạng {\"zones\": [...]}. Tọa độ chuẩn hóa theo khung hình nên không phụ thuộc độ phân giải camera. Tệp được đọc lại tự động khi thay đổi.",
  [F("id", "string(24)", STR, "Mã vùng, dạng zone_<mili-giây>", uniq="Có", key="PK"),
   F("camera_id", "string(24)", STR, "Camera chứa vùng; thiếu thì coi là cam_01", key="FK → Camera.id"),
   F("name", "string(120)", STR, "Tên vùng (1–120 ký tự)"),
   F("kind", "string(8)", ENUM, "Hình dạng: polygon (vùng kín) | tripwire (vạch)"),
   F("rule", "string(16)", ENUM, "Luật áp dụng: attendance_area | restricted_area | crossing_line; polygon chỉ đi với hai luật đầu, tripwire chỉ đi với crossing_line; xem DM_LUAT_VUNG", key="FK → DM_LUAT_VUNG"),
   F("points", "array<object>", ARR, "Danh sách điểm ZonePoint; polygon cần từ 3 điểm, tripwire đúng 2 điểm, các điểm không trùng nhau"),
   F("detect_human", "boolean", BOOL, "Phát hiện người; mặc định true"),
   F("detect_object", "boolean", BOOL, "Phát hiện vật; mặc định false. Phải bật ít nhất một trong hai cờ"),
   F("enabled", "boolean", BOOL, "Vùng đang hiệu lực; mặc định true"),
   F("direction", "string(6)", ENUM, "Chỉ dùng cho vạch: any | a_to_b | b_to_a (lọc hướng cắt qua); thiếu thì coi là any", opt=True),
   F("legacy_rule_type", "string(60)", STR, "Nhãn kiểu luật của giao diện cũ, giữ để tương thích ngược", opt=True)])
E("ZonePoint", "Điểm tọa độ của vùng", "Nhúng trong data/zone_rules.json (Zone.points)",
  "Điểm tọa độ thuộc một vùng, lưu dưới dạng phần tử của mảng points; thứ tự phần tử là thứ tự nối điểm.",
  [F("x", "number", NUM, "Hoành độ chuẩn hóa, 0 ≤ x ≤ 1"),
   F("y", "number", NUM, "Tung độ chuẩn hóa, 0 ≤ y ≤ 1")])

# ---- 4. Thời khóa biểu
E("Schedule", "Ca huấn luyện (thời khóa biểu)", "data/schedules.json",
  "Mỗi ca huấn luyện là một dòng thời khóa biểu: khung giờ, đơn vị, camera điểm danh, các ngưỡng dung sai và phạm vi ngày áp dụng. Lõi AI chỉ đọc nhóm trường giờ giấc và điểm danh; các trường hiển thị (tên bài, giáo viên, thao trường, lớp) được lưu nguyên vẹn để giao diện dùng. Ca qua đêm được phép (giờ kết thúc nhỏ hơn giờ bắt đầu).",
  [F("id", "string(24)", STR, "Mã ca, dạng sch_<mili-giây>", uniq="Có", key="PK"),
   F("name", "string(200)", STR, "Tên ca (1–200 ký tự)"),
   F("start_time", "string(5)", HHMM, "Giờ bắt đầu, ví dụ 07:00"),
   F("end_time", "string(5)", HHMM, "Giờ kết thúc, ví dụ 11:30; không được trùng giờ bắt đầu"),
   F("unit", "string(120)", STR, "Đơn vị tham gia; dùng để lọc danh sách quân nhân của ca", opt=True),
   F("shift", "string(60)", STR, "Tên buổi (sáng/chiều/tối…)", opt=True),
   F("training_type", "string(8)", ENUM, "Loại huấn luyện: dao_tao | chien_dau; thiếu thì coi là dao_tao; xem DM_LOAI_HUAN_LUYEN", opt=True, key="FK → DM_LOAI_HUAN_LUYEN"),
   F("check_window_mins", "integer", INT, "Độ dài mỗi cửa sổ điểm danh (phút), 1–60; mặc định 5"),
   F("late_tolerance_mins", "integer", INT, "Dung sai đi chậm (phút), 0–240; mặc định 5"),
   F("early_leave_tolerance_mins", "integer", INT, "Dung sai về sớm (phút), 0–240; mặc định 5"),
   F("required_count", "integer", INT, "Quân số chuẩn (0–100000); rỗng thì lấy theo số quân nhân của đơn vị", opt=True),
   F("camera_id", "string(60)", STR, "Camera thực hiện điểm danh; rỗng thì giao cho cam_01", opt=True, key="FK → Camera.id"),
   F("enabled", "boolean", BOOL, "Ca còn hiệu lực; mặc định true"),
   F("date_from", "string(10)", YMD, "Ngày bắt đầu áp dụng; bỏ trống cùng date_to và weekdays thì ca lặp mọi ngày", opt=True),
   F("date_to", "string(10)", YMD, "Ngày kết thúc áp dụng; không được trước date_from", opt=True),
   F("weekdays", "array<integer>", ARR, "Các thứ trong tuần áp dụng, giá trị 0..6 (0 = thứ Hai … 6 = Chủ nhật)", opt=True),
   F("lesson_name", "string", STR, "Tên bài học (trường hiển thị)", opt=True),
   F("instructor", "string", STR, "Giáo viên/người phụ trách (trường hiển thị)", opt=True),
   F("field", "string", STR, "Thao trường/địa điểm (trường hiển thị)", opt=True),
   F("class_name", "string", STR, "Tên lớp/đại đội (trường hiển thị)", opt=True),
   F("status", "string(16)", STR, "Cờ trạng thái do máy chủ gán khi tạo (Active); trạng thái thực tế của ca được tính theo giờ, không đọc từ trường này", opt=True)])

# ---- 5. Quân nhân và mẫu khuôn mặt
E("Person", "Quân nhân đã đăng ký khuôn mặt", "data/registered_faces.json",
  "Hồ sơ quân nhân kèm vector đặc trưng khuôn mặt (embedding) của ảnh đăng ký chính. Tệp là mảng JSON, được tạo khi đăng ký quân nhân đầu tiên; mọi thay đổi đều ghi lại toàn bộ tệp. Khi truy vấn qua API, embedding và mẫu bổ sung bị lược bỏ, chỉ trả về số lượng mẫu. Đây là dữ liệu sinh trắc học và dữ liệu cá nhân nhạy cảm.",
  [F("id", "string(24)", STR, "Mã quân nhân, dạng person_<mili-giây>", uniq="Có", key="PK"),
   F("name", "string(120)", STR, "Họ và tên"),
   F("military_id", "string(30)", STR, "Số hiệu quân nhân; duy nhất không phân biệt hoa/thường, đăng ký trùng thì cập nhật bản ghi cũ", uniq="Có"),
   F("rank", "string(60)", STR, "Cấp bậc"),
   F("unit", "string(120)", STR, "Đơn vị; dùng để lập danh sách điểm danh theo ca"),
   F("status", "string(16)", STR, "Trạng thái hồ sơ, mặc định Active"),
   F("avatar_path", "string(255)", "Đường dẫn", "Ảnh khuôn mặt đại diện, dạng /data/face_avatars/<SỐ HIỆU>_<mã quân nhân>.jpg"),
   F("embedding", "array<number>[512]", ARR, "Vector đặc trưng khuôn mặt 512 chiều đã chuẩn hóa độ dài 1, sinh từ ảnh đăng ký"),
   F("embedding_model", "string(120)", STR, "Tên mô hình trích đặc trưng đã sinh embedding (để biết cần sinh lại khi đổi mô hình)"),
   F("created_at", "string(10)", "DD/MM/YYYY", "Ngày đăng ký lần đầu"),
   F("timestamp", "string(26)", ISO, "Thời điểm đăng ký (giờ máy chủ, không kèm múi giờ)"),
   F("updated_at", "string(26)", ISO, "Thời điểm cập nhật gần nhất", opt=True),
   F("samples", "array<object>", ARR, "Các mẫu khuôn mặt bổ sung FaceSample; tối đa 30 mẫu/người", opt=True)])
E("FaceSample", "Mẫu khuôn mặt bổ sung", "Nhúng trong data/registered_faces.json (Person.samples); ảnh cắt tại data/face_samples/",
  "Mẫu khuôn mặt bổ sung giúp nhận diện tốt hơn ở nhiều góc và ánh sáng. Điểm khớp của một người là giá trị lớn nhất trên ảnh đăng ký và các mẫu của người đó. Mẫu giống mẫu sẵn có từ 0,95 (độ tương đồng cosine) trở lên bị bỏ qua; mẫu tự học (auto) tối đa 10 và bị loại theo thứ tự cũ nhất trước.",
  [F("id", "string(12)", "Hex", "Mã mẫu (12 ký tự hex ngẫu nhiên)", uniq="Có", key="PK"),
   F("embedding", "array<number>[512]", ARR, "Vector đặc trưng đã chuẩn hóa, làm tròn 6 chữ số thập phân"),
   F("source", "string(8)", ENUM, "Nguồn mẫu: camera (gán tay từ mặt chưa xác định) | upload (ảnh tải thêm) | auto (tự học); xem DM_NGUON_MAU", key="FK → DM_NGUON_MAU"),
   F("model", "string(120)", STR, "Mô hình đã sinh embedding"),
   F("created_at", "string(19)", ISO, "Thời điểm tạo mẫu (độ chính xác đến giây)"),
   F("width", "integer", INT, "Bề ngang khuôn mặt gốc (điểm ảnh) khi chụp", opt=True),
   F("crop", "string(255)", "Đường dẫn tương đối", "Ảnh cắt 112×112 đã canh thẳng: face_samples/<mã quân nhân>/<mã mẫu>.jpg; xóa mẫu thì xóa cả ảnh", opt=True)])

# ---- 6. Biên bản điểm danh
E("AttendanceLog", "Biên bản điểm danh", "data/attendance_logs.json",
  "Mỗi biên bản ứng với một ca trong một ngày diễn ra và gom các mốc điểm danh (đầu giờ, cuối giờ, đột xuất) của ca đó. Phần tổng hợp (present, absent, status…) được tính lại từ các mốc sau mỗi lần chốt. Tệp là mảng JSON, biên bản mới nhất ở đầu; không giới hạn số lượng và không bị chính sách lưu giữ tự động xóa.",
  [F("id", "string(24)", STR, "Mã biên bản, dạng log_<mili-giây>", uniq="Có", key="PK"),
   F("schedule_id", "string(24)", STR, "Ca huấn luyện; điểm danh đột xuất ghi manual", key="FK → Schedule.id"),
   F("date", "string(10)", "DD/MM/YYYY", "Ngày diễn ra ca để hiển thị"),
   F("date_iso", "string(10)", YMD, "Ngày diễn ra ca (ngày bắt đầu ca, kể cả ca qua đêm); cùng schedule_id xác định biên bản", uniq="Có (tổ hợp schedule_id + date_iso)"),
   F("date_basis", "string(16)", STR, "Dấu cách tính ngày: occurrence. Biên bản cũ không có dấu này được xử lý theo quy tắc ca qua đêm"),
   F("shift", "string(60)", STR, "Tên buổi, mặc định “Điểm danh”"),
   F("schedule_name", "string(200)", STR, "Tên ca tại thời điểm ghi"),
   F("unit", "string(120)", STR, "Đơn vị; mặc định “Tất cả đơn vị”"),
   F("required", "integer", INT, "Quân số chuẩn của ca"),
   F("checks", "object", OBJ, "Các mốc điểm danh theo khóa start | end | manual, mỗi giá trị là một AttendanceCheck"),
   F("time", "string(5)", HHMM, "Giờ chốt của mốc gần nhất", opt=True),
   F("present", "integer", INT, "Số quân nhân có mặt ở mốc gần nhất", opt=True),
   F("absent", "integer", INT, "Số quân nhân vắng (hợp các mốc)", opt=True),
   F("absent_personnel", "array<string>", ARR, "Danh sách nhãn quân nhân vắng (cấp bậc, họ tên, số hiệu)", opt=True),
   F("status", "string(60)", STR, "Kết luận: “Đủ quân số” hoặc “Thiếu N quân nhân”", opt=True),
   F("status_type", "string(8)", ENUM, "Mức hiển thị: success | warning", opt=True),
   F("session_id", "string(40)", STR, "Mã buổi dạng <mã ca>:<ngày diễn ra>; trùng với session_id của sự kiện", opt=True),
   F("attendance", "array<object>", ARR, "Bảng trạng thái từng quân nhân PresenceRecord; chỉ ghi khi có dấu vết hiện diện", opt=True),
   F("attendance_summary", "object", OBJ, "Tổng hợp PresenceSummary", opt=True),
   F("actual_minutes", "integer", INT, "Số phút lớp thực sự diễn ra (từ lần thấy đầu tiên đến lần thấy cuối cùng)", opt=True),
   F("scheduled_minutes", "integer", INT, "Số phút theo kế hoạch của ca", opt=True),
   F("progress_pct", "number", NUM, "Tỉ lệ thời lượng thực tế so với kế hoạch (%), tối đa 100", opt=True)])
E("AttendanceCheck", "Mốc điểm danh", "Nhúng trong data/attendance_logs.json (checks.start | checks.end | checks.manual); ảnh tại data/attendance_evidence/",
  "Kết quả của một cửa sổ điểm danh (N phút đầu hoặc cuối giờ, hoặc đột xuất) kèm ảnh bằng chứng đóng dấu giờ chụp. Một quân nhân được tính là có mặt khi có ít nhất 3 lượt nhận diện trên 3 khung hình khác nhau và trải dài tối thiểu 2 giây.",
  [F("phase", "string(6)", ENUM, "Mốc: start | end | manual; xem DM_MOC_DIEM_DANH", key="FK → DM_MOC_DIEM_DANH"),
   F("phase_label", "string(20)", STR, "Nhãn hiển thị: Đầu giờ | Cuối giờ | Đột xuất"),
   F("time", "string(5)", HHMM, "Giờ chốt mốc"),
   F("present", "integer", INT, "Số quân nhân có mặt"),
   F("absent", "integer", INT, "Số quân nhân vắng"),
   F("present_personnel", "array<string>", ARR, "Nhãn các quân nhân có mặt"),
   F("absent_personnel", "array<string>", ARR, "Nhãn các quân nhân vắng"),
   F("evidence", "string(255)", "Đường dẫn", "Ảnh bằng chứng: /data/attendance_evidence/<mã biên bản>_<mốc>.jpg (JPEG chất lượng 85, đóng dấu giờ chụp); rỗng nếu không có khung hình", opt=True),
   F("evidence_captured_at", "string(32)", ISO, "Thời điểm chụp ảnh bằng chứng", opt=True),
   F("window_mins", "integer", INT, "Độ dài cửa sổ điểm danh (phút)"),
   F("started_at", "string(32)", ISO, "Thời điểm mở cửa sổ"),
   F("scans", "integer", INT, "Số lượt quét khuôn mặt trong cửa sổ")])

# ---- 7. Dấu vết hiện diện và vi phạm giờ giấc
E("PresenceRecord", "Trạng thái hiện diện của quân nhân", "Nhúng trong data/attendance_logs.json (AttendanceLog.attendance)",
  "Kết luận cho từng quân nhân của một buổi, suy ra từ dấu vết hiện diện cả buổi chứ không chỉ từ hai mốc điểm danh, để phân biệt đúng người vừa đi chậm vừa về sớm với người không tham gia. Chỉ ghi khi máy chủ có dấu vết thật của buổi.",
  [F("person", "object", OBJ, "Bản chụp hồ sơ công khai của quân nhân (id, name, military_id, rank, unit, status, avatar_path; không có embedding)", key="Tham chiếu Person.id"),
   F("status", "string(9)", ENUM, "present | violation | absent; xem DM_TRANG_THAI_HIEN_DIEN", key="FK → DM_TRANG_THAI_HIEN_DIEN"),
   F("violations", "array<string>", ARR, "Các vi phạm giờ giấc: late | early_leave | absent; xem DM_VI_PHAM_GIO_GIAC"),
   F("first_seen", "string(32)", ISO, "Lần thấy đầu tiên trong buổi", opt=True),
   F("last_seen", "string(32)", ISO, "Lần thấy cuối cùng trong buổi", opt=True),
   F("total_seconds", "integer", INT, "Số giây từ lần thấy đầu đến lần thấy cuối"),
   F("late_minutes", "integer", INT, "Số phút đi chậm so với giờ bắt đầu; chỉ có khi vượt dung sai", opt=True),
   F("early_leave_minutes", "integer", INT, "Số phút về sớm so với giờ kết thúc; chỉ có khi vượt dung sai", opt=True),
   F("present_at_start", "boolean", BOOL, "Có mặt đúng giờ lúc bắt đầu"),
   F("present_at_end", "boolean", BOOL, "Còn có mặt đến cuối giờ")])
E("PresenceSummary", "Tổng hợp hiện diện của buổi", "Nhúng trong data/attendance_logs.json (AttendanceLog.attendance_summary)",
  "Số liệu tổng hợp của bảng trạng thái hiện diện trong một buổi.",
  [F("required", "integer", INT, "Quân số của danh sách điểm danh"),
   F("present", "integer", INT, "Số người có mặt đầy đủ, không vi phạm"),
   F("absent", "integer", INT, "Số người không tham gia"),
   F("late", "integer", INT, "Số người đi chậm"),
   F("early_leave", "integer", INT, "Số người về sớm")])
E("PresenceTrace", "Dấu vết hiện diện (bộ nhớ)", "Chỉ trong bộ nhớ tiến trình (không ghi đĩa)",
  "Dấu vết thô do vòng xử lý video ghi lại cho mỗi quân nhân trong buổi đang chạy, khóa theo <mã ca>:<ngày>. Dữ liệu mất khi khởi động lại máy chủ; vì vậy bảng trạng thái chỉ được chốt vào biên bản khi có dấu vết thật, tránh kết luận nhầm tất cả là vắng.",
  [F("session_key", "string(40)", STR, "Khóa buổi <mã ca>:<ngày diễn ra>", key="PK (tổ hợp)"),
   F("person_id", "string(24)", STR, "Quân nhân được nhận diện", key="PK (tổ hợp) / FK → Person.id"),
   F("first", "datetime", ISO, "Lần thấy đầu tiên"),
   F("last", "datetime", ISO, "Lần thấy gần nhất"),
   F("sightings", "integer", INT, "Số lượt nhận diện; cần ≥ 3 lượt trải dài ≥ 2 giây mới tính là có mặt thật")])

# ---- 8. Sự kiện / cảnh báo
E("Event", "Sự kiện và cảnh báo", "data/events.json; ảnh/đoạn ghi tại data/events/",
  "Kho sự kiện thống nhất cho mọi loại cảnh báo (thiếu quân số, đi chậm, về sớm, xâm nhập vùng cấm/vượt vạch, sự kiện hệ thống). Tệp là mảng JSON, sự kiện mới nhất ở đầu, chỉ giữ tối đa 500 sự kiện gần nhất. Cấu trúc khớp hợp đồng docs/api/events.schema.json. Việc xác nhận xử lý (acked…) được ghi ngay trên bản ghi sự kiện.",
  [F("id", "string(32)", STR, "Mã sự kiện, dạng evt_<mili-giây>_<số thứ tự>; dùng làm mốc nối lại kênh SSE và làm tên tệp ảnh/clip", uniq="Có", key="PK"),
   F("type", "string(11)", ENUM, "Loại: ABSENT | LATE | EARLY_LEAVE | INTRUSION | SYSTEM; xem DM_LOAI_SU_KIEN", key="FK → DM_LOAI_SU_KIEN"),
   F("severity", "string(8)", ENUM, "Mức độ: info | warning | critical; xem DM_MUC_DO", key="FK → DM_MUC_DO"),
   F("occurred_at", "string(32)", ISO, "Giờ máy chủ khi sự kiện xảy ra"),
   F("camera_id", "string(24)", STR, "Camera phát sinh; mặc định cam_01", opt=True, key="FK → Camera.id"),
   F("camera_name", "string(120)", STR, "Tên camera tại thời điểm xảy ra", opt=True),
   F("area_id", "string(24)", STR, "Mã khu vực (mặc định area_01)", opt=True),
   F("area_name", "string(120)", STR, "Tên khu vực/thao trường", opt=True),
   F("zone_id", "string(24)", STR, "Vùng giám sát liên quan (sự kiện INTRUSION)", opt=True, key="FK → Zone.id"),
   F("session_id", "string(40)", STR, "Buổi liên quan: <mã ca>:<ngày>", opt=True, key="FK → AttendanceLog.session_id"),
   F("schedule_id", "string(24)", STR, "Ca huấn luyện liên quan", opt=True, key="FK → Schedule.id"),
   F("person_id", "string(24)", STR, "Quân nhân liên quan; rỗng với sự kiện mức lớp (ví dụ ABSENT)", opt=True, key="FK → Person.id"),
   F("person_name", "string(120)", STR, "Tên quân nhân tại thời điểm xảy ra", opt=True),
   F("person_military_id", "string(30)", STR, "Số hiệu quân nhân, giúp phân biệt trùng tên", opt=True),
   F("message", "string(500)", STR, "Câu mô tả tiếng Việt do máy chủ dựng sẵn; giao diện hiển thị thẳng"),
   F("snapshot_url", "string(255)", "Đường dẫn", "Ảnh JPEG chất lượng 85 tại thời điểm xảy ra: /data/events/<mã sự kiện>.jpg", opt=True),
   F("clip_id", "string(32)", STR, "Mã đoạn ghi (khi có)", opt=True),
   F("clip_url", "string(255)", "Đường dẫn", "Đoạn MP4 (H.264) quanh mốc sự kiện: /api/v1/events/<mã>/clip, tệp thật tại data/events/<mã>.mp4", opt=True),
   F("boxes", "array<object>", ARR, "Các khung bao chuẩn hóa EventBox của đối tượng liên quan; mặc định mảng rỗng"),
   F("detail", "object", OBJ, "Trường phụ riêng theo loại sự kiện (xem bảng bên dưới); khi cập nhật được gộp với giá trị cũ"),
   F("acked", "boolean", BOOL, "Đã xác nhận xử lý hay chưa; sự kiện mới luôn là false"),
   F("acked_by", "string(120)", STR, "Người xác nhận xử lý", opt=True),
   F("acked_at", "string(32)", ISO, "Thời điểm xác nhận xử lý", opt=True),
   F("ack_note", "string(1000)", STR, "Ghi chú xử lý (tối đa 1000 ký tự)", opt=True)])
E("EventBox", "Khung bao đối tượng", "Nhúng trong data/events.json (Event.boxes)",
  "Khung bao chuẩn hóa theo khung hình, dùng để vẽ lại khi phóng to ảnh bằng chứng.",
  [F("x1", "number", NUM, "Cạnh trái, 0–1"), F("y1", "number", NUM, "Cạnh trên, 0–1"),
   F("x2", "number", NUM, "Cạnh phải, 0–1"), F("y2", "number", NUM, "Cạnh dưới, 0–1"),
   F("confidence", "number", NUM, "Độ tin cậy 0–1", opt=True),
   F("label", "string(120)", STR, "Nhãn hiển thị, ví dụ tên đã nhận diện hoặc “Không xác định”", opt=True)])

# ---- 9. Chính sách lưu giữ
E("RetentionPolicy", "Chính sách lưu giữ", "Biến môi trường của dịch vụ (không có tệp riêng)",
  "Bộ tham số điều khiển tác vụ dọn dẹp chạy nền, xóa clip/ảnh sự kiện quá hạn và tệp mồ côi, đồng thời giữ dung lượng trống của đĩa. Tác vụ chỉ tác động lên thư mục data/events/; ảnh bằng chứng điểm danh, ảnh khuôn mặt và các tệp JSON không bị xóa tự động.",
  [F("RETENTION_ENABLED", "integer", "0 / 1", "Bật tác vụ dọn dẹp; mặc định 1", key="PK (tên tham số)", uniq="Có"),
   F("RETENTION_INTERVAL_MIN", "integer", INT, "Chu kỳ chạy (phút); mặc định 60"),
   F("RETENTION_CLIP_DAYS", "integer", INT, "Số ngày giữ clip .mp4 đã được sự kiện tham chiếu; mặc định 7"),
   F("RETENTION_IMAGE_DAYS", "integer", INT, "Số ngày giữ ảnh .jpg đã được sự kiện tham chiếu; mặc định 30"),
   F("RETENTION_MIN_FREE_PCT", "integer", INT, "Ngưỡng dung lượng trống tối thiểu (%); thấp hơn thì xóa tệp cũ nhất trước, trừ tệp của 2 ngày gần nhất; mặc định 10"),
   F("RETENTION_MAX_DELETE_PER_RUN", "integer", INT, "Trần số tệp xóa trong một lượt khi đĩa đầy; mặc định 2000"),
   F("orphan_grace_hours", "integer", INT, "Tệp không còn được events.json tham chiếu bị xóa sau 1 giờ (tham số của hàm dọn dẹp, giá trị cố định trong mã)"),
   F("MAX_STORED_EVENTS", "integer", INT, "Số sự kiện tối đa giữ trong events.json; cố định 500 trong mã")])

# ---------------------------------------------------------------- QUAN HỆ
# (nguồn, đích, bội số, mô tả quan hệ)
RELS = [
    ("SessionToken", "User", "n–1", "Mỗi phiên đăng nhập thuộc một tài khoản (u)"),
    ("Zone", "Camera", "n–1", "Mỗi vùng/vạch được vẽ trên khung hình của một camera (camera_id)"),
    ("ZonePoint", "Zone", "n–1", "Mỗi vùng gồm 3 điểm trở lên (vùng kín) hoặc đúng 2 điểm (vạch); điểm được nhúng trong mảng points"),
    ("Schedule", "Camera", "n–0..1", "Mỗi ca được giao cho một camera điểm danh (camera_id); để trống thì thuộc camera mặc định"),
    ("FaceSample", "Person", "n–1", "Mỗi quân nhân có thể có nhiều mẫu khuôn mặt bổ sung nhúng trong mảng samples"),
    ("AttendanceLog", "Schedule", "n–1", "Mỗi biên bản thuộc một ca trong một ngày diễn ra (schedule_id)"),
    ("AttendanceCheck", "AttendanceLog", "n–1", "Mỗi biên bản có tối đa ba mốc: đầu giờ, cuối giờ, đột xuất"),
    ("PresenceRecord", "AttendanceLog", "n–1", "Mỗi biên bản có một dòng trạng thái cho mỗi quân nhân của danh sách điểm danh"),
    ("PresenceRecord", "Person", "n–1", "Mỗi dòng trạng thái ứng với một quân nhân (bản chụp hồ sơ)"),
    ("PresenceSummary", "AttendanceLog", "1–1", "Mỗi biên bản có một phần tổng hợp hiện diện"),
    ("PresenceTrace", "Person", "n–1", "Dấu vết thô của mỗi quân nhân trong buổi đang chạy"),
    ("PresenceTrace", "Schedule", "n–1", "Dấu vết thuộc một buổi, khóa theo mã ca và ngày"),
    ("Event", "Camera", "n–0..1", "Sự kiện phát sinh từ một camera (camera_id)"),
    ("Event", "Zone", "n–0..1", "Sự kiện xâm nhập/vượt vạch gắn với vùng đã vi phạm (zone_id)"),
    ("Event", "Schedule", "n–0..1", "Sự kiện điểm danh gắn với ca huấn luyện (schedule_id)"),
    ("Event", "AttendanceLog", "n–0..1", "Sự kiện gắn với buổi của biên bản qua session_id"),
    ("Event", "Person", "n–0..1", "Sự kiện đi chậm/về sớm/xâm nhập gắn với quân nhân đã nhận diện (person_id)"),
    ("EventBox", "Event", "n–1", "Mỗi sự kiện có thể có nhiều khung bao"),
    ("RetentionPolicy", "Event", "1–n", "Chính sách quyết định thời hạn giữ ảnh/clip và số sự kiện tối đa của kho sự kiện"),
]

# ---------------------------------------------------------------- NHÓM DỮ LIỆU
GROUPS = [
    ("Nhóm dữ liệu người dùng, tài khoản và vai trò",
     "Nhóm này quản lý tài khoản đăng nhập và phân quyền theo hai vai trò: cán bộ quản lý (cbqh) xem giám sát, điểm danh, sự kiện; quản trị hệ thống (qtht) có thêm quyền cấu hình camera, vùng, thời khóa biểu, quân nhân và đồng bộ giờ camera. Kho tài khoản là một tệp JSON nhỏ; phiên đăng nhập là mã ký số nằm trong cookie nên không có bảng lưu phiên.",
     ["User", "SessionToken"]),
    ("Nhóm dữ liệu camera và cấu hình luồng hình",
     "Nhóm này lưu danh sách camera mà hệ thống thu hình và xử lý: nguồn RTSP, tệp video hoặc webcam, luồng phụ cho lưới camera và tốc độ lấy mẫu. Đây là một trong hai nhóm đầu vào của lõi AI (cùng thời khóa biểu), có thể được đồng bộ từ hệ thống quản lý bên ngoài bằng cách ghi trực tiếp vào tệp mà không phải sửa lõi AI.",
     ["Camera"]),
    ("Nhóm dữ liệu vùng giám sát (vùng điểm danh, vùng cấm, vạch an toàn)",
     "Nhóm này lưu cấu hình hình học và luật giám sát vẽ trên khung hình từng camera. Vùng điểm danh dùng để đếm quân số, vùng cấm sinh sự kiện xâm nhập khi có người/vật đi vào, vạch an toàn sinh sự kiện khi bị cắt qua (có thể lọc theo hướng). Tọa độ chuẩn hóa trong khoảng 0–1 nên không phụ thuộc độ phân giải.",
     ["Zone", "ZonePoint"]),
    ("Nhóm dữ liệu thời khóa biểu và ca huấn luyện",
     "Nhóm này lưu các ca huấn luyện làm căn cứ để hệ thống tự mở cửa sổ điểm danh đầu giờ và cuối giờ, xác định dung sai đi chậm/về sớm và quân số chuẩn. Phạm vi áp dụng của ca được khai báo bằng date_from, date_to và weekdays; bỏ trống cả ba thì ca lặp lại mọi ngày.",
     ["Schedule"]),
    ("Nhóm dữ liệu quân nhân và mẫu khuôn mặt",
     "Nhóm này lưu hồ sơ quân nhân, vector đặc trưng khuôn mặt (embedding 512 chiều) và các ảnh mẫu dùng để nhận diện. Vector được lưu dạng mảng số trong tệp JSON, khi chạy được nạp vào bộ nhớ thành ma trận để so khớp. Ảnh đại diện và ảnh mẫu cắt được lưu thành tệp JPEG riêng.",
     ["Person", "FaceSample"]),
    ("Nhóm dữ liệu biên bản điểm danh và ảnh bằng chứng",
     "Nhóm này lưu kết quả điểm danh theo từng ca và ngày, gồm số liệu từng mốc và ảnh bằng chứng đóng dấu giờ chụp. Ảnh bằng chứng được lấy từ khung hình tốt nhất ở khoảng cuối của cửa sổ điểm danh; nếu camera mất hình đúng lúc thì dùng khung tốt nhất trong cả cửa sổ.",
     ["AttendanceLog", "AttendanceCheck"]),
    ("Nhóm dữ liệu dấu vết hiện diện và vi phạm giờ giấc",
     "Nhóm này ghi nhận mốc thấy đầu tiên và cuối cùng của từng quân nhân trong cả buổi để kết luận đi chậm, về sớm hay không tham gia. Dấu vết thô chỉ nằm trong bộ nhớ trong lúc buổi diễn ra; kết quả cuối được ghi vào biên bản điểm danh và phát sinh sự kiện LATE, EARLY_LEAVE.",
     ["PresenceTrace", "PresenceRecord", "PresenceSummary"]),
    ("Nhóm dữ liệu sự kiện, cảnh báo và xác nhận xử lý",
     "Nhóm này thống nhất mọi loại cảnh báo về một cấu trúc duy nhất để dòng sự kiện, thư viện ảnh vi phạm và nút xác nhận xử lý cùng đọc một nguồn. Sự kiện được đẩy thời gian thực qua kênh SSE; khi vi phạm vùng cấm đang diễn ra, hệ thống cập nhật thêm thông tin vào sự kiện đang mở thay vì tạo sự kiện mới.",
     ["Event", "EventBox"]),
    ("Nhóm dữ liệu chính sách lưu giữ",
     "Nhóm này mô tả bộ tham số lưu giữ dữ liệu bằng chứng của kho sự kiện, được cấu hình qua biến môi trường của dịch vụ và thực thi bởi tác vụ dọn dẹp chạy nền.",
     ["RetentionPolicy"]),
]


# ====================================================================== ERD (dot)
def conceptual_dot(names):
    ext = OrderedDict()
    edges = []
    for s, d, card, _ in RELS:
        if s in names or d in names:
            for x in (s, d):
                if x not in names:
                    ext[x] = True
            edges.append((s, d, card))
    lines = ["digraph G{", f'graph [rankdir=LR, pad=0.3, nodesep=0.5, ranksep=1.1, {FONT}];',
             f'node [shape=box, style="rounded,filled", fillcolor="#DEEAF6", color="#1F4E79", {FONT}, fontsize=14, margin="0.2,0.1"];',
             f'edge [color="#44546A", {FONT}, fontsize=12, arrowhead=none];']
    for m in names:
        lines.append(f"{q(m)} [label={q(ENT[m]['vi'] + chr(10) + '(' + m + ')')}];")
    for e in ext:
        lines.append(f'{q(e)} [label={q(ENT[e]["vi"] + chr(10) + "(" + e + ")")}, fillcolor="#EDEDED", color="#7F7F7F", style="rounded,filled,dashed"];')
    for s, d, card in edges:
        lines.append(f'{q(s)} -> {q(d)} [label={q(card)}];')
    lines.append("}")
    return "\n".join(lines)


def overview_dot():
    lines = ["digraph G{", f'graph [rankdir=LR, pad=0.3, nodesep=0.3, ranksep=0.9, newrank=true, {FONT}];',
             f'node [shape=box, style="rounded,filled", fillcolor="#FFFFFF", color="#1F4E79", {FONT}, fontsize=12, margin="0.14,0.07"];',
             'edge [color="#44546A", arrowhead=none];']
    cols = ["#DEEAF6", "#E2F0D9", "#FFF2CC", "#FBE5D6", "#E4DFEC", "#DDEBF7", "#FCE4D6", "#EDEDED", "#E2EFDA"]
    for gi, (gname, _, ms) in enumerate(GROUPS):
        short = gname.replace("Nhóm dữ liệu ", "")
        lines.append(f'subgraph cluster_{gi}{{label={q(f"{gi + 1}. {short}")}; style="rounded,filled"; fillcolor="{cols[gi]}"; color="#7F7F7F"; fontsize=12;')
        for m in ms:
            lines.append(f"{q(m)} [label={q(ENT[m]['vi'])}];")
        lines.append("}")
    for s, d, _c, _t in RELS:
        lines.append(f"{q(s)} -> {q(d)};")
    lines.append("}")
    return "\n".join(lines)


def erd_dot(names, mode):
    ext = OrderedDict()
    edges = []
    for s, d, card, _ in RELS:
        if s in names or d in names:
            for x in (s, d):
                if x not in names:
                    ext[x] = True
            edges.append((s, d, card))

    def tbl(m, full):
        cells = []
        for f in ENT[m]["fields"]:
            name, typ, _k, req, _u, key = f[0], f[1], f[2], f[3], f[4], f[5]
            is_pk = key.startswith("PK")
            is_fk = key.startswith("FK") or "FK" in key
            is_uq = f[4].startswith("Có") and not is_pk
            if mode == "physical":
                if not full and not is_pk:
                    continue
                tag = "PK" if is_pk else ("FK" if is_fk else ("UQ" if is_uq else ""))
                pre = f"<B>{tag}</B> " if tag else ""
                cells.append(f'{pre}{name} : {typ.replace("<", "&lt;").replace(">", "&gt;")}')
            else:
                if not full and not is_pk:
                    continue
                cells.append(name + ("" if req == "1" else " ?"))
        if not cells:
            cells = ["(khóa tổ hợp)"]
        n = len(cells)
        k = 1 if n <= 7 else (2 if n <= 16 else 3)
        hdr = "#1F4E79" if full else "#7F7F7F"
        rows = [f'<TR><TD COLSPAN="{k}" BGCOLOR="{hdr}"><FONT COLOR="white"><B>{m}</B></FONT></TD></TR>']
        for i in range(0, n, k):
            chunk = cells[i:i + k]
            tds = "".join(f'<TD ALIGN="LEFT">{c}</TD>' for c in chunk)
            if len(chunk) < k:
                tds += f'<TD COLSPAN="{k - len(chunk)}"></TD>'
            rows.append("<TR>" + tds + "</TR>")
        return '<<TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="3" BGCOLOR="#FFFFFF">' + "".join(rows) + "</TABLE>>"

    lines = ["digraph G{", f'graph [rankdir=LR, pad=0.3, nodesep=0.5, ranksep=1.2, splines=true, {FONT}];',
             f'node [shape=plain, {FONT}, fontsize=11];',
             f'edge [color="#44546A", {FONT}, fontsize=11, arrowtail=crow, arrowhead=tee, dir=both];']
    for m in names:
        lines.append(f"{q(m)} [label={tbl(m, True)}];")
    for e in ext:
        lines.append(f"{q(e)} [label={tbl(e, False)}];")
    for s, d, card in edges:
        lines.append(f'{q(s)} -> {q(d)} [xlabel={q(card)}];')
    lines.append("}")
    return "\n".join(lines)


# ================================================================== DANH MỤC (DM_)
DM = [
    ("DM_VAI_TRO", "Vai trò người dùng (User.role).", [
        ("cbqh", "Cán bộ quản lý", "Xem giám sát trực tiếp, thư viện sự kiện, biên bản điểm danh; xác nhận xử lý sự kiện"),
        ("qtht", "Quản trị hệ thống", "Toàn quyền của cbqh và cấu hình camera, vùng giám sát, thời khóa biểu, quân nhân, đồng bộ giờ camera")]),
    ("DM_LOAI_NGUON", "Loại nguồn hình của camera (Camera.source_type).", [
        ("rtsp", "Luồng RTSP", "Camera IP; source_uri là URL đầy đủ rtsp://…"),
        ("file", "Tệp video", "Phát lại tệp video, dùng khi thử nghiệm/trình diễn"),
        ("webcam", "Webcam", "Thiết bị thu hình gắn trực tiếp vào máy chủ")]),
    ("DM_LUAT_VUNG", "Luật giám sát của vùng (Zone.rule) và hình dạng đi kèm (Zone.kind).", [
        ("attendance_area", "Vùng điểm danh", "Hình polygon; đếm quân số có mặt trong vùng"),
        ("restricted_area", "Vùng cấm", "Hình polygon; sinh sự kiện INTRUSION khi có đối tượng đi vào"),
        ("crossing_line", "Vạch an toàn", "Hình tripwire (2 điểm); sinh sự kiện INTRUSION khi bị cắt qua, lọc theo direction any | a_to_b | b_to_a")]),
    ("DM_LOAI_HUAN_LUYEN", "Loại huấn luyện của ca (Schedule.training_type).", [
        ("dao_tao", "Đào tạo", "Giá trị mặc định khi ca không khai báo"),
        ("chien_dau", "Chiến đấu", "Ca huấn luyện chiến đấu")]),
    ("DM_NGUON_MAU", "Nguồn của mẫu khuôn mặt bổ sung (FaceSample.source).", [
        ("camera", "Gán từ camera", "Cán bộ gán tay khuôn mặt chưa xác định vào đúng quân nhân"),
        ("upload", "Ảnh tải thêm", "Ảnh bổ sung do người dùng tải lên"),
        ("auto", "Tự học", "Mẫu hệ thống tự thêm; giới hạn riêng 10 mẫu, loại theo thứ tự cũ nhất trước")]),
    ("DM_MOC_DIEM_DANH", "Mốc điểm danh (AttendanceCheck.phase).", [
        ("start", "Đầu giờ", "Cửa sổ N phút đầu ca"),
        ("end", "Cuối giờ", "Cửa sổ N phút cuối ca"),
        ("manual", "Đột xuất", "Điểm danh do cán bộ khởi chạy ngoài lịch")]),
    ("DM_TRANG_THAI_HIEN_DIEN", "Trạng thái hiện diện của quân nhân trong buổi (PresenceRecord.status).", [
        ("present", "Có mặt", "Có mặt đủ buổi, không vi phạm giờ giấc"),
        ("violation", "Vi phạm", "Có mặt nhưng đi chậm và/hoặc về sớm"),
        ("absent", "Không tham gia", "Không có dấu vết hiện diện hợp lệ")]),
    ("DM_VI_PHAM_GIO_GIAC", "Vi phạm giờ giấc (PresenceRecord.violations).", [
        ("late", "Đi chậm", "Lần thấy đầu tiên muộn hơn giờ bắt đầu cộng dung sai late_tolerance_mins"),
        ("early_leave", "Về sớm", "Lần thấy cuối cùng sớm hơn giờ kết thúc trừ dung sai early_leave_tolerance_mins"),
        ("absent", "Không tham gia", "Không đủ số lượt nhận diện hợp lệ trong cả buổi")]),
    ("DM_LOAI_SU_KIEN", "Loại sự kiện (Event.type).", [
        ("ABSENT", "Thiếu quân số", "Quân số trong vùng điểm danh thấp hơn quân số chuẩn quá ngưỡng thời gian; sự kiện mức lớp, person_id rỗng"),
        ("LATE", "Đi chậm", "Quân nhân đến muộn hơn dung sai"),
        ("EARLY_LEAVE", "Về sớm", "Quân nhân rời đi trước giờ kết thúc quá dung sai"),
        ("INTRUSION", "Xâm nhập", "Có đối tượng vào vùng cấm hoặc cắt qua vạch an toàn"),
        ("SYSTEM", "Sự kiện hệ thống", "Thông báo vận hành, ví dụ camera trực tuyến/mất kết nối (detail.code)")]),
    ("DM_MUC_DO", "Mức độ sự kiện (Event.severity).", [
        ("info", "Thông tin", "Hiển thị thẻ thường"),
        ("warning", "Cảnh báo", "Hiển thị viền vàng"),
        ("critical", "Nghiêm trọng", "Hiển thị banner đỏ nhấp nháy kèm còi")]),
]

DETAIL_ROWS = [
    ["ABSENT", "current_count, required_count, duration_seconds (bắt buộc); missing_count", "Quân số hiện có, quân số chuẩn, thời gian thiếu liên tục (giây), số người thiếu"],
    ["LATE", "late_minutes, first_seen, planned_start, tolerance_mins", "Số phút đi chậm, lần thấy đầu tiên, giờ bắt đầu theo kế hoạch, dung sai"],
    ["EARLY_LEAVE", "early_leave_minutes, last_seen, planned_end", "Số phút về sớm, lần thấy cuối cùng, giờ kết thúc theo kế hoạch"],
    ["INTRUSION", "zone_name, zone_rule, dwell_seconds, object_class, object_count, identified", "Tên vùng, luật của vùng (restricted_area | crossing_line), thời gian ở trong vùng (giây), loại đối tượng, số đối tượng, danh sách quân nhân đã nhận diện"],
    ["SYSTEM", "code", "Mã sự kiện hệ thống, ví dụ camera_online"],
]


# ===================================================================== helpers
def attr_table(rows, sz=26):
    return T(ATTR_HDR, rows, ATTR_W, sz=sz, jc=ATTR_J)


ATTR_HDR = ["Tên trường", "Kiểu dữ liệu và độ dài (ký tự)", "Khuôn dạng dữ liệu tiêu chuẩn",
            "Số lượng", "Giá trị duy nhất", "PK/ FK", "Mô tả"]
ATTR_W = [2500, 1800, 1700, 900, 1200, 2300, 4600]
ATTR_J = ["left", "left", "left", "center", "center", "left", "left"]


def rel_rows(names):
    rows = []
    for k, m in enumerate(names):
        outs = [f"{t} ({d})" for s, d, c, t in RELS if s == m]
        ins = [f"{s} ({ENT[s]['vi']})" for s, d, c, t in RELS if d == m]
        txt = "; ".join(f"{ENT[m]['vi']} → {ENT[d]['vi']} ({d}), bội số {c}: {t}" for s, d, c, t in RELS if s == m)
        if ins:
            txt += ("; " if txt else "") + "Được tham chiếu bởi: " + ", ".join(dict.fromkeys(ins))
        rows.append([str(k + 1), f"{ENT[m]['vi']} ({m})", (txt or "Không có quan hệ với thực thể khác") + "."])
    return rows


STORAGE_ROWS = [
    ["data/users.json", "JSON, đối tượng", "Tài khoản người dùng", "User", "Ghi khi đổi mật khẩu/hồ sơ; không tự xóa"],
    ["data/.auth_secret", "Văn bản (khóa 32 ký tự, quyền 0600)", "Khóa bí mật ký phiên đăng nhập; giá trị không thể hiện trong tài liệu (***)", "SessionToken", "Tự sinh lần đầu; không tự xóa; đổi khóa thì mọi phiên hết hiệu lực"],
    ["data/cameras.json", "JSON, mảng", "Danh sách camera và cấu hình luồng", "Camera", "Ghi khi thêm/sửa/xóa camera; không tự xóa"],
    ["data/camera_backup/", "XML", "Bản sao cấu hình thiết bị camera trước khi đồng bộ giờ", "Camera", "Tạo khi đồng bộ giờ camera; không tự xóa"],
    ["data/zone_rules.json", "JSON, đối tượng {\"zones\": [...]}", "Vùng giám sát, vạch an toàn", "Zone, ZonePoint", "Ghi khi quản trị chỉnh vùng; không tự xóa"],
    ["data/schedules.json", "JSON, mảng", "Thời khóa biểu/ca huấn luyện", "Schedule", "Ghi khi thêm/sửa/xóa ca; không tự xóa"],
    ["data/registered_faces.json", "JSON, mảng", "Hồ sơ quân nhân và embedding khuôn mặt", "Person, FaceSample", "Tạo khi đăng ký quân nhân đầu tiên; ghi lại toàn bộ khi có thay đổi"],
    ["data/face_avatars/", "JPEG", "Ảnh khuôn mặt đại diện, tên <SỐ HIỆU>_<mã quân nhân>.jpg", "Person.avatar_path", "Giữ cùng hồ sơ; không tự xóa"],
    ["data/face_samples/<mã quân nhân>/", "JPEG 112×112", "Ảnh cắt của các mẫu bổ sung, tên <mã mẫu>.jpg", "FaceSample.crop", "Xóa cùng mẫu/quân nhân; mẫu tự học giữ tối đa 10"],
    ["data/attendance_logs.json", "JSON, mảng", "Biên bản điểm danh, trạng thái hiện diện", "AttendanceLog, AttendanceCheck, PresenceRecord, PresenceSummary", "Ghi sau mỗi mốc điểm danh; không giới hạn, không tự xóa"],
    ["data/attendance_evidence/", "JPEG chất lượng 85", "Ảnh bằng chứng từng mốc, tên <mã biên bản>_<mốc>.jpg", "AttendanceCheck.evidence", "Không thuộc chính sách lưu giữ tự động; sao lưu hằng ngày"],
    ["data/events.json", "JSON, mảng", "Sự kiện và cảnh báo, tối đa 500 bản ghi gần nhất", "Event, EventBox", "Bản ghi cũ hơn mốc 500 bị cắt khi ghi sự kiện mới"],
    ["data/events/", "JPEG chất lượng 85; MP4 H.264", "Ảnh và đoạn ghi bằng chứng, tên <mã sự kiện>.jpg / .mp4", "Event.snapshot_url, Event.clip_url", "Chính sách lưu giữ: clip 7 ngày, ảnh 30 ngày (mặc định), dọn tệp mồ côi, giữ đĩa trống ≥ 10%"],
    ["data/hw_profile.json", "JSON, đối tượng", "Hồ sơ đo phần cứng để chọn thiết bị chạy mô hình AI (do công cụ đo ghi, không phải dữ liệu nghiệp vụ)", "Không", "Ghi khi chạy công cụ đo; có thể tạo lại"],
    ["data/bytetrack_8fps.yaml", "YAML", "Tham số bộ bám vết đối tượng (cấu hình)", "Không", "Cấu hình tĩnh, sửa tay"],
]

MEM_ROWS = [
    ["Dấu vết hiện diện của buổi đang chạy", "PresenceTrace", "Mất khi khởi động lại; kết quả cuối đã được chốt vào biên bản điểm danh"],
    ["Danh sách khuôn mặt chưa xác định gần đây", "Không có thực thể lưu trữ", "Chủ đích chỉ giữ trong bộ nhớ, không lưu ảnh người lạ lâu dài; dùng để cán bộ gán tay thành mẫu bổ sung"],
    ["Ma trận embedding để so khớp khuôn mặt", "Person, FaceSample", "Dựng lại từ registered_faces.json mỗi khi tệp thay đổi"],
    ["Bộ đệm khung hình để dựng clip", "Event.clip_url", "Khung JPEG ở độ phân giải luồng; khi sự kiện xảy ra mới ghép thành MP4 ghi xuống data/events/"],
    ["Hàng đợi sự kiện thời gian thực (SSE)", "Event", "Mỗi client một hàng đợi tối đa 100 bản tin; client chậm thì bị bỏ bản tin; nối lại thì phát bù theo mã sự kiện cuối"],
    ["Bộ đếm đăng nhập sai (giới hạn tần suất)", "User", "Mất khi khởi động lại"],
    ["Độ lệch giờ camera đã đo", "Camera", "Mất khi khởi động lại; đo lại theo chu kỳ nền"],
]


# ===================================================================== BUILD
def para_by_text(kids, idx):
    return kids[idx]


def build(pages=None):
    os.makedirs(OUT_DIR, exist_ok=True)
    doc = docx.Document(TEMPLATE)
    body = doc.element.body
    kids = list(body)
    tables = doc.tables

    def replace_label(i, label, value):
        set_text_keep_fmt(kids[i], value, bold_label=label)

    # -------- bìa và trang phụ bìa
    _drop = [kids[i] for i in (10, 42, 15, 47, 17, 49)]  # Hợp đồng số / Gói thầu / Chủ đầu tư
    for i in (16, 48):
        replace_label(i, "Dự án: ", PROJECT)
    for i in (18, 50):
        replace_label(i, "Nhà thầu triển khai: ", COMPANY)
    set_text_keep_fmt(kids[29], "Hà Nội, tháng 12 năm 2026")
    set_text_keep_fmt(kids[34], "Hà Nội, tháng 12 năm 2026")
    for _el in _drop:
        body.remove(_el)
    sig = tables[0]._tbl
    tcs = sig.findall(".//" + qn("w:tc"))
    set_cell(tcs[0], "ĐẠI DIỆN CHỦ ĐẦU TƯ")
    set_cell(tcs[1], "ĐẠI DIỆN NHÀ THẦU TRIỂN KHAI")
    for tc in tcs:
        for r in tc.iter(qn("w:r")):
            rp = r.find(qn("w:rPr"))
            if rp is None:
                rp = parse_xml(f"<w:rPr {W}/>")
                r.insert(0, rp)
            if rp.find(qn("w:b")) is None:
                rp.insert(0, parse_xml(f"<w:b {W}/>"))
    rev = tables[1]._tbl
    cells = rev.findall(qn("w:tr"))[1].findall(qn("w:tc"))
    for tc, v in zip(cells, ["03/12/2026", "Toàn bộ\ntài liệu", "A", "–", "–", "Khởi tạo tài liệu", "v0.1"]):
        set_cell(tc, v)

    # -------- phần I. GIỚI THIỆU
    p136 = kids[136]
    set_text_keep_fmt(p136, f"- Phạm vi: hệ thống “{PROJECT}” do {COMPANY} thực hiện;")
    anchor = p136
    for t in [
        "- Tài liệu mô tả thiết kế dữ liệu của hệ thống ở ba mức (khái niệm, logic, vật lý) cho 9 nhóm dữ liệu: người dùng và tài khoản; camera và cấu hình luồng; vùng giám sát; thời khóa biểu và ca huấn luyện; quân nhân và mẫu khuôn mặt; biên bản điểm danh và ảnh bằng chứng; dấu vết hiện diện và vi phạm giờ giấc; sự kiện và cảnh báo; chính sách lưu giữ;",
        "- Hệ thống không dùng hệ quản trị cơ sở dữ liệu quan hệ mà lưu dữ liệu trong “kho dữ liệu dạng tệp” (tệp JSON, ảnh JPEG, đoạn ghi MP4) đặt trong thư mục data/ của máy chủ ứng dụng; bố trí tệp, cơ chế ghi, sao lưu và lưu giữ được trình bày tại mục III;",
        "- Khái niệm “bảng” trong tài liệu được hiểu là một nhóm bản ghi có cùng cấu trúc trong một tệp JSON (hoặc một đối tượng nhúng trong bản ghi); “cột” là trường (khóa) của bản ghi; “khóa ngoại” là tham chiếu logic bằng mã định danh, không có ràng buộc do hệ quản trị kiểm tra mà do tầng ứng dụng kiểm tra;",
        "- Các danh mục giá trị (vai trò, loại nguồn, luật vùng, loại sự kiện…) được trình bày riêng tại mục IV. Dữ liệu minh họa trong tài liệu đều là giá trị giả định; tài liệu không chứa mật khẩu, khóa bí mật hay dữ liệu cá nhân thật.",
    ]:
        el = copy.deepcopy(p136)
        set_text_keep_fmt(el, t)
        anchor.addnext(el)
        anchor = el
    p142 = kids[142]
    set_text_keep_fmt(p142, "- Hệ quản trị CSDL: không sử dụng. Dữ liệu lưu trong kho dữ liệu dạng tệp trên hệ thống tệp của máy chủ ứng dụng:")
    anchor = p142
    for t in [
        "+ Dữ liệu có cấu trúc: tệp JSON mã hóa UTF-8, định dạng thụt 2 khoảng trắng, đọc và ghi bởi dịch vụ ứng dụng (Python/FastAPI); mỗi tập dữ liệu một tệp;",
        "+ Dữ liệu bằng chứng: ảnh JPEG và đoạn ghi MP4 (H.264) nằm trong thư mục con của data/, được tham chiếu từ bản ghi JSON bằng đường dẫn;",
        "+ Vector đặc trưng khuôn mặt: lưu dạng mảng số thực trong tệp JSON (không dùng tệp nhị phân riêng), được nạp vào bộ nhớ thành ma trận để so khớp;",
        "+ Lý do lựa chọn: quy mô một máy chủ, vài camera, vài trăm quân nhân; dễ triển khai tại chỗ (on-premise), dễ sao lưu và dễ đồng bộ từ hệ thống bên ngoài bằng cách ghi tệp. Giới hạn: không có giao dịch và truy vấn quan hệ; khi quy mô tăng, dữ liệu có thể chuyển sang cơ sở dữ liệu quan hệ mà không đổi cấu trúc bản ghi mô tả trong tài liệu này.",
    ]:
        el = copy.deepcopy(p142)
        set_text_keep_fmt(el, t)
        anchor.addnext(el)
        anchor = el

    fill_table_rows(tables[2]._tbl, [
        ["CSDL", "Cơ sở dữ liệu", ""],
        ["Kho dữ liệu dạng tệp", "Cách lưu dữ liệu trực tiếp trong các tệp (JSON, JPEG, MP4) trên hệ thống tệp, không qua hệ quản trị CSDL", "Thư mục data/"],
        ["JSON", "JavaScript Object Notation – định dạng văn bản trao đổi dữ liệu có cấu trúc", "Tệp *.json, mã hóa UTF-8"],
        ["ERD", "Entity Relationship Diagram – sơ đồ thực thể – quan hệ", ""],
        ["PK / FK", "Primary Key (khóa chính) / Foreign Key (khóa ngoại – tham chiếu logic)", ""],
        ["NULL", "Không có giá trị (trường vắng mặt hoặc null)", "Trường tùy chọn có số lượng 0..1"],
        ["Embedding", "Vector số thực biểu diễn đặc trưng khuôn mặt (512 chiều, độ dài 1)", "Dữ liệu sinh trắc học"],
        ["RTSP", "Real Time Streaming Protocol – giao thức truyền luồng hình của camera IP", ""],
        ["SSE", "Server-Sent Events – kênh đẩy sự kiện một chiều từ máy chủ đến trình duyệt", "Kênh /api/v1/events/stream"],
        ["Polygon / Tripwire", "Vùng kín nhiều điểm / vạch hai điểm vẽ trên khung hình camera", "Zone.kind"],
        ["Ca", "Một dòng thời khóa biểu huấn luyện có giờ bắt đầu, giờ kết thúc", "Schedule"],
        ["Mốc điểm danh", "Cửa sổ điểm danh N phút đầu giờ, cuối giờ hoặc đột xuất", "AttendanceCheck"],
        ["Dấu vết hiện diện", "Lần thấy đầu tiên và cuối cùng của quân nhân trong cả buổi", "PresenceTrace"],
        ["Retention", "Chính sách lưu giữ/dọn dẹp dữ liệu bằng chứng theo thời hạn và dung lượng", "RetentionPolicy"],
        ["DM_", "Tiền tố danh mục giá trị cố định", "Mục IV"],
    ])
    fill_table_rows(tables[3]._tbl, [
        ["Tài liệu đặc tả yêu cầu phần mềm", "", ""],
        ["Tài liệu thiết kế chi tiết (SDD) của hệ thống", "", ""],
        ["Hợp đồng sự kiện docs/api/events.schema.json và đặc tả API docs/api/openapi.yaml", "", "Cấu trúc sự kiện và API v1 của hệ thống"],
    ])

    # -------- tiêu đề mục I: số mục ghi thẳng vào tiêu đề (tĩnh) + gom TOC mục I
    intro_heads = [(92, "I.", 1), (93, "1.", 2), (101, "2.", 2), (135, "3.", 2),
                   (137, "4.", 2), (139, "5.", 2), (141, "6.", 2)]
    toc_intro = []
    for idx, label, lvl in intro_heads:
        p = kids[idx]
        txt = "".join(t.text or "" for t in p.iter(qn("w:t"))).strip()
        for t in p.iter(qn("w:t")):
            t.text = (t.text or "").lstrip()
            break
        staticize_heading(p, label)
        bm = f"_TocI{idx}"
        p.insert(1 if p.find(qn("w:pPr")) is not None else 0,
                 parse_xml(f'<w:bookmarkStart {W} w:id="{8000 + idx}" w:name="{bm}"/>'))
        p.append(parse_xml(f'<w:bookmarkEnd {W} w:id="{8000 + idx}"/>'))
        toc_intro.append((lvl, label, txt, bm))

    # -------- bỏ mẫu II..IV (kids[143:182]) và MỤC LỤC mẫu (68-88)
    for el in kids[143:182]:
        body.remove(el)
    for el in kids[68:89]:
        body.remove(el)
    toc_anchor = kids[67]

    bld = Builder(doc)
    bld.toc = list(toc_intro)
    bld.counters[1][0] = 1  # mục I là phần giới thiệu

    # ================= II. Phân hệ dữ liệu giám sát
    bld.heading(0, "THIẾT KẾ CƠ SỞ DỮ LIỆU CHO PHÂN HỆ “GIÁM SÁT HUẤN LUYỆN VÀ ĐIỂM DANH”", 1, pagebreak=True)
    bld.add(BODY(f"Dữ liệu nghiệp vụ của hệ thống gồm {len(GROUPS)} nhóm, tổng cộng {len(ENT)} thực thể (một số thực thể là đối tượng nhúng trong bản ghi của thực thể cha, một số chỉ tồn tại trong bộ nhớ và được ghi rõ ở từng thực thể). Mỗi nhóm dưới đây được mô tả theo ba mức: mô hình khái niệm, mô hình logic (sơ đồ ERD và danh sách bảng) và mô hình vật lý (sơ đồ ERD và bảng thuộc tính). Do dữ liệu nằm trong tệp JSON nên “bảng” là tập bản ghi trong một tệp, “khóa chính” là mã định danh duy nhất do ứng dụng sinh (dạng tiền tố và mili-giây), “khóa ngoại” là tham chiếu logic bằng mã."))
    bld.add(P("Tổng quan các nhóm thực thể và quan hệ của hệ thống", i=True, jc="center", keep=True))
    bld.picture(dot_render(overview_dot(), "ov", 100), 23.5, 9.5)
    bld.add(BODY("Quy ước chung cho các bảng thuộc tính: “Số lượng” = 1 với trường bắt buộc, 0..1 với trường tùy chọn (có thể vắng mặt hoặc null); “Giá trị duy nhất” = Có với khóa chính hoặc trường không được trùng (kể cả theo tổ hợp trường); “PK/ FK” cho biết khóa chính, tham chiếu logic tới thực thể khác hoặc tới bảng danh mục DM_ ở mục IV; thời gian ghi theo ISO 8601 theo giờ máy chủ (+07:00). Kiểu “array”, “object” là cấu trúc JSON nhúng trong bản ghi."))
    num_app = 3
    for gi, (gname, gdesc, gm) in enumerate(GROUPS):
        bld.heading(0, gname, num_app)
        bld.add(BODY(gdesc))
        bld.add(P("Nơi lưu trữ vật lý: " + "; ".join(f"{ENT[m]['vi']} – {ENT[m]['store']}" for m in gm) + ".", i=True, first=720))
        bld.heading(1, "Mô hình dữ liệu khái niệm", num_app)
        bld.add(P("Mô hình", i=True, jc="center", keep=True))
        bld.picture(dot_render(conceptual_dot(gm), f"c{gi}", 110), 23.5, 9.5)
        bld.add(P("Mô tả", b=True, keep=True))
        bld.add(T(["STT", "Thực thể", "Mô tả mối quan hệ"], rel_rows(gm), [800, 3300, 9900], sz=26, jc=["center", "left", "left"]))
        bld.heading(1, "Mô hình dữ liệu logic", num_app)
        bld.heading(2, "Sơ đồ ERD", num_app)
        bld.add(P("Sơ đồ", i=True, jc="center", keep=True))
        bld.picture(dot_render(erd_dot(gm, "logical"), f"l{gi}", 130), 23.5, 11.5)
        bld.heading(2, "Danh sách các bảng", num_app)
        rows = []
        for k, m in enumerate(gm):
            rows.append([str(k + 1), m, ", ".join(f[0] for f in ENT[m]["fields"]), ENT[m]["desc"]])
        bld.add(T(["STT", "Tên bảng", "Thuộc tính", "Mô tả"], rows, [800, 2300, 5500, 5400], sz=26, jc=["center", "left", "left", "left"]))
        bld.add(P("(Chi tiết tại Mô hình dữ liệu vật lý)", i=True, jc="center"))
        bld.heading(1, "Mô hình dữ liệu vật lý", num_app)
        bld.heading(2, "Sơ đồ ERD", num_app)
        bld.add(P("Sơ đồ (PK: khóa chính; FK: tham chiếu logic; UQ: duy nhất; đầu chân quạ = phía “nhiều”)", i=True, jc="center", keep=True))
        bld.picture(dot_render(erd_dot(gm, "physical"), f"p{gi}", 130), 23.5, 11.5)
        bld.heading(2, "Danh sách các bảng dữ liệu và thuộc tính dữ liệu", num_app)
        for m in gm:
            e = ENT[m]
            bld.add(P(f"Bảng {m} – {e['vi']}", b=True, keep=True, before=160))
            bld.add(BODY(e["desc"]))
            bld.add(P("Nơi lưu: " + e["store"] + ".", i=True, first=720, keep=True))
            bld.add(attr_table(e["fields"]))
            if m == "Event":
                bld.add(P("Trường detail theo loại sự kiện", b=True, keep=True, before=160))
                bld.add(T(["Loại sự kiện", "Khóa trong detail", "Ý nghĩa"], DETAIL_ROWS, [2200, 5600, 6200], sz=26))
                bld.add(BODY("Kênh thời gian thực SSE đẩy chính bản ghi sự kiện (JSON); khi hệ thống cập nhật sự kiện đang mở, bản tin kèm cờ updated = true (không lưu vào tệp). Truy vấn danh sách hỗ trợ lọc theo loại, trạng thái xác nhận, buổi, camera, khoảng thời gian và luật vùng (detail.zone_rule), phân trang bằng limit/offset."))
            if m == "Zone":
                bld.add(BODY("Ràng buộc kiểm tra khi lưu: hình polygon chỉ dùng luật attendance_area hoặc restricted_area, tripwire chỉ dùng crossing_line; vùng kín cần ít nhất 3 điểm, vạch đúng 2 điểm; các điểm không trùng nhau; phải bật phát hiện người hoặc vật. Cấu hình định dạng cũ (polygon_points, tripwire_points) vẫn đọc được và được quy đổi sang danh sách vùng."))
            if m == "Schedule":
                bld.add(BODY("Ràng buộc kiểm tra khi lưu: giờ bắt đầu khác giờ kết thúc; ca trong ngày phải đủ dài cho hai cửa sổ điểm danh (độ dài ca ≥ 2 × check_window_mins); date_to không trước date_from; weekdays chỉ nhận 0..6. Ca cũ thiếu trường được chuẩn hóa khi đọc (loại huấn luyện, camera, dung sai lấy giá trị mặc định)."))
            if m == "Person":
                bld.add(BODY("Giá trị embedding là dữ liệu sinh trắc học nên chỉ nằm trong tệp registered_faces.json và bộ nhớ của dịch vụ; các API trả danh sách quân nhân luôn lược bỏ embedding và mẫu bổ sung."))
    # ================= III. Kho tệp
    num_kho = bld.new_num(3)
    bld.heading(0, "THIẾT KẾ KHO DỮ LIỆU DẠNG TỆP VÀ BỐ TRÍ LƯU TRỮ VẬT LÝ", 1, pagebreak=True)
    bld.add(BODY("Mục này mô tả cách các thực thể ở mục II được lưu trên đĩa của máy chủ ứng dụng: nguyên tắc tổ chức kho dữ liệu dạng tệp, bố trí thư mục và tệp, dữ liệu chỉ tồn tại trong bộ nhớ, và cơ chế sao lưu, khôi phục."))
    bld.heading(0, "Nguyên tắc tổ chức kho dữ liệu dạng tệp", num_kho)
    bld.heading(1, "Đặc điểm của kho dữ liệu dạng tệp", num_kho)
    for t in [
        "- Toàn bộ dữ liệu nghiệp vụ nằm dưới thư mục data/ của dịch vụ; khi triển khai bằng container, thư mục này được gắn (mount) từ ổ lưu trữ của máy chủ để dữ liệu không mất khi thay container.",
        "- Mỗi tập dữ liệu có cấu trúc là một tệp JSON UTF-8 (tên tệp ở bảng bố trí bên dưới); dữ liệu bằng chứng (ảnh, đoạn ghi) là tệp riêng, bản ghi JSON chỉ giữ đường dẫn tới tệp đó.",
        "- Không có máy chủ cơ sở dữ liệu, không có lược đồ cưỡng chế do hệ quản trị: tính hợp lệ của dữ liệu được tầng ứng dụng kiểm tra bằng các lược đồ khai báo (tên trường, kiểu, giới hạn độ dài và giá trị) trước khi ghi; trường không xác định trong ca và camera được giữ nguyên để giao diện mở rộng mà không phải sửa lõi AI.",
        "- Tính tương thích ngược: bản ghi cũ thiếu trường vẫn đọc được, hệ thống điền giá trị mặc định khi đọc (ví dụ camera mặc định cam_01, loại huấn luyện dao_tao).",
    ]:
        bld.add(P(t, first=720))
    bld.heading(1, "Cơ chế đọc, ghi và nhất quán", num_kho)
    for t in [
        "- Ghi: dịch vụ đọc toàn bộ tệp, sửa trong bộ nhớ rồi ghi lại toàn bộ tệp (đọc – sửa – ghi). Không có giao dịch nhiều tệp và không ghi qua tệp tạm; vì vậy dữ liệu được thiết kế cho một tiến trình dịch vụ duy nhất ghi vào một thư mục data/.",
        "- Đọc: tệp cấu hình đọc nhiều lần mỗi giây (thời khóa biểu, vùng giám sát, hồ sơ quân nhân) chỉ được nạp lại khi thời điểm sửa đổi của tệp thay đổi; hồ sơ quân nhân được bảo vệ bằng khóa luồng khi nạp và ghi.",
        "- Tệp hỏng hoặc thiếu: khi một tệp danh sách không đọc được, dịch vụ xem như danh sách rỗng và ghi lỗi ra nhật ký thay vì dừng; tệp tài khoản bị hỏng thì dựng lại hai tài khoản mặc định. Vì vậy cần sao lưu định kỳ (mục 4).",
        "- Giới hạn tăng trưởng: kho sự kiện chỉ giữ 500 sự kiện gần nhất; ảnh/clip sự kiện bị dọn theo chính sách lưu giữ; các tệp khác tăng theo số ca và số quân nhân (nhỏ) nên không giới hạn.",
        "- Ghi ảnh và clip từ vòng xử lý video được đưa sang luồng nền để không chặn việc xử lý khung hình; đẩy sự kiện thời gian thực chạy trên vòng lặp chính.",
    ]:
        bld.add(P(t, first=720))
    bld.heading(1, "Quy ước định danh, thời gian và mã hóa", num_kho)
    bld.add(T(["Nội dung", "Quy ước"], [
        ["Mã định danh", "Tiền tố + thời gian tính bằng mili-giây: cam_<ms>, zone_<ms>, sch_<ms>, person_<ms>, log_<ms>, evt_<ms>_<số thứ tự>; mã mẫu khuôn mặt là 12 ký tự hex ngẫu nhiên; camera mặc định là cam_01"],
        ["Thời gian sự kiện, mốc điểm danh", "Chuỗi ISO 8601 kèm độ lệch múi giờ (+07:00), giờ máy chủ"],
        ["Thời gian hồ sơ quân nhân", "ISO 8601 theo giờ máy chủ, không kèm múi giờ; ngày đăng ký dạng DD/MM/YYYY"],
        ["Giờ trong ca", "HH:MM (24 giờ); ca qua đêm có giờ kết thúc nhỏ hơn giờ bắt đầu"],
        ["Tọa độ", "Chuẩn hóa 0–1 theo chiều rộng/chiều cao khung hình"],
        ["Mã hóa ký tự", "UTF-8, giữ nguyên dấu tiếng Việt (ensure_ascii = false)"],
        ["Thứ tự bản ghi", "Danh sách sự kiện và biên bản: mới nhất ở đầu tệp"],
    ], [3500, 10500], sz=26))
    bld.heading(0, "Bố trí thư mục và tệp dữ liệu", num_kho)
    bld.heading(1, "Cấu trúc thư mục data/", num_kho)
    bld.add(BODY("Bảng dưới liệt kê từng tệp/thư mục dưới data/, định dạng, nội dung, thực thể tương ứng và cách quản lý vòng đời."))
    rows = [[str(i + 1)] + r for i, r in enumerate(STORAGE_ROWS)]
    bld.add(T(["STT", "Đường dẫn", "Định dạng", "Nội dung", "Thực thể", "Ghi / lưu giữ"], rows,
              [800, 2600, 1800, 3500, 2100, 3200], sz=26, jc=["center", "left", "left", "left", "left", "left"]))
    bld.heading(1, "Chính sách lưu giữ dữ liệu bằng chứng", num_kho)
    for t in [
        "- Tác vụ dọn dẹp chạy nền, chu kỳ mặc định 60 phút (RETENTION_INTERVAL_MIN); tắt được bằng RETENTION_ENABLED = 0.",
        "- Phạm vi: chỉ thư mục data/events/. Clip .mp4 được sự kiện tham chiếu bị xóa sau 7 ngày, ảnh .jpg sau 30 ngày (mặc định, chỉnh bằng RETENTION_CLIP_DAYS, RETENTION_IMAGE_DAYS); tệp không còn được events.json tham chiếu (mồ côi) bị xóa sau 1 giờ.",
        "- Bảo vệ dung lượng: khi dung lượng đĩa trống thấp hơn 10% (RETENTION_MIN_FREE_PCT), xóa tệp cũ nhất trước, bỏ qua tệp của 2 ngày gần nhất và dừng sau tối đa 2000 tệp mỗi lượt để không xóa sạch khi đĩa đầy vì nguyên nhân khác.",
        "- Bản ghi sự kiện trong events.json (500 sự kiện gần nhất) được giữ lâu hơn clip/ảnh; khi tệp ảnh/clip đã bị dọn, bản ghi còn nhưng đường dẫn không còn tệp tương ứng.",
        "- Ảnh bằng chứng điểm danh, ảnh khuôn mặt, ảnh mẫu và các tệp JSON không bị dọn tự động; chỉ bị xóa khi người quản trị xóa quân nhân/mẫu hoặc khi sao lưu định kỳ thay thế.",
    ]:
        bld.add(P(t, first=720))
    bld.heading(0, "Dữ liệu tạm trong bộ nhớ", num_kho)
    bld.add(BODY("Một số dữ liệu chỉ tồn tại trong bộ nhớ của tiến trình dịch vụ và không được ghi xuống đĩa; mất khi khởi động lại. Các dữ liệu này không thuộc phạm vi sao lưu."))
    bld.add(T(["STT", "Dữ liệu", "Thực thể liên quan", "Đặc điểm"],
              [[str(i + 1)] + r for i, r in enumerate(MEM_ROWS)], [800, 4100, 2700, 6400], sz=26,
              jc=["center", "left", "left", "left"]))
    bld.heading(0, "Sao lưu và khôi phục", num_kho)
    for t in [
        "- Sao lưu: tập lệnh scripts/ops/backup_data.sh chạy hằng ngày bằng cron (khuyến nghị 02:15), nén thư mục data/ thành tệp horus-data-<ngày-giờ>.tgz ở thư mục backups cạnh mã nguồn, đặt quyền 0600; giữ 14 ngày gần nhất (KEEP_DAYS), bản cũ hơn bị xóa tự động.",
        "- Nội dung sao lưu: cấu hình, tài khoản, khuôn mặt, biên bản điểm danh và ảnh bằng chứng điểm danh, events.json. Không sao lưu ảnh và clip trong data/events/ vì dung lượng lớn và đã có chính sách lưu giữ.",
        "- Bảo mật bản sao lưu: tệp sao lưu chứa giá trị băm mật khẩu, khóa ký phiên và dữ liệu sinh trắc học, cần lưu ở nơi hạn chế truy cập và không sao chép ra ngoài đơn vị.",
        "- Khôi phục: dừng dịch vụ, giải nén bản sao lưu cần dùng vào thư mục data/, khởi động lại dịch vụ; hồ sơ quân nhân, thời khóa biểu và vùng giám sát được nạp lại tự động khi tệp thay đổi.",
    ]:
        bld.add(P(t, first=720))

    # ================= IV. Danh mục
    bld.heading(0, "THIẾT KẾ CƠ SỞ DỮ LIỆU CHO CÁC BẢNG “DANH MỤC”", 1, pagebreak=True)
    bld.add(BODY(f"Các bảng danh mục (DM_) quy định tập giá trị cho các trường dạng liệt kê. Do hệ thống không có bảng danh mục vật lý, các danh mục dưới đây là tập giá trị cố định được khai báo trong mã nguồn và lược đồ API (docs/api/openapi.yaml, docs/api/events.schema.json); giá trị lưu trong tệp là cột “Giá trị lưu”. Hệ thống có {len(DM)} danh mục."))
    num_dm = 25
    for code, desc, rows in DM:
        bld.heading(0, f"Bảng {code}", num_dm, style_dm=True)
        bld.add(BODY(desc))
        bld.add(T(["STT", "Giá trị lưu", "Tên hiển thị", "Ý nghĩa / cách dùng"],
                  [[str(i + 1), a, b, c] for i, (a, b, c) in enumerate(rows)],
                  [800, 2600, 3000, 7600], sz=26, jc=["center", "left", "left", "left"]))

    # -------- MỤC LỤC
    toc_els = build_toc(bld.toc, pages)
    for el in reversed(toc_els):
        toc_anchor.addnext(el)

    cp = doc.core_properties
    cp.author = COMPANY
    cp.last_modified_by = COMPANY
    cp.title = "Tài liệu thiết kế chi tiết cơ sở dữ liệu – Camera giám sát"
    cp.subject = PROJECT
    cp.comments = ""
    for _part in doc.part.package.iter_parts():
        if str(_part.partname) == "/docProps/app.xml":
            _b = _part.blob.decode("utf8")
            _b = re.sub(r"<Company>.*?</Company>|<Company\s*/>", "<Company>%s</Company>" % COMPANY, _b)
            if "<Company>" not in _b:
                _b = _b.replace("</Properties>", "<Company>%s</Company></Properties>" % COMPANY)
            _part._blob = _b.encode("utf8")
    for r in body.iter(qn("w:tbl")):
        for run in r.iter(qn("w:r")):
            rp = run.find(qn("w:rPr"))
            if rp is None:
                rp = parse_xml(f"<w:rPr {W}/>")
                run.insert(0, rp)
            for tag in ("w:sz", "w:szCs"):
                el = rp.find(qn(tag))
                if el is None:
                    el = parse_xml(f"<{tag} {W} w:val=\"26\"/>")
                    rp.append(el)
                el.set(qn("w:val"), "26")
    apply_standard(doc)
    doc.save(OUT)
    return bld.toc


def main():
    entries = build(None)
    if shutil.which("soffice") and shutil.which("pdftotext"):
        pdf = to_pdf(OUT, "/tmp/cam_csdl")
        pages = compute_pages(entries, pdf)
        print(f"toc pages resolved: {len(pages)}/{len(entries)}")
        build(pages)
        pdf = to_pdf(OUT, "/tmp/cam_csdl")
        pages2 = compute_pages(entries, pdf)
        if pages2 != pages:
            print("page numbers shifted, rebuilding once more")
            build(pages2)
    print("written", OUT)

def etree_str(el):
    from lxml import etree
    return etree.tostring(el, encoding="unicode")


def build_toc(entries, pages):
    out = []
    n = len(entries)
    for idx, (lvl, num, title, bm) in enumerate(entries):
        pg = str((pages or {}).get(idx, 0)) if pages else "0"
        style = f"TOC{min(lvl, 3)}"
        left = {1: 0, 2: 220, 3: 440, 4: 660}[min(lvl, 4)]
        first = ""
        if idx == 0:
            first = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h \\z \\u </w:instrText></w:r>'
                     '<w:r><w:fldChar w:fldCharType="separate"/></w:r>')
        b = lvl == 1
        rp = ('<w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman" w:eastAsia="Times New Roman"/>'
              + ("<w:b/>" if b else '<w:b w:val="0"/><w:bCs w:val="0"/>') + '<w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr>')
        el = parse_xml(
            f'<w:p {W}><w:pPr><w:pStyle w:val="{style}"/><w:tabs><w:tab w:val="left" w:pos="{left + 1000}"/><w:tab w:val="right" w:leader="dot" w:pos="14000"/></w:tabs><w:spacing w:before="20" w:after="20"/><w:ind w:left="{left}"/></w:pPr>'
            f'{first}<w:hyperlink w:anchor="{bm}" w:history="1"><w:r>{rp}<w:t xml:space="preserve">{esc(num)}</w:t></w:r><w:r>{rp}<w:tab/></w:r>'
            f'<w:r>{rp}<w:t xml:space="preserve">{esc(title)}</w:t></w:r><w:r>{rp}<w:tab/></w:r>'
            f'<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> PAGEREF {bm} \\h </w:instrText></w:r>'
            f'<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r>{rp}<w:t>{pg}</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:hyperlink></w:p>')
        out.append(el)
    out.append(parse_xml(f'<w:p {W}><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'))
    return out


def to_pdf(path, outdir):
    os.makedirs(outdir, exist_ok=True)
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", outdir, path],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1500)
    return os.path.join(outdir, os.path.splitext(os.path.basename(path))[0] + ".pdf")


def compute_pages(entries, pdf):
    txt = subprocess.run(["pdftotext", "-layout", pdf, "-"], capture_output=True, text=True).stdout
    pgs = txt.split("\f")
    norm = lambda s: re.sub(r"\s+", " ", s).strip()
    # trang bắt đầu thân bài = trang có dòng "I. GIỚI THIỆU" KHÔNG kèm số trang/dấu chấm dẫn
    start = 0
    for p, pg in enumerate(pgs):
        if re.search(r"^\s*I\.\s+GIỚI THIỆU\s*$", pg, re.M):
            start = p
            break
    shown = {}
    for p, pg in enumerate(pgs):
        nums = [l.strip() for l in pg.splitlines() if l.strip()]
        shown[p] = int(nums[-1]) if nums and nums[-1].isdigit() else p
    res = {}
    cur = start
    for idx, (lvl, num, title, bm) in enumerate(entries):
        key = norm(f"{num} {title}")[:48]
        found = None
        for p in range(cur, len(pgs)):
            lines = [norm(l) for l in pgs[p].splitlines()]
            if any(l.startswith(key) and not re.search(r"\.{4,}", l) for l in lines):
                found = p
                break
        if found is None:
            continue
        res[idx] = shown[found]
        cur = found
    return res


if __name__ == "__main__":
    main()
