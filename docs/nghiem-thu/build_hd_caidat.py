#!/usr/bin/env python3
"""Sinh "Tài liệu hướng dẫn cài đặt và quản trị" - Camera giám sát (HORUS AI).

Điền từ template reference/docs/6. TL_HD_CAIDAT_QUANTRI_v0.2 (1).docx
(python-docx + lxml). Idempotent: luôn dựng lại từ template. Không chứa bí mật
(mọi giá trị bí mật ghi `***`).

  python3 docs/nghiem-thu/build_hd_caidat.py
  -> docs/nghiem-thu/out/6.TL_HD_CAIDAT_QUANTRI_CameraGiamSat_v0.1.docx
"""
import copy
import glob
import os
import re
import subprocess
import sys
import tempfile
import unicodedata

from docx import Document
from docx.oxml.ns import qn
from lxml import etree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fmt_std import apply_standard, staticize_heading  # noqa: E402

COMPANY = "Công ty Cổ phần Techainer"
PROJECT = "Hệ thống Camera giám sát (AI giám sát huấn luyện, điểm danh quân số)"
VERSION_ROW = ["0.1", "03/12/2026", "Khởi tạo tài liệu", "Techainer"]

ROOT = os.path.dirname(os.path.dirname(HERE))


def _find_template():
    for f in glob.glob(os.path.join(ROOT, "reference", "docs", "*")):
        n = unicodedata.normalize("NFC", os.path.basename(f))
        if n.startswith("6.") and "HD_CAIDAT_QUANTRI" in n and n.endswith(".docx"):
            return f
    raise SystemExit("Không tìm thấy template HD_CAIDAT_QUANTRI trong reference/docs")


TEMPLATE = _find_template()
OUT = os.path.join(HERE, "out", "6.TL_HD_CAIDAT_QUANTRI_CameraGiamSat_v0.1.docx")
SCREENS = os.path.join(HERE, "assets", "screens_hd")

WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = "{%s}" % WNS
NSDECL = 'xmlns:w="%s"' % WNS


def X(xml):
    return etree.fromstring(xml)


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# --------------------------------------------------------------------------- #
# Khối dựng nội dung (raw XML, bám định dạng template: Times New Roman 14pt)
# --------------------------------------------------------------------------- #
class Ctx:
    def __init__(self):
        self.bm_id = 1000
        self.headings = []  # (level, text, bookmark)
        self.bullet_num = 90

    def next_bm(self):
        self.bm_id += 1
        return self.bm_id


CTX = Ctx()

INLINE = re.compile(r"(\*\*.+?\*\*|`.+?`|\*[^*\s][^*]*?\*)")


def runs(text, sz=28, italic=False, bold=False, color=None):
    out = []
    for part in INLINE.split(text):
        if not part:
            continue
        b, code, it = bold, False, italic
        if part.startswith("**") and part.endswith("**"):
            part, b = part[2:-2], True
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            part, it = part[1:-1], True
        elif part.startswith("`") and part.endswith("`"):
            part, code = part[1:-1], True
        rpr = ""
        if code:
            rpr += '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>'
        else:
            rpr += '<w:rFonts w:cs="Times New Roman"/>'
        if b:
            rpr += "<w:b/><w:bCs/>"
        if it:
            rpr += "<w:i/><w:iCs/>"
        if color:
            rpr += '<w:color w:val="%s"/>' % color
        s = sz - 2 if code else sz
        rpr += '<w:sz w:val="%d"/><w:szCs w:val="%d"/>' % (s, s)
        out.append('<w:r><w:rPr>%s</w:rPr><w:t xml:space="preserve">%s</w:t></w:r>' % (rpr, esc(part)))
    return "".join(out)


def P(text, first=360, italic=False, keep_next=False, jc="both", before=120, after=120, left=0):
    ppr = ""
    if keep_next:
        ppr += "<w:keepNext/>"
    ppr += '<w:spacing w:before="%d" w:after="%d" w:line="276" w:lineRule="auto"/>' % (before, after)
    if left or first:
        ppr += '<w:ind w:left="%d" w:firstLine="%d"/>' % (left, first)
    ppr += '<w:jc w:val="%s"/>' % jc
    return X('<w:p %s><w:pPr>%s</w:pPr>%s</w:p>' % (NSDECL, ppr, runs(text, italic=italic)))


def B(text, level=0):
    """Gạch đầu dòng."""
    left = 720 + 360 * level
    ppr = (
        '<w:pStyle w:val="ListParagraph"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="%d"/></w:numPr>'
        '<w:spacing w:before="60" w:after="60" w:line="276" w:lineRule="auto"/>'
        '<w:ind w:left="%d" w:hanging="360"/><w:contextualSpacing w:val="0"/><w:jc w:val="both"/>' % (CTX.bullet_num, left)
    )
    return X('<w:p %s><w:pPr>%s</w:pPr>%s</w:p>' % (NSDECL, ppr, runs(text)))


def H(level, text):
    style = {1: "A1", 2: "A2", 3: "A3"}[level]
    bm = "_Toc9%06d" % (len(CTX.headings) + 1)
    bid = CTX.next_bm()
    CTX.headings.append((level, text, bm))
    ppr = '<w:pStyle w:val="%s"/>' % style
    if level == 1:
        ppr += '<w:pageBreakBefore/><w:spacing w:before="120" w:line="276" w:lineRule="auto"/><w:jc w:val="both"/>'
    else:
        ppr += '<w:keepNext/><w:spacing w:line="276" w:lineRule="auto"/><w:jc w:val="both"/>'
    return X(
        '<w:p %s><w:pPr>%s<w:rPr><w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr></w:pPr>'
        '<w:bookmarkStart w:id="%d" w:name="%s"/><w:r><w:rPr><w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr>'
        '<w:t xml:space="preserve">%s</w:t></w:r><w:bookmarkEnd w:id="%d"/></w:p>' % (NSDECL, ppr, bid, bm, esc(text), bid)
    )


MAXC = 64


def wrap_code(text):
    out = []
    for ln in text.strip("\n").split("\n"):
        if len(ln) <= MAXC:
            out.append(ln)
            continue
        st = ln.lstrip()
        ind = ln[: len(ln) - len(st)]
        if st.startswith("#") or st.startswith("--"):
            mark = "# " if st.startswith("#") else "-- "
            words, cur = st.lstrip("#- ").split(" "), ind + mark
            for w in words:
                if len(cur) + len(w) > MAXC:
                    out.append(cur.rstrip())
                    cur = ind + mark
                cur += w + " "
            out.append(cur.rstrip())
            continue
        m = re.search(r"\s{2,}(#|--) ", ln)  # chú thích cuối dòng -> đưa lên dòng trên
        if m and m.start() > 20:
            out.extend(wrap_code(ind + ln[m.start():].strip()))
            ln = ln[: m.start()]
            if len(ln) <= MAXC:
                out.append(ln)
                continue
        sql = st.split(" ")[0] in ("CREATE", "ALTER", "GRANT", "SELECT", "DROP")
        cont = "" if (sql or ln.endswith("\\")) else " \\"
        cur, first = "", True
        for w in ln.split(" "):
            if len(cur) + len(w) + 1 > MAXC - 2 and cur.strip():
                out.append(cur.rstrip() + cont)
                cur = ind + "    "
                first = False
            cur += w + " "
        out.append(cur.rstrip())
    return out


def CODE(text, sz=22):
    lines = wrap_code(text)
    if len(lines) != len(text.strip("\n").split("\n")):
        print("! CODE bị ngắt dòng:", text.strip("\n").split("\n")[0][:60], file=sys.stderr)
    body = ""
    for i, ln in enumerate(lines):
        if i:
            body += "<w:r><w:br/></w:r>"
        body += (
            '<w:r><w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/><w:noProof/>'
            '<w:sz w:val="%d"/><w:szCs w:val="%d"/></w:rPr><w:t xml:space="preserve">%s</w:t></w:r>' % (sz, sz, esc(ln))
        )
    bd = "".join('<w:%s w:val="single" w:sz="4" w:space="4" w:color="BFBFBF"/>' % s for s in ("top", "left", "bottom", "right"))
    return X(
        '<w:p %s><w:pPr><w:pBdr>%s</w:pBdr><w:shd w:val="clear" w:color="auto" w:fill="F2F2F2"/>'
        '<w:spacing w:before="120" w:after="160" w:line="240" w:lineRule="auto"/><w:ind w:left="284" w:right="144"/>'
        '<w:jc w:val="left"/></w:pPr>%s</w:p>' % (NSDECL, bd, body)
    )


def NOTE(text):
    return P("**Lưu ý:** " + text, first=0, italic=False, left=360)


def T(headers, rows, widths, sz=21, center=(), group_rows=()):
    """Bảng giống style template (viền đơn, header xám D9D9D9). widths: dxa, tổng ~9072."""
    tw = sum(widths)
    grid = "".join('<w:gridCol w:w="%d"/>' % w for w in widths)
    bd = "".join('<w:%s w:val="single" w:sz="4" w:space="0" w:color="auto"/>' % s for s in ("top", "left", "bottom", "right", "insideH", "insideV"))

    def cell(txt, w, hdr=False, ctr=False, span=1, fill=None):
        tcpr = '<w:tcW w:w="%d" w:type="dxa"/>' % w
        if span > 1:
            tcpr += '<w:gridSpan w:val="%d"/>' % span
        if hdr:
            tcpr += '<w:shd w:val="clear" w:color="auto" w:fill="D9D9D9"/>'
        elif fill:
            tcpr += '<w:shd w:val="clear" w:color="auto" w:fill="%s"/>' % fill
        tcpr += '<w:vAlign w:val="center"/>' if hdr else ""
        paras = ""
        for line in str(txt).split("\n"):
            jc = "center" if (hdr or ctr) else "left"
            paras += (
                '<w:p><w:pPr><w:spacing w:before="60" w:after="60" w:line="259" w:lineRule="auto"/><w:jc w:val="%s"/></w:pPr>%s</w:p>'
                % (jc, runs(line, sz=sz, bold=hdr))
            )
        return "<w:tc><w:tcPr>%s</w:tcPr>%s</w:tc>" % (tcpr, paras)

    xml = '<w:tbl %s><w:tblPr><w:tblW w:w="%d" w:type="dxa"/><w:tblBorders>%s</w:tblBorders><w:tblLayout w:type="fixed"/>' \
          '<w:tblCellMar><w:left w:w="80" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar>' \
          '<w:tblLook w:val="04A0"/></w:tblPr><w:tblGrid>%s</w:tblGrid>' % (NSDECL, tw, bd, grid)
    xml += '<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>%s</w:tr>' % "".join(cell(h, w, hdr=True) for h, w in zip(headers, widths))
    for ri, r in enumerate(rows):
        if ri in group_rows:
            xml += '<w:tr><w:trPr><w:cantSplit/></w:trPr>%s</w:tr>' % cell(r[0], tw, span=len(widths), fill="F2F2F2")
            continue
        xml += '<w:tr><w:trPr><w:cantSplit/></w:trPr>%s</w:tr>' % "".join(
            cell(c, w, ctr=(ci in center)) for ci, (c, w) in enumerate(zip(r, widths))
        )
    xml += "</w:tbl>"
    return X(xml)


FIGS = []
FIG_NO = [0]


def FIG(fname, caption):
    """Ảnh chụp giao diện (tham chiếu tại chỗ trong assets/screens_sdd) + chú thích."""
    path = os.path.join(HERE, "assets", "screens_sdd", fname)
    if not os.path.exists(path):
        return []
    FIG_NO[0] += 1
    from docx.oxml import parse_xml
    pic = parse_xml('<w:p %s><w:pPr><w:keepNext/><w:spacing w:before="120" w:after="60"/><w:jc w:val="center"/></w:pPr></w:p>' % NSDECL)
    FIGS.append((pic, path))
    cap = P("*Hình %d. %s*" % (FIG_NO[0], caption), first=0, jc="center", before=0, after=160)
    return [pic, cap]


def SP():
    return X('<w:p %s><w:pPr><w:spacing w:before="0" w:after="0"/></w:pPr></w:p>' % NSDECL)




# --------------------------------------------------------------------------- #
# NỘI DUNG
# --------------------------------------------------------------------------- #
def sec1():
    e = []
    e.append(H(1, "GIỚI THIỆU"))
    e.append(H(2, "Mục đích"))
    e.append(P("Tài liệu này hướng dẫn cài đặt, cấu hình, quản trị và vận hành **Hệ thống Camera giám sát** "
               "(tên mã HORUS AI; sau đây gọi là “Hệ thống”) do %s cung cấp cho đơn vị. "
               "Tài liệu là căn cứ để cán bộ kỹ thuật của đơn vị tự triển khai Hệ thống trên máy chủ mới, "
               "đưa camera vào giám sát, khai báo người dùng và dữ liệu nghiệp vụ, đồng thời duy trì Hệ thống hoạt động ổn định lâu dài." % COMPANY))
    e.append(P("Cụ thể, tài liệu giúp người đọc thực hiện được các công việc sau:", keep_next=True))
    e.append(B("Chuẩn bị máy chủ, GPU, camera và mạng đáp ứng yêu cầu của Hệ thống."))
    e.append(B("Cài đặt phần mềm nền (Docker, NVIDIA driver) và khởi chạy Hệ thống bằng Docker Compose."))
    e.append(B("Quản trị Hệ thống qua giao diện web: tài khoản, camera, vùng giám sát, thời khoá biểu, khuôn mặt quân nhân."))
    e.append(B("Vận hành hằng ngày: sao lưu, dọn dữ liệu, theo dõi tài nguyên, cập nhật phiên bản và xử lý sự cố thường gặp."))

    e.append(H(2, "Phạm vi"))
    e.append(P("Tài liệu áp dụng cho **một cụm triển khai** Hệ thống tại đơn vị, gồm máy chủ AI (một máy), các camera IP hỗ trợ giao thức RTSP "
               "và máy trạm của người dùng truy cập bằng trình duyệt. Phạm vi nội dung gồm:", keep_next=True))
    e.append(B("Cài đặt: yêu cầu phần cứng, phần mềm, các bước cài đặt, cấu hình biến môi trường, kiểm tra sau cài đặt."))
    e.append(B("Các dịch vụ đi kèm: go2rtc (xem camera trực tiếp), đồng bộ giờ camera, truy cập từ xa bằng frp (tuỳ chọn)."))
    e.append(B("Quản trị nghiệp vụ trên giao diện: các chức năng của phân hệ Quản trị hệ thống (Phân hệ III)."))
    e.append(B("Vận hành và xử lý sự cố."))
    e.append(P("Tài liệu **không** thay thế Tài liệu thiết kế chi tiết (mô tả kiến trúc, thuật toán) và Tài liệu thiết kế cơ sở dữ liệu "
               "(mô tả cấu trúc tệp dữ liệu). Hướng dẫn sử dụng cho cán bộ quản lý (xem điểm danh, vi phạm) chỉ nêu ở mức cần thiết cho công tác quản trị."))

    e.append(H(2, "Đối tượng sử dụng"))
    e.append(T(
        ["STT", "Đối tượng", "Nội dung cần đọc"],
        [
            ["1", "Cán bộ kỹ thuật, quản trị hạ tầng của đơn vị", "Toàn bộ tài liệu, đặc biệt các mục 2, 3, 4 và 6, 7"],
            ["2", "Người dùng có vai trò Quản trị hệ thống", "Các mục 5 và 6"],
            ["3", "Người dùng có vai trò Cán bộ quản lý", "Mục 5.1, 5.2 và 5.7 (đăng nhập, đổi mật khẩu, xem điểm danh và vi phạm)"],
            ["4", "Cán bộ giám sát, nghiệm thu của đơn vị", "Mục 1 (tổng quan) và mục 4.4 (kiểm tra sau cài đặt)"],
        ],
        [700, 3900, 4472], center=(0,)))
    e.append(P("Người đọc cần có kiến thức cơ bản về quản trị Linux, Docker và mạng máy tính (địa chỉ IP, cổng, tường lửa).", first=0, before=160))

    e.append(H(2, "Tổng quan hệ thống"))
    e.append(P("Hệ thống nhận luồng hình ảnh từ camera giám sát tại thao trường, doanh trại; dùng trí tuệ nhân tạo để đếm người, "
               "nhận diện khuôn mặt quân nhân và phát hiện hành vi vi phạm an toàn. Các chức năng chính:", keep_next=True))
    e.append(B("**Điểm danh theo thời khoá biểu:** tự mở phiên điểm danh trong N phút đầu giờ và cuối giờ của mỗi ca huấn luyện, "
               "đếm quân số trong vùng điểm danh, nhận diện từng quân nhân và lưu ảnh bằng chứng."))
    e.append(B("**Vi phạm giờ giấc:** suy ra các trường hợp đi chậm, về sớm, không tham gia từ dấu vết hiện diện cả buổi."))
    e.append(B("**Giám sát an toàn:** phát hiện người (hoặc vật thể) đi vào vùng cấm, vượt vạch an toàn; cảnh báo trên giao diện, "
               "lưu ảnh và đoạn video 10 giây của sự kiện."))
    e.append(B("**Kho sự kiện thống nhất:** mọi cảnh báo đưa về một cấu trúc, có xác nhận xử lý và đẩy tức thời tới giao diện."))
    e.append(B("**Xem camera trực tiếp** trên trình duyệt, kèm khung nhận diện."))
    e.append(P("Mô hình triển khai:", first=0, keep_next=True))
    e.append(CODE(
        "Camera IP (RTSP)\n"
        "   │\n"
        "   ├──► go2rtc :1984 ──► trình duyệt (WebRTC/MSE)\n"
        "   │                     qua proxy /go2rtc/\n"
        "   │\n"
        "   └──► horus-ai :8199 (FastAPI + giao diện web)\n"
        "          │  mô hình phát hiện người + nhận diện mặt\n"
        "          │  (chạy trên GPU NVIDIA hoặc CPU)\n"
        "          ▼\n"
        "      thư mục data/: cấu hình, khuôn mặt,\n"
        "      biên bản điểm danh, ảnh/clip sự kiện"))
    e.append(P("Hệ thống gồm hai container chạy cùng máy chủ (chế độ mạng host):", first=0, keep_next=True))
    e.append(T(
        ["Thành phần", "Container", "Vai trò"],
        [
            ["Dịch vụ AI và giao diện web", "horus-ai", "Nhận luồng camera, chạy mô hình phát hiện người (đếm quân số) và mô hình nhận diện khuôn mặt, "
                                                        "xử lý logic điểm danh, vùng cấm; phục vụ giao diện web và API trên cổng 8199"],
            ["Relay luồng hình", "go2rtc", "Chuyển tiếp RTSP của camera thành WebRTC/MSE cho trình duyệt, không đi qua Python nên nhẹ và ít trễ"],
            ["Tunnel truy cập từ xa (tuỳ chọn)", "frpc", "Chỉ bật khi cần mở giao diện ra ngoài mạng nội bộ phục vụ trình diễn; không dùng ở bản triển khai chính thức"],
        ],
        [2300, 1500, 5272]))

    e.append(H(2, "Thuật ngữ và viết tắt"))
    e.append(T(
        ["Thuật ngữ", "Giải thích"],
        [
            ["RTSP", "Real Time Streaming Protocol – giao thức truyền luồng video của camera IP"],
            ["go2rtc", "Phần mềm relay luồng camera sang WebRTC/MSE để xem trực tiếp trên trình duyệt"],
            ["Mô hình phát hiện người", "Mô hình AI phát hiện đối tượng dùng để đếm người trong khung hình"],
            ["Mô hình nhận diện khuôn mặt", "Mô hình AI trích đặc trưng khuôn mặt dùng để định danh quân nhân"],
            ["Vùng giám sát", "Vùng đa giác hoặc vạch vẽ trên khung hình camera: vùng điểm danh, vùng cấm, vạch an toàn"],
            ["Ca huấn luyện", "Một dòng trong thời khoá biểu: nội dung, giờ bắt đầu/kết thúc, đơn vị, camera gán kèm"],
            ["NTP", "Network Time Protocol – giao thức đồng bộ giờ qua mạng"],
            ["frp", "Fast Reverse Proxy – công cụ mở cổng dịch vụ nội bộ ra ngoài qua máy chủ trung gian"],
            ["CBQL / QTHT", "Vai trò Cán bộ quản lý / Quản trị hệ thống"],
        ],
        [2300, 6772]))
    return e


def sec2():
    e = []
    e.append(H(1, "YÊU CẦU PHẦN CỨNG VÀ HẠ TẦNG"))
    e.append(H(2, "Máy chủ"))
    e.append(P("Hệ thống chạy trên **một máy chủ** (vật lý hoặc ảo hoá có chuyển GPU). Cấu hình khuyến nghị tuỳ số camera giám sát đồng thời:", keep_next=True))
    e.append(T(
        ["Thành phần", "Tối thiểu (1–2 camera)", "Khuyến nghị (4–8 camera)"],
        [
            ["CPU", "8 nhân vật lý", "12–16 nhân vật lý"],
            ["RAM", "16 GB", "32 GB trở lên"],
            ["GPU", "Không bắt buộc, nhưng chạy CPU chỉ đạt khoảng 4 khung AI/giây", "1 GPU NVIDIA từ 8 GB VRAM trở lên (đã thử nghiệm trên dòng RTX 3090, 24 GB)"],
            ["Ổ đĩa hệ điều hành và Docker", "100 GB SSD", "256 GB SSD NVMe"],
            ["Ổ đĩa dữ liệu (thư mục data/ và ảnh/clip sự kiện)", "500 GB", "1 TB trở lên; dung lượng tăng theo số camera và số ngày lưu clip (mục 6.2)"],
            ["Card mạng", "1 Gbps", "1 Gbps (cùng mạng LAN với camera)"],
        ],
        [2700, 3000, 3372]))
    e.append(NOTE("số liệu trên là khuyến nghị theo kinh nghiệm triển khai. Dung lượng thực tế phụ thuộc số camera, mật độ sự kiện và chính sách lưu trữ; "
                  "chạy công cụ đo `scripts/bench_hw.py` (mục 6.3) trên máy thật để biết tốc độ xử lý trước khi chốt số camera trên mỗi máy."))
    e.append(H(2, "GPU NVIDIA"))
    e.append(B("GPU NVIDIA hỗ trợ CUDA 12.8 trở lên (driver dòng 570 trở lên). Image GPU của Hệ thống được dựng với PyTorch cho CUDA 12.8."))
    e.append(B("Cả hai mô hình (phát hiện người và nhận diện khuôn mặt) cùng chạy trên GPU; khi có GPU Hệ thống tự nâng tốc độ xử lý lên khoảng 10 khung AI/giây."))
    e.append(B("Cần cài NVIDIA driver và NVIDIA Container Toolkit trên máy chủ (mục 3.3). Không cần cài CUDA toolkit riêng."))
    e.append(P("Khi máy không có GPU, Hệ thống tự chạy bằng CPU (build image CPU mặc định); tốc độ thấp hơn nhưng đủ cho một đến hai camera.", first=0))
    e.append(H(2, "Camera IP"))
    e.append(P("Camera giám sát cần đáp ứng:", keep_next=True))
    e.append(B("Hỗ trợ giao thức **RTSP** qua TCP, có địa chỉ IP cố định trong mạng LAN của đơn vị."))
    e.append(B("Độ phân giải khuyến nghị Full HD (1920×1080), mã hoá H.264 hoặc H.265; nên cấu hình thêm luồng phụ (độ phân giải thấp) để xem trực tiếp mượt hơn."))
    e.append(B("Có tài khoản riêng cho Hệ thống (quyền xem luồng). Với camera Hikvision, tài khoản cần thêm quyền đọc/ghi cấu hình thời gian "
               "qua giao diện ISAPI (cổng 80) nếu muốn Hệ thống tự đồng bộ giờ cho camera (mục 4.6)."))
    e.append(B("Đặt góc nhìn sao cho khuôn mặt quân nhân đủ lớn, rõ nét và không bị ngược sáng trong vùng điểm danh."))
    e.append(P("Đường dẫn RTSP có dạng `rtsp://<tài-khoản>:***@<IP-camera>:554/<đường-dẫn-luồng>`; đường dẫn cụ thể do hãng camera quy định.", first=0))
    e.append(H(2, "Mạng"))
    e.append(P("Máy chủ và camera cần nằm trong cùng mạng LAN hoặc có đường định tuyến thông nhau. Các cổng sử dụng:", keep_next=True))
    e.append(T(
        ["Cổng", "Dịch vụ", "Hướng", "Phạm vi mở"],
        [
            ["8199/tcp", "Giao diện web và API của Hệ thống (có thể đổi bằng `HORUS_PORT`)", "Máy trạm → máy chủ", "Mạng nội bộ của đơn vị"],
            ["554/tcp", "RTSP của camera", "Máy chủ → camera", "Mạng camera"],
            ["80/tcp", "ISAPI của camera (đọc/chỉnh giờ), chỉ với camera Hikvision", "Máy chủ → camera", "Mạng camera"],
            ["1984/tcp", "API nội bộ của go2rtc", "Chỉ 127.0.0.1", "Không mở ra ngoài"],
            ["18554/tcp", "RTSP restream của go2rtc", "Chỉ 127.0.0.1", "Không mở ra ngoài"],
            ["8555/tcp, udp", "WebRTC của go2rtc (xem trực tiếp trong mạng LAN)", "Máy trạm → máy chủ", "Mạng nội bộ của đơn vị"],
            ["123/udp", "NTP (đồng bộ giờ máy chủ và camera)", "Máy chủ, camera → máy chủ NTP", "Theo chính sách của đơn vị"],
        ],
        [1500, 4000, 1900, 1672]))
    e.append(NOTE("cổng 1984 và 18554 chứa nguồn RTSP kèm mật khẩu camera nên chỉ nghe trên 127.0.0.1. Trình duyệt luôn truy cập qua đường dẫn `/go2rtc/` của Hệ thống (cổng 8199)."))
    return e


def sec3():
    e = []
    e.append(H(1, "YÊU CẦU PHẦN MỀM"))
    e.append(H(2, "Phần mềm nền"))
    e.append(T(
        ["Phần mềm", "Phiên bản", "Ghi chú"],
        [
            ["Hệ điều hành", "Ubuntu Server 22.04 LTS hoặc 24.04 LTS (64-bit)", "Bật dịch vụ SSH; đặt múi giờ `Asia/Ho_Chi_Minh`"],
            ["Docker Engine", "24.x trở lên", "Cài từ kho chính thức của Docker"],
            ["Docker Compose plugin", "v2 trở lên", "Dùng lệnh `docker compose`"],
            ["NVIDIA driver", "Dòng 570 trở lên (hỗ trợ CUDA 12.8)", "Chỉ khi máy có GPU"],
            ["NVIDIA Container Toolkit", "Bản mới nhất từ kho NVIDIA", "Chỉ khi máy có GPU; để Docker cấp GPU cho container"],
            ["Git, curl, chrony hoặc systemd-timesyncd", "Bản có trong kho Ubuntu", "Lấy bộ cài, kiểm tra dịch vụ, đồng bộ giờ máy chủ"],
            ["Trình duyệt trên máy trạm", "Chrome, Edge hoặc Firefox bản mới", "Để dùng giao diện web và xem camera trực tiếp"],
        ],
        [2500, 3300, 3272]))
    e.append(P("Image Docker của Hệ thống và go2rtc (`alexxit/go2rtc`) được dựng/tải khi chạy `docker compose`. Lần dựng đầu tiên cần kết nối Internet "
               "để tải thư viện và mô hình; nếu máy chủ không có Internet, dựng image ở máy khác rồi chuyển sang bằng `docker save` và `docker load`.", first=0, before=160))

    e.append(H(2, "Cài đặt hệ điều hành và Docker"))
    e.append(P("Cài Ubuntu Server theo hướng dẫn của hãng (bản cài đặt dạng text), chọn cài dịch vụ OpenSSH. Sau khi đăng nhập lần đầu, cập nhật hệ thống và đặt múi giờ:", keep_next=True))
    e.append(CODE(
        "sudo apt update && sudo apt -y upgrade\n"
        "sudo timedatectl set-timezone Asia/Ho_Chi_Minh\n"
        "timedatectl status        # System clock synchronized: yes\n"
        "sudo apt install -y git curl ca-certificates gnupg"))
    e.append(P("Cài Docker Engine và Compose plugin:", first=0, keep_next=True))
    e.append(CODE(
        "sudo install -m 0755 -d /etc/apt/keyrings\n"
        "curl -fsSL https://download.docker.com/linux/ubuntu/gpg \\\n"
        "  | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg\n"
        "echo \"deb [arch=$(dpkg --print-architecture) \\\n"
        "  signed-by=/etc/apt/keyrings/docker.gpg] \\\n"
        "  https://download.docker.com/linux/ubuntu \\\n"
        "  $(. /etc/os-release && echo $VERSION_CODENAME) stable\" \\\n"
        "  | sudo tee /etc/apt/sources.list.d/docker.list\n"
        "sudo apt update\n"
        "sudo apt install -y docker-ce docker-ce-cli containerd.io \\\n"
        "  docker-buildx-plugin docker-compose-plugin\n"
        "sudo systemctl enable --now docker\n"
        "sudo usermod -aG docker $USER     # đăng nhập lại để có hiệu lực\n"
        "docker --version && docker compose version"))
    e.append(P("Giới hạn dung lượng log của Docker để tránh đầy ổ đĩa, tạo tệp `/etc/docker/daemon.json` rồi khởi động lại Docker "
               "(Hệ thống đã tự giới hạn log của từng container trong tệp compose, bước này áp dụng cho các container khác trên cùng máy):", first=0, keep_next=True))
    e.append(CODE(
        "{\n"
        "  \"log-driver\": \"json-file\",\n"
        "  \"log-opts\": { \"max-size\": \"10m\", \"max-file\": \"3\" }\n"
        "}"))
    e.append(CODE("sudo systemctl restart docker"))

    e.append(H(2, "Cài đặt NVIDIA driver và NVIDIA Container Toolkit"))
    e.append(P("Chỉ thực hiện khi máy chủ có GPU NVIDIA. Cài driver bản server và khởi động lại máy:", keep_next=True))
    e.append(CODE(
        "sudo apt install -y ubuntu-drivers-common\n"
        "sudo ubuntu-drivers list --gpgpu        # các bản driver phù hợp\n"
        "sudo ubuntu-drivers install --gpgpu     # cài bản khuyến nghị\n"
        "sudo reboot\n"
        "nvidia-smi                              # phải thấy tên GPU"))
    e.append(P("Cài NVIDIA Container Toolkit để Docker cấp được GPU cho container:", first=0, keep_next=True))
    e.append(CODE(
        "URL=https://nvidia.github.io/libnvidia-container\n"
        "KR=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg\n"
        "curl -fsSL $URL/gpgkey | sudo gpg --dearmor -o $KR\n"
        "curl -s -L $URL/stable/deb/nvidia-container-toolkit.list \\\n"
        "  | sed \"s#deb https://#deb [signed-by=$KR] https://#g\" \\\n"
        "  | sudo tee /etc/apt/sources.list.d/nvidia.list\n"
        "sudo apt update && sudo apt install -y nvidia-container-toolkit\n"
        "sudo nvidia-ctk runtime configure --runtime=docker\n"
        "sudo systemctl restart docker"))
    e.append(P("Kiểm tra Docker nhìn thấy GPU:", first=0, keep_next=True))
    e.append(CODE("docker run --rm --gpus all \\\n  nvidia/cuda:12.8.0-base-ubuntu24.04 nvidia-smi"))
    e.append(NOTE("lệnh trên phải in ra bảng `nvidia-smi` có tên GPU. Nếu báo lỗi, xem mục 7.3 trước khi cài Hệ thống."))
    return e


def sec4():
    e = []
    e.append(H(1, "CÀI ĐẶT HỆ THỐNG"))
    e.append(H(2, "Chuẩn bị bộ cài"))
    e.append(P("Bộ cài là thư mục mã nguồn của Hệ thống (do Techainer bàn giao dưới dạng kho git hoặc tệp nén). Chép lên máy chủ vào một thư mục cố định, "
               "ví dụ `/opt/horus/src`, sau đó kiểm tra các tệp chính:", keep_next=True))
    e.append(CODE(
        "sudo mkdir -p /opt/horus && sudo chown $USER /opt/horus\n"
        "cd /opt/horus\n"
        "git clone <địa-chỉ-kho-mã-nguồn> src    # hoặc giải nén tệp nén\n"
        "cd src && ls\n"
        "# Dockerfile  docker-compose.yml  docker-compose.gpu.yml\n"
        "# .env.example  frpc.ini  app/  static/  scripts/  data/"))
    e.append(T(
        ["Tệp/thư mục", "Ý nghĩa"],
        [
            ["`Dockerfile`", "Dựng image horus-ai; tham số `TORCH_VARIANT` chọn bản CPU hoặc GPU (CUDA 12.8)"],
            ["`docker-compose.yml`", "Khai báo dịch vụ horus-ai, go2rtc và frpc (tuỳ chọn)"],
            ["`docker-compose.gpu.yml`", "Lớp cấu hình bổ sung cho máy có GPU NVIDIA"],
            ["`.env.example`", "Mẫu biến môi trường, chép thành `.env`"],
            ["`data/`", "Dữ liệu chạy: cấu hình camera, thời khoá biểu, vùng giám sát, người dùng, khuôn mặt, biên bản điểm danh, ảnh/clip sự kiện"],
            ["`scripts/`", "Công cụ vận hành: sao lưu, dọn dữ liệu, đo phần cứng, sinh cấu hình TURN cho go2rtc, vá biên bản"],
        ],
        [3000, 6072]))

    e.append(H(2, "Cấu hình biến môi trường"))
    e.append(P("Chép tệp mẫu và chỉnh sửa. Tệp `.env` chứa mật khẩu nên đặt quyền chỉ chủ sở hữu đọc được và không đưa vào kho git:", keep_next=True))
    e.append(CODE("cp .env.example .env\nchmod 600 .env\nnano .env"))
    e.append(P("Các biến quan trọng (mọi biến đều tuỳ chọn; giá trị bí mật được ghi `***` trong tài liệu này):", first=0, keep_next=True))
    e.append(T(
        ["Biến", "Giá trị / ý nghĩa"],
        [
            ["`HORUS_VERSION`", "Nhãn phiên bản của image (mặc định `latest`); nên đặt theo ngày phát hành, ví dụ `2026.12.03`"],
            ["`HORUS_PORT`", "Cổng giao diện web, mặc định `8199`"],
            ["`CBQH_PASSWORD`, `QTHT_PASSWORD`", "***  Mật khẩu ban đầu của tài khoản Cán bộ quản lý và Quản trị hệ thống. Chỉ có hiệu lực ở lần chạy đầu tiên (khi chưa có `data/users.json`); "
                                                   "phải đặt giá trị riêng trước khi cài và đổi lại trên giao diện sau khi đăng nhập"],
            ["`APP_TZ`", "Múi giờ ứng dụng, `Asia/Ho_Chi_Minh`"],
            ["`AI_DEVICE`", "`auto` (tự dò), `cuda` hoặc `cpu`. Máy có GPU nên đặt `cuda` để lỗi driver hiện ngay trong log thay vì âm thầm chạy CPU"],
            ["`YOLO_MODEL`, `FACE_MODEL`", "Tên mô hình phát hiện người và mô hình nhận diện khuôn mặt (giữ mặc định nếu không có hướng dẫn khác). Đổi `FACE_MODEL` thì phải đăng ký lại toàn bộ khuôn mặt"],
            ["`FACE_SIM_THRESHOLD`", "Ngưỡng giống nhau khi so khớp khuôn mặt (mặc định `0.36`)"],
            ["`AI_FPS`, `STREAM_FPS`", "Số khung AI xử lý mỗi giây (để trống: GPU 10, CPU 4) và số khung đẩy ra trình xem (mặc định 12)"],
            ["`STREAM_MAX_WIDTH`, `STREAM_JPEG_QUALITY`", "Thu nhỏ luồng MJPEG dự phòng (mặc định 960 px, chất lượng 65); ảnh bằng chứng vẫn giữ nguyên độ phân giải gốc"],
            ["`GO2RTC_ENABLED`, `GO2RTC_URL`", "Bật/tắt go2rtc (mặc định bật) và địa chỉ API nội bộ (`http://127.0.0.1:1984`)"],
            ["`TURN_URLS`, `TURN_SECRET`", "Máy chủ TURN dùng chung và khoá ký (***); chỉ cần khi người xem ở ngoài mạng LAN và không đi được WebRTC trực tiếp"],
            ["`CAMERA_CLOCK_MODE`", "Cách xử lý giờ camera: `ntp` (mặc định), `manual` hoặc `off` — xem mục 4.6"],
            ["`CAMERA_NTP_SERVER`", "Địa chỉ máy chủ NTP để trỏ camera vào; nên đặt máy chủ NTP của đơn vị"],
            ["`RETENTION_ENABLED`, `RETENTION_*`", "Chính sách dọn dữ liệu tự động — xem mục 6.2"],
        ],
        [3100, 5972], sz=20))
    e.append(NOTE("không ghi mật khẩu thật vào tài liệu, tin nhắn hoặc kho mã nguồn. Mật khẩu ban đầu nên là chuỗi ngẫu nhiên từ 12 ký tự trở lên, bàn giao riêng cho người quản trị."))

    e.append(H(2, "Khởi chạy bằng Docker Compose"))
    e.append(P("**Máy có GPU NVIDIA** — dùng tệp cấu hình gốc kèm lớp GPU (build lần đầu mất 10–30 phút do tải thư viện CUDA):", keep_next=True))
    e.append(CODE(
        "cd /opt/horus/src\n"
        "docker compose -f docker-compose.yml \\\n"
        "  -f docker-compose.gpu.yml up -d --build"))
    e.append(P("**Máy không có GPU** — dùng cấu hình mặc định (CPU):", first=0, keep_next=True))
    e.append(CODE("docker compose up -d --build"))
    e.append(P("Lệnh trên khởi động hai container `horus-ai` và `go2rtc`, cả hai đặt `restart: unless-stopped` nên tự chạy lại sau khi máy khởi động lại. "
               "Container `frpc` thuộc profile `tunnel`, chỉ chạy khi bật riêng (mục 4.7). Các mô hình AI đã được đóng sẵn trong image nên máy chủ chạy được không cần Internet; "
               "lần khởi động đầu cần thêm khoảng một đến hai phút để nạp mô hình. Theo dõi tiến trình bằng:", first=0, keep_next=True))
    e.append(CODE("docker compose logs -f horus-ai"))
    e.append(P("Trong log khởi động có dòng mô tả phần cứng (`[hw] ...`): khi chạy GPU phải thấy `device=cuda`.", first=0))

    e.append(H(2, "Kiểm tra sau cài đặt"))
    e.append(P("Thực hiện lần lượt các bước sau và ghi nhận kết quả:", keep_next=True))
    e.append(T(
        ["STT", "Nội dung kiểm tra", "Lệnh / thao tác", "Kết quả mong đợi"],
        [
            ["1", "Trạng thái container", "`docker compose ps`", "horus-ai ở trạng thái `healthy`, go2rtc `running`"],
            ["2", "Sức khoẻ dịch vụ", "`curl -s http://127.0.0.1:8199/api/v1/system/health`", "JSON có `\"status\": \"ok\"`, `models_loaded` liệt kê đủ hai mô hình AI"],
            ["3", "GPU được dùng", "`docker compose logs horus-ai | grep device`", "`device=cuda` (máy có GPU)"],
            ["4", "Mở giao diện", "Trình duyệt: `http://<IP-máy-chủ>:8199`", "Hiện màn hình đăng nhập “Hệ thống giám sát huấn luyện”"],
            ["5", "Đăng nhập", "Tài khoản Quản trị hệ thống", "Thấy menu Phân hệ III · Quản trị hệ thống"],
            ["6", "Thêm camera, xem trực tiếp", "Mục 5.3", "Hình ảnh camera hiện trong cửa sổ “Luồng camera”"],
        ],
        [650, 2300, 3300, 2822], center=(0,), sz=20))
    e.append(P("Sau khi kiểm tra đạt, bàn giao tài khoản cho người quản trị và yêu cầu đổi mật khẩu ngay (mục 5.2).", first=0, before=160))

    e.append(H(2, "Xem camera trực tiếp qua go2rtc"))
    e.append(P("Khi người dùng mở cửa sổ “Luồng camera”, giao diện lấy luồng từ go2rtc theo thứ tự ưu tiên WebRTC, rồi MSE, và cuối cùng là MJPEG do chính Hệ thống phát (dự phòng khi go2rtc tắt hoặc không tới được). Cách hoạt động:", keep_next=True))
    e.append(B("Khi thêm hoặc bật camera, Hệ thống tự đăng ký nguồn RTSP của camera xuống go2rtc qua API nội bộ (cổng 1984, chỉ nghe 127.0.0.1). Mật khẩu camera không rời khỏi máy chủ."))
    e.append(B("Trình duyệt không gọi trực tiếp go2rtc mà đi qua đường dẫn `/go2rtc/` của Hệ thống (cổng 8199), nên chỉ cần mở một cổng duy nhất."))
    e.append(B("WebRTC dùng UDP trong mạng LAN (cổng 8555). Khi người xem ở ngoài mạng LAN (ví dụ qua tunnel) mà không có máy chủ TURN, trình duyệt tự chuyển sang MSE qua HTTP/WebSocket, vẫn xem được."))
    e.append(B("Muốn WebRTC hoạt động xuyên mạng, khai `TURN_URLS` và `TURN_SECRET` trong `.env`, sinh cấu hình ICE cho go2rtc rồi khởi động lại:"))
    e.append(CODE("docker compose exec horus-ai python scripts/gen_go2rtc_ice.py\ndocker compose restart go2rtc"))
    e.append(P("Tệp `data/go2rtc/ice.yaml` sinh ra có hạn dùng (mặc định 365 ngày); hết hạn thì chạy lại hai lệnh trên. Tắt hẳn go2rtc bằng `GO2RTC_ENABLED=0` (Hệ thống quay về MJPEG).", first=0))

    e += FIG("08_monitoring.png", "Màn hình Giám sát trực tiếp")
    e.append(H(2, "Đồng bộ giờ camera (NTP)"))
    e.append(P("Ảnh bằng chứng điểm danh phải khớp giờ hiển thị trên màn hình camera (OSD), vì vậy giờ của máy chủ và camera cần chính xác. Hệ thống xử lý như sau:", keep_next=True))
    e.append(B("**Máy chủ:** bật đồng bộ giờ hệ thống (`timedatectl status` báo `System clock synchronized: yes`). Nếu mạng không ra Internet, trỏ chrony/systemd-timesyncd về máy chủ NTP nội bộ."))
    e.append(B("**Camera Hikvision:** Hệ thống định kỳ đọc giờ camera qua ISAPI (mỗi 60 giây) và hiển thị độ lệch ở bảng “Thiết bị camera” (cột “Giờ camera”)."))
    e.append(B("Biến `CAMERA_CLOCK_MODE` quyết định có ghi lại giờ cho camera hay không: `ntp` (mặc định) — trỏ camera vào máy chủ NTP khai ở `CAMERA_NTP_SERVER` để camera tự giữ giờ; "
               "`manual` — ghi thẳng giờ máy chủ xuống camera; `off` — chỉ đọc, không ghi (dùng khi đầu ghi hình hoặc phần mềm khác của đơn vị đã quản lý giờ camera)."))
    e.append(B("Camera không có cấu hình DNS cần khai `CAMERA_NTP_SERVER` bằng địa chỉ IP thay vì tên miền."))
    e.append(B("Nếu độ lệch vượt 2 giây mà camera không tự chỉnh được, Hệ thống tự bù khi chụp ảnh bằng chứng."))
    e.append(NOTE("với camera hãng khác (không có ISAPI), chỉnh NTP trực tiếp trên giao diện của camera; Hệ thống vẫn hoạt động bình thường."))

    e.append(H(2, "Truy cập từ xa bằng frp (tuỳ chọn)"))
    e.append(P("Dùng khi cần mở giao diện ra ngoài mạng nội bộ để trình diễn hoặc hỗ trợ từ xa. Bản triển khai chính thức tại đơn vị **không** bật tunnel; truy cập trong mạng LAN theo địa chỉ `http://<IP-máy-chủ>:8199`.", keep_next=True))
    e.append(P("Tệp `frpc.ini` ở thư mục gốc khai báo kết nối tới máy chủ frp trung gian (địa chỉ, cổng và khoá xác thực do Techainer cấp):", first=0, keep_next=True))
    e.append(CODE(
        "[common]\n"
        "server_addr = <tên-miền-máy-chủ-frp>\n"
        "server_port = 7000\n"
        "token = ***\n"
        "\n"
        "[military-attendance]\n"
        "type = http\n"
        "local_ip = 0.0.0.0\n"
        "local_port = 8199\n"
        "subdomain = <tên-miền-con>"))
    e.append(P("Bật và tắt tunnel:", first=0, keep_next=True))
    e.append(CODE("docker compose --profile tunnel up -d frpc\ndocker compose stop frpc"))
    e.append(NOTE("giao diện không dùng phiên đăng nhập bảo mật cấp cao (xem mục 5.1) nên chỉ mở tunnel trong thời gian cần thiết; không công bố địa chỉ truy cập ngoài đối tượng được phép."))
    return e


def sec5():
    e = []
    e.append(H(1, "QUẢN TRỊ HỆ THỐNG"))
    e.append(H(2, "Đăng nhập và phân quyền theo vai trò"))
    e.append(P("Truy cập `http://<IP-máy-chủ>:8199`, nhập tên đăng nhập và mật khẩu. Hệ thống có hai vai trò, mỗi vai trò có một tài khoản được khởi tạo khi chạy lần đầu "
               "(mật khẩu ban đầu lấy từ `CBQH_PASSWORD` và `QTHT_PASSWORD` trong `.env`, bàn giao riêng cho đơn vị):", keep_next=True))
    e.append(T(
        ["Vai trò", "Tài khoản", "Phạm vi chức năng"],
        [
            ["Cán bộ quản lý", "`cbqh`", "Phần **Nghiệp vụ huấn luyện** (Phân hệ I và II): Lịch & Tiến độ, An toàn bắn đạn thật, Nhật ký điểm danh, Lịch sử vi phạm"],
            ["Quản trị hệ thống", "`qtht`", "Toàn bộ chức năng của Cán bộ quản lý, thêm **Phân hệ III · Quản trị hệ thống**: Giám sát trực tiếp, Cấu hình thời khoá biểu, Vùng giám sát, Thiết bị camera, Đăng ký khuôn mặt"],
        ],
        [2000, 1500, 5572]))
    e.append(P("Sau khi đăng nhập, thanh menu bên trái hiện đúng các mục theo vai trò. Nhấn vào ảnh đại diện ở góc dưới cùng bên trái để mở menu tài khoản (Thông tin cá nhân, Đăng xuất).", first=0, before=160))
    e += FIG("01_login.png", "Màn hình đăng nhập")
    e.append(NOTE("vai trò chỉ dùng để giao diện hiển thị đúng menu cho từng đối tượng; Hệ thống chưa kiểm quyền ở từng API. Vì vậy cần đặt máy chủ trong mạng nội bộ, "
                  "giới hạn bằng tường lửa các máy được phép truy cập cổng 8199. Hệ thống tạm khoá chức năng đăng nhập sau nhiều lần nhập sai liên tiếp (tối đa 10 lần trong 10 phút)."))

    e.append(H(2, "Đổi mật khẩu và Thông tin cá nhân"))
    e.append(P("Mỗi người dùng tự đổi mật khẩu của mình:", keep_next=True))
    e.append(B("Nhấn vào ảnh đại diện ở góc dưới cùng bên trái, chọn **Thông tin cá nhân**."))
    e.append(B("Cập nhật tên hiển thị nếu cần; nhập mật khẩu hiện tại, mật khẩu mới và xác nhận mật khẩu mới, rồi nhấn lưu."))
    e.append(B("Sau khi đổi mật khẩu, các phiên đăng nhập cũ của tài khoản đó hết hiệu lực; đăng nhập lại bằng mật khẩu mới."))
    e.append(P("Mật khẩu được lưu dạng băm (PBKDF2) trong tệp `data/users.json`. **Bắt buộc đổi mật khẩu ngay trong lần đăng nhập đầu tiên.** "
               "Trường hợp quên mật khẩu, xem mục 7.5.", first=0))

    e.append(H(2, "Quản lý thiết bị camera"))
    e.append(P("Chọn menu **Thiết bị camera** (Phân hệ III). Màn hình “Quản lý thiết bị camera giám sát” liệt kê camera với các cột: Mã, Tên camera, Nguồn tín hiệu, Khu vực, FPS, Trạng thái, Giờ camera và Thao tác.", keep_next=True))
    e.append(P("**Thêm camera:** nhấn **Thêm thiết bị**, khai báo:", first=0, keep_next=True))
    e.append(T(
        ["Trường", "Ý nghĩa"],
        [
            ["Tên camera, Mã camera, Khu vực", "Thông tin nhận diện hiển thị trên các màn hình giám sát (ví dụ “Sân tập trung”, “CAM-01”, “Thao trường số 1”)"],
            ["Loại nguồn", "RTSP (camera mạng), Tệp video (chạy thử) hoặc Webcam"],
            ["Số khung hình/giây xử lý", "Tốc độ AI phân tích; giá trị cao tốn tài nguyên hơn"],
            ["Đường dẫn nguồn (luồng chính)", "Địa chỉ RTSP, ví dụ `rtsp://<tài-khoản>:***@<IP-camera>:554/<luồng>`; luồng chính dùng cho AI và ảnh bằng chứng"],
            ["Đường dẫn luồng phụ (tuỳ chọn)", "Luồng độ phân giải thấp dùng để xem trực tiếp cho nhẹ"],
        ],
        [3200, 5872]))
    e.append(B("Nhấn **Lưu thiết bị**. Camera được bật và trạng thái chuyển sang online khi nhận được hình; nếu không, xem mục 7.1."))
    e.append(B("Cột Thao tác có các nút: **Xem luồng** (mở cửa sổ “Luồng camera” xem trực tiếp), **Chạy/Dừng** camera, **Sửa** và **Xoá**."))
    e.append(B("Cột “Giờ camera” hiển thị giờ camera và độ lệch so với máy chủ (xem mục 4.6)."))
    e.append(P("Cấu hình camera lưu trong tệp `data/cameras.json`.", first=0))

    e += FIG("11_cameras.png", "Màn hình Thiết bị camera")
    e.append(H(2, "Vẽ vùng giám sát: vùng điểm danh, vùng cấm, vạch an toàn"))
    e.append(P("Chọn menu **Vùng giám sát**. Màn hình “Vùng giám sát trên camera” hiển thị khung hình camera đang chọn để vẽ trực tiếp. Có ba loại vùng:", keep_next=True))
    e.append(T(
        ["Loại vùng", "Hình dạng", "Tác dụng"],
        [
            ["Vùng điểm danh", "Đa giác (tối thiểu 3 điểm)", "Chỉ đếm và nhận diện người đứng trong vùng này khi điểm danh"],
            ["Vùng cấm bắn đạn thật", "Đa giác (tối thiểu 3 điểm)", "Có người vào vùng là vi phạm, sinh cảnh báo đỏ kèm ảnh và clip 10 giây"],
            ["Vạch an toàn", "Đường thẳng (2 điểm)", "Cảnh báo khi có người vượt qua vạch"],
        ],
        [2500, 2700, 3872]))
    e.append(P("Các bước vẽ vùng:", first=0, before=160, keep_next=True))
    e.append(B("Chọn camera, nhấn **Vẽ vùng mới** và đặt **Tên vùng**."))
    e.append(B("Chọn mục đích ở ô “Vùng này dùng để làm gì”; chọn đối tượng phát hiện (Người, hoặc Động vật/Vật thể)."))
    e.append(B("Nhấp chuột lên khung hình để thêm từng điểm của đa giác (hoặc 2 điểm của vạch). Toạ độ được chuẩn hoá và hiển thị ở ô “Toạ độ chuẩn hoá (JSON)”, có thể chỉnh trực tiếp."))
    e.append(B("Giữ ô **Bật vùng này** để vùng có hiệu lực (tắt thì vẫn lưu nhưng không sinh cảnh báo), rồi nhấn **Lưu vùng**."))
    e.append(P("Vùng giám sát lưu trong tệp `data/zone_rules.json`. Sau khi sửa vùng, kiểm tra lại bằng cách cho một người thử bước vào vùng và xem cảnh báo tại mục 5.7.", first=0))

    e += FIG("10_zones.png", "Màn hình Vùng giám sát")
    e.append(H(2, "Cấu hình thời khoá biểu"))
    e.append(P("Chọn menu **Cấu hình thời khoá biểu**. Mỗi dòng là một ca huấn luyện; Hệ thống dựa vào thời khoá biểu để tự mở phiên điểm danh. Nhấn thêm ca và khai báo:", keep_next=True))
    e.append(T(
        ["Trường", "Ý nghĩa"],
        [
            ["Tên nhiệm vụ / Nội dung huấn luyện", "Tên ca huấn luyện"],
            ["Loại huấn luyện", "Huấn luyện đào tạo (Phân hệ I) hoặc Huấn luyện chiến đấu (Phân hệ II)"],
            ["Ca trực, Đơn vị áp dụng, Đội học/Lớp", "Ca sáng, Ca chiều, Ca đêm; đơn vị và lớp tham gia"],
            ["Giờ bắt đầu, Giờ kết thúc", "Khung giờ của ca; ca đêm được phép vắt qua nửa đêm (ví dụ 21:00 đến 05:00)"],
            ["Từ ngày (`date_from`), Đến ngày (`date_to`)", "Khoảng ngày ca có hiệu lực; để trống thì không giới hạn"],
            ["Thứ trong tuần (`weekdays`)", "Chọn các thứ ca được chạy (thứ Hai đến Chủ nhật); để trống thì lặp mọi ngày"],
            ["Tên bài học, Giáo viên phụ trách, Thao trường thực hiện", "Thông tin nghiệp vụ hiển thị ở Lịch & Tiến độ"],
            ["Camera giám sát", "Camera gán cho ca; chưa gán thì ca không được điểm danh tự động"],
            ["Thời gian tập trung x (phút)", "Độ dài cửa sổ điểm danh đầu giờ và cuối giờ"],
            ["Sĩ số chuẩn", "Quân số dự kiến để đối chiếu"],
            ["Dung sai đi chậm / về sớm (phút)", "Ngưỡng để xếp loại vi phạm giờ giấc"],
        ],
        [3600, 5472], sz=20))
    e.append(P("Quy tắc phạm vi ngày: không khai gì thì ca **lặp mọi ngày**; khai khoảng ngày thì ca chỉ chạy trong đợt đó; khai thứ thì ca chỉ chạy vào những thứ đã chọn. "
               "Ngoài phạm vi đã khai, Hệ thống không mở cửa sổ điểm danh và ca không hiện trong màn Lịch & Tiến độ. Thời khoá biểu lưu trong `data/schedules.json`.", first=0, before=160))

    e += FIG("09_schedule_cfg.png", "Màn hình Cấu hình thời khoá biểu")
    e.append(H(2, "Đăng ký khuôn mặt quân nhân"))
    e.append(P("Chọn menu **Đăng ký khuôn mặt**. Hệ thống chỉ định danh được những quân nhân đã đăng ký mẫu khuôn mặt. Các bước:", keep_next=True))
    e.append(B("Nhập **Họ và tên**, **Số hiệu quân nhân**, **Cấp bậc** và **Đơn vị**."))
    e.append(B("Chọn nguồn ảnh mẫu: **Webcam** (chụp trực tiếp bằng camera máy tính) hoặc **Tải ảnh** (chọn tệp ảnh chân dung có sẵn)."))
    e.append(B("Với quân nhân đang xuất hiện trước camera giám sát: mở hồ sơ trong “Danh sách quân nhân đã đăng ký” rồi nhấn **Lấy mẫu từ camera** để chụp mẫu ngay từ luồng camera thật; "
               "hoặc dùng mục “Mặt chưa xác định từ camera” để gán khuôn mặt hệ thống đã thu được cho đúng quân nhân."))
    e.append(B("Nên đăng ký 3–5 mẫu cho mỗi người: nhìn thẳng, hơi nghiêng trái, hơi nghiêng phải, có và không đội mũ. Ảnh phải rõ mặt, đủ sáng, chỉ có một người."))
    e.append(P("Dữ liệu khuôn mặt lưu trong thư mục `data/face_samples/` và `data/face_avatars/`. Khi đổi `FACE_MODEL` hoặc nghi ngờ mẫu cũ không còn khớp, "
               "tạo lại vector đặc trưng bằng `docker compose exec horus-ai python scripts/reembed_samples.py` (mặc định chỉ chạy thử và in báo cáo; thêm `--apply` để ghi thật, script tự sao lưu tệp trước khi ghi) rồi khởi động lại `horus-ai`.", first=0))

    e += FIG("12_registration.png", "Màn hình Đăng ký khuôn mặt")
    e.append(H(2, "Xem điểm danh, lịch sử vi phạm và xác nhận sự kiện"))
    e.append(T(
        ["Menu", "Nội dung"],
        [
            ["Lịch & Tiến độ", "Tổng hợp lịch và tiến độ huấn luyện; chi tiết từng ca với đối chiếu quân số đầu buổi, cuối buổi và danh sách tham gia"],
            ["An toàn bắn đạn thật", "Trung tâm giám sát an toàn: hình camera, phát hiện xâm nhập thời gian thực, nhật ký vi phạm đã xử lý"],
            ["Nhật ký điểm danh", "Nhật ký và lịch sử điểm danh quân số theo ca, kèm ảnh bằng chứng từng mốc"],
            ["Lịch sử vi phạm", "Lịch sử vi phạm an toàn; lọc theo trạng thái Chưa xử lý/Đã xử lý"],
        ],
        [2700, 6372]))
    e.append(P("**Xác nhận sự kiện:** khi có sự kiện mới (xâm nhập, vi phạm, lỗi camera…), biểu tượng chuông ở góc trên hiện số sự kiện chờ xử lý. Mở thẻ sự kiện, xem ảnh và nhấn **Xem clip 10s** "
               "để kiểm tra, sau đó nhấn **Xác nhận xử lý**. Sự kiện đã xác nhận ghi lại tên người xử lý và chuyển sang trạng thái “Đã xử lý”. "
               "Sự kiện cảnh báo vùng cấm đang diễn ra còn có nút xác nhận ngay tại màn hình An toàn bắn đạn thật.", first=0, before=160))
    e.append(P("Biên bản điểm danh lưu trong `data/attendance_logs.json`, ảnh bằng chứng trong `data/attendance_evidence/`, sự kiện trong `data/events.json` và `data/events/`.", first=0))
    e += FIG("06_logs.png", "Màn hình Nhật ký điểm danh")
    e += FIG("07_violations.png", "Màn hình Lịch sử vi phạm")
    e += FIG("05_safety.png", "Màn hình An toàn bắn đạn thật")
    return e


def sec6():
    e = []
    e.append(H(1, "VẬN HÀNH"))
    e.append(H(2, "Sao lưu và khôi phục dữ liệu"))
    e.append(P("Toàn bộ dữ liệu cần giữ nằm trong thư mục `data/` cạnh tệp compose (được gắn vào container tại `/app/data`):", keep_next=True))
    e.append(T(
        ["Tệp/thư mục", "Nội dung", "Sao lưu"],
        [
            ["`users.json`", "Tài khoản và mật khẩu băm", "Có"],
            ["`cameras.json`, `schedules.json`, `zone_rules.json`", "Cấu hình camera, thời khoá biểu, vùng giám sát", "Có"],
            ["`registered_faces.json`, `face_samples/`, `face_avatars/`", "Hồ sơ và mẫu khuôn mặt quân nhân", "Có"],
            ["`attendance_logs.json`, `attendance_evidence/`", "Biên bản điểm danh và ảnh bằng chứng", "Có"],
            ["`events.json`", "Danh mục sự kiện, xác nhận xử lý", "Có"],
            ["`events/` (ảnh và clip sự kiện)", "Dung lượng lớn, đã có chính sách tự xoá (mục 6.2)", "Bỏ qua trong bản sao lưu hằng ngày"],
            ["`go2rtc/`, `hw_profile.json`", "Cấu hình sinh tự động của go2rtc và hồ sơ phần cứng", "Có thể tạo lại"],
        ],
        [3500, 3500, 2072], sz=20))
    e.append(P("**Sao lưu hằng ngày.** Dùng script `scripts/ops/backup_data.sh`: nén `data/` (trừ ảnh/clip trong `data/events/`) thành tệp `horus-data-<ngày-giờ>.tgz`, "
               "đặt quyền 600 và tự xoá các bản cũ hơn `KEEP_DAYS` ngày (mặc định 14). Cài lịch chạy 02:15 mỗi ngày bằng cron của root:", first=0, before=160, keep_next=True))
    e.append(CODE(
        "sudo crontab -e\n"
        "# thêm dòng sau:\n"
        "15 2 * * * /opt/horus/src/scripts/ops/backup_data.sh \\\n"
        "  >> /opt/horus/backups/backup.log 2>&1"))
    e.append(P("Mặc định bản sao lưu nằm ở thư mục `backups/` cùng cấp với thư mục mã nguồn (đổi bằng biến `DEST`). Nên chép định kỳ bản sao lưu sang ổ đĩa hoặc máy chủ khác, tránh mất cả hai khi hỏng ổ đĩa.", first=0))
    e.append(P("**Khôi phục.** Thực hiện khi hỏng dữ liệu hoặc chuyển Hệ thống sang máy mới:", first=0, keep_next=True))
    e.append(CODE(
        "cd /opt/horus/src\n"
        "docker compose stop horus-ai\n"
        "mv data data.hong-$(date +%Y%m%d)        # giữ lại để đối chiếu\n"
        "tar xzf /opt/horus/backups/horus-data-<ngày-giờ>.tgz\n"
        "docker compose up -d horus-ai\n"
        "docker compose logs --tail 50 horus-ai"))
    e.append(P("Sau khi khôi phục, đăng nhập và kiểm tra camera, thời khoá biểu, danh sách quân nhân. Ảnh/clip sự kiện cũ không nằm trong bản sao lưu nên thẻ sự kiện cũ có thể không hiện ảnh; các thẻ mới không bị ảnh hưởng.", first=0))

    e.append(H(2, "Chính sách lưu trữ và dọn dữ liệu"))
    e.append(P("Ảnh và clip sự kiện (thư mục `data/events/`) tăng liên tục nên Hệ thống tự dọn theo chính sách trong `app/retention.py`. Tác vụ nền chạy định kỳ khi `horus-ai` hoạt động và xoá:", keep_next=True))
    e.append(T(
        ["Đối tượng", "Quy tắc", "Biến cấu hình (mặc định)"],
        [
            ["Clip sự kiện (.mp4)", "Xoá clip cũ hơn N ngày", "`RETENTION_CLIP_DAYS` (7)"],
            ["Ảnh sự kiện (.jpg)", "Xoá ảnh cũ hơn N ngày", "`RETENTION_IMAGE_DAYS` (30)"],
            ["Tệp mồ côi", "Tệp trong `events/` không còn được `events.json` tham chiếu, cũ hơn 1 giờ", "Cố định 1 giờ"],
            ["Ổ đĩa sắp đầy", "Khi dung lượng trống dưới N%, xoá tệp cũ nhất đến khi đủ", "`RETENTION_MIN_FREE_PCT` (10)"],
            ["Chu kỳ chạy", "Số phút giữa hai lần dọn", "`RETENTION_INTERVAL_MIN` (60)"],
            ["Bật/tắt", "Đặt 0 để tắt hẳn tác vụ dọn tự động", "`RETENTION_ENABLED` (1)"],
        ],
        [2300, 3900, 2872], sz=20))
    e.append(P("Ảnh bằng chứng điểm danh và biên bản điểm danh **không** bị dọn tự động; theo dõi dung lượng và lưu trữ ra ngoài theo quy định của đơn vị. "
               "Muốn chạy dọn thủ công hoặc xem trước, dùng `scripts/cleanup_events.py` (mặc định chỉ báo cáo, không xoá):", first=0, before=160, keep_next=True))
    e.append(CODE(
        "# xem trước, không xoá gì\n"
        "docker compose exec horus-ai python scripts/cleanup_events.py\n"
        "# xoá thật, giữ clip 14 ngày, ảnh 60 ngày\n"
        "docker compose exec horus-ai python scripts/cleanup_events.py \\\n"
        "  --clip-days 14 --image-days 60 --apply"))
    e.append(P("Các tuỳ chọn khác: `--orphan-grace-hours` (giờ), `--min-free-pct` (phần trăm), `--data-dir` (thư mục dữ liệu). Sau khi đổi biến `RETENTION_*` trong `.env`, chạy lại `docker compose up -d` để có hiệu lực.", first=0))

    e.append(H(2, "Giám sát tài nguyên"))
    e.append(P("Các cách theo dõi tình trạng Hệ thống:", keep_next=True))
    e.append(B("**API sức khoẻ:** `curl -s http://127.0.0.1:8199/api/v1/system/health` trả về số camera đang chạy, số sự kiện chờ xử lý, số quân nhân đã đăng ký và chỉ số từng camera "
               "(số khung đọc/giây, số khung AI/giây, độ trễ suy luận p50/p95, tuổi khung hình, số lần nối lại, độ lệch giờ camera)."))
    e.append(B("**Docker:** `docker compose ps` (trạng thái healthy), `docker stats` (CPU, RAM của container), `docker compose logs --tail 100 horus-ai`."))
    e.append(B("**GPU:** `nvidia-smi` (nhiệt độ, bộ nhớ, mức sử dụng); chạy `watch -n 2 nvidia-smi` để theo dõi liên tục."))
    e.append(B("**Ổ đĩa:** `df -h` và `du -sh data/events data/attendance_evidence`; cảnh báo khi dung lượng trống dưới 20%."))
    e.append(B("**Tự phục hồi:** script `scripts/ops/watchdog.sh` gọi API sức khoẻ mỗi phút; nếu lỗi 3 lần liên tiếp thì khởi động lại container `horus-ai` (Docker chỉ đánh dấu unhealthy chứ không tự khởi động lại). Cài bằng cron của root:"))
    e.append(CODE(
        "* * * * * /opt/horus/src/scripts/ops/watchdog.sh \\\n"
        "  >> /opt/horus/backups/watchdog.log 2>&1"))
    e.append(P("Script đọc tên container từ biến `CONTAINER`; kiểm tra tên thật bằng `docker ps` và đặt biến này nếu khác mặc định.", first=0))
    e.append(P("Khi cần đo năng lực máy (số camera tối đa) hoặc sau khi thay CPU/GPU, chạy công cụ đo `scripts/bench_hw.py` theo hướng dẫn ở đầu tệp; kết quả ghi vào `data/hw_profile.json` và được đọc ở lần khởi động kế tiếp. "
               "Khi phần cứng đổi, hồ sơ cũ tự bị bỏ qua (có cảnh báo trong log).", first=0))

    e.append(H(2, "Cập nhật phiên bản"))
    e.append(P("Quy trình cập nhật có thể quay lui:", keep_next=True))
    e.append(B("Sao lưu dữ liệu ngay trước khi cập nhật: `scripts/ops/backup_data.sh`."))
    e.append(B("Gắn nhãn cho image đang chạy để rollback, ví dụ `docker tag horus-ai:latest-gpu horus-ai:truoc-cap-nhat`."))
    e.append(B("Chép bộ cài mới đè lên thư mục mã nguồn (giữ nguyên `.env` và `data/`), đặt `HORUS_VERSION` mới trong `.env`."))
    e.append(B("Dựng lại và khởi chạy:"))
    e.append(CODE(
        "docker compose -f docker-compose.yml \\\n"
        "  -f docker-compose.gpu.yml up -d --build\n"
        "docker compose ps\n"
        "curl -s http://127.0.0.1:8199/api/v1/system/health"))
    e.append(B("Đăng nhập, kiểm tra camera, xem luồng trực tiếp, một ca điểm danh thử. Nếu lỗi, khôi phục image cũ bằng `docker tag` và `docker compose up -d`, hoặc khôi phục `data/` theo mục 6.1."))
    e.append(P("Một số bản cập nhật kèm script vá dữ liệu cũ. Ví dụ vá biên bản điểm danh ca đêm (chạy một lần, an toàn khi chạy lại): "
               "`python scripts/fix_overnight_logs.py` để xem báo cáo; dừng `horus-ai`; thêm `--apply` để ghi thật (script tự sao lưu `attendance_logs.json`); khởi động lại. "
               "Ghi chú phát hành của từng bản nêu rõ có cần chạy script hay không.", first=0))
    e.append(P("Muốn đổi sang model nhận diện mặt khác (`FACE_MODEL`), phải tạo lại vector khuôn mặt theo mục 5.6 sau khi đổi.", first=0))
    return e


def sec7():
    e = []
    e.append(H(1, "XỬ LÝ SỰ CỐ THƯỜNG GẶP"))
    e.append(P("Trước khi xử lý, thu thập thông tin: `docker compose ps`, `docker compose logs --tail 200 horus-ai go2rtc` và kết quả `curl -s http://127.0.0.1:8199/api/v1/system/health`.", first=0))
    e.append(H(2, "Mất luồng camera"))
    e.append(P("**Hiện tượng:** camera ở trạng thái offline, màn hình đen hoặc hình đứng; sự kiện hệ thống báo không bật được camera.", first=0))
    e.append(P("**Cách xử lý:**", first=0, keep_next=True))
    e.append(B("Từ máy chủ, kiểm tra camera có thông mạng: `ping <IP-camera>`; kiểm tra cổng RTSP: `nc -vz <IP-camera> 554`."))
    e.append(B("Kiểm tra lại đường dẫn RTSP, tài khoản, mật khẩu trong mục Thiết bị camera (nút **Sửa**). Thử đường dẫn bằng VLC hoặc `ffprobe` trên máy khác."))
    e.append(B("Camera hạn chế số kết nối đồng thời: tắt bớt các phần mềm khác đang kéo luồng (đầu ghi, VLC) rồi thử lại."))
    e.append(B("Hình xem trực tiếp không hiện nhưng AI vẫn chạy: kiểm tra go2rtc (`docker compose logs go2rtc`), thử tải lại trình duyệt; đã có cơ chế dự phòng MJPEG khi go2rtc lỗi. "
               "Người xem ở xa mà không có TURN sẽ chuyển sang MSE, hình có thể chậm hơn (mục 4.5)."))
    e.append(B("Luồng chập chờn: giảm độ phân giải/bitrate ở camera, dùng luồng phụ cho xem trực tiếp, kiểm tra chất lượng đường truyền. Chỉ số `reconnects` và `frame_age_ms` trong API sức khoẻ cho biết số lần nối lại và tuổi khung hình."))
    e.append(B("Nhấn **Dừng** rồi **Chạy** lại camera ở cột Thao tác; nếu vẫn lỗi, khởi động lại dịch vụ: `docker compose restart horus-ai go2rtc`."))

    e.append(H(2, "Lệch giờ"))
    e.append(P("**Hiện tượng:** giờ trên ảnh bằng chứng, nhật ký điểm danh không khớp giờ hiển thị trên camera; mốc điểm danh mở sai thời điểm.", first=0))
    e.append(P("**Cách xử lý:**", first=0, keep_next=True))
    e.append(B("Kiểm tra giờ máy chủ: `timedatectl status` — phải đúng múi giờ `Asia/Ho_Chi_Minh` và `System clock synchronized: yes`. Sửa NTP của máy chủ nếu chưa đồng bộ."))
    e.append(B("Xem cột “Giờ camera” ở mục Thiết bị camera để biết độ lệch. Chế độ `ntp` mặc định sẽ trỏ camera vào máy chủ NTP; camera không phân giải được tên miền phải dùng địa chỉ IP trong `CAMERA_NTP_SERVER`."))
    e.append(B("Nếu có thiết bị khác (đầu ghi, phần mềm quản lý) liên tục đẩy giờ sai xuống camera, đặt `CAMERA_CLOCK_MODE=off` để Hệ thống chỉ đọc và tự bù độ lệch khi chụp ảnh, đồng thời chỉnh lại thiết bị kia."))
    e.append(B("Camera khai sai múi giờ (giờ hiển thị đúng nhưng múi giờ lưu trong camera khác +07): chỉnh múi giờ trên giao diện camera."))
    e.append(B("Sau khi sửa, `docker compose restart horus-ai` và kiểm tra lại độ lệch sau vài phút."))

    e.append(H(2, "GPU không được nhận"))
    e.append(P("**Hiện tượng:** log khởi động báo `device=cpu` hoặc báo lỗi CUDA; tốc độ xử lý thấp; container không khởi động khi dùng lớp `docker-compose.gpu.yml`.", first=0))
    e.append(P("**Cách xử lý:**", first=0, keep_next=True))
    e.append(B("Chạy `nvidia-smi` trên máy chủ: nếu lỗi, cài lại hoặc nạp lại NVIDIA driver (mục 3.3) và khởi động lại máy."))
    e.append(B("Chạy `docker run --rm --gpus all nvidia/cuda:12.8.0-base-ubuntu24.04 nvidia-smi`: nếu lỗi, cài/cấu hình lại NVIDIA Container Toolkit (`sudo nvidia-ctk runtime configure --runtime=docker`, khởi động lại Docker)."))
    e.append(B("Bảo đảm khởi chạy bằng cả hai tệp `-f docker-compose.yml -f docker-compose.gpu.yml` và image được dựng với `TORCH_VARIANT=cu128` (thêm `--build`)."))
    e.append(B("Driver quá cũ so với CUDA 12.8: nâng driver lên dòng 570 trở lên."))
    e.append(B("Đặt `AI_DEVICE=cuda` trong `.env` để Hệ thống báo lỗi rõ ràng thay vì âm thầm rơi về CPU; xem `docker compose logs horus-ai | grep -i -E \"hw|cuda\"`."))

    e.append(H(2, "Không nhận diện được khuôn mặt"))
    e.append(P("**Hiện tượng:** quân nhân đã đăng ký nhưng vẫn hiện “chưa xác định”, điểm danh thiếu người.", first=0))
    e.append(P("**Cách xử lý:**", first=0, keep_next=True))
    e.append(B("Kiểm tra quân nhân đã có hồ sơ và mẫu khuôn mặt ở mục Đăng ký khuôn mặt; số quân nhân đăng ký hiện ở trường `registered_personnel` của API sức khoẻ."))
    e.append(B("Bổ sung mẫu bằng nút **Lấy mẫu từ camera** khi người đó đứng trong khu vực điểm danh; thêm mẫu ở các góc nghiêng, có và không đội mũ."))
    e.append(B("Kiểm tra chất lượng hình: khuôn mặt quá nhỏ (camera quá xa), ngược sáng, mờ do độ phân giải/bitrate thấp. Điều chỉnh góc đặt camera hoặc tăng độ phân giải luồng chính."))
    e.append(B("Đã đổi `FACE_MODEL` mà chưa tạo lại vector khuôn mặt: chạy `scripts/reembed_samples.py` (mục 5.6)."))
    e.append(B("Nhận diện nhầm người: tăng nhẹ `FACE_SIM_THRESHOLD`; bỏ sót nhiều: giảm nhẹ ngưỡng này và bổ sung mẫu. Mỗi lần chỉ chỉnh một ít, thử lại rồi mới chỉnh tiếp."))
    e.append(B("Máy yếu chạy CPU: giảm `AI_FPS` hoặc số camera; máy có GPU kiểm tra theo mục 7.3 vì khi chạy CPU Hệ thống quét khuôn mặt ít hơn."))

    e.append(H(2, "Không truy cập được giao diện hoặc quên mật khẩu"))
    e.append(B("Không mở được trang: kiểm tra `docker compose ps`, `curl http://127.0.0.1:8199/api/v1/system/health` trên máy chủ, tường lửa (`sudo ufw status`) và cổng `HORUS_PORT`."))
    e.append(B("Đăng nhập báo bị khoá do nhập sai nhiều lần: chờ 10 phút hoặc khởi động lại `horus-ai`."))
    e.append(B("Quên mật khẩu: quản trị viên hạ tầng dừng `horus-ai`, đổi tên `data/users.json` thành tệp sao lưu rồi khởi động lại; "
               "Hệ thống tạo lại hai tài khoản mặc định theo `CBQH_PASSWORD` và `QTHT_PASSWORD` trong `.env`. Đăng nhập rồi đổi mật khẩu ngay (mục 5.2). "
               "Hồ sơ khuôn mặt, camera và biên bản không bị ảnh hưởng."))
    e.append(P("Nếu sự cố vẫn chưa khắc phục được, gửi kết quả các lệnh thu thập thông tin ở đầu mục này tới đầu mối hỗ trợ của Techainer.", first=0, before=160))
    return e
def strip_marks(el):
    for h in list(el.iter(W + "highlight")):
        h.getparent().remove(h)
    for h in list(el.iter(W + "lastRenderedPageBreak")):
        h.getparent().remove(h)


def set_cover_value(p, value):
    """Giữ run nhãn (đầu tiên), thay nội dung các run sau bằng value."""
    rs = p.findall(W + "r")
    for r in rs[2:]:
        p.remove(r)
    t = rs[1].find(W + "t")
    t.text = " " + value
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def build_toc(sdt, headings, pages):
    ps = sdt.findall(".//" + W + "p")
    first_proto, last_p = ps[0], ps[-1]
    toc2_proto = ps[1]
    body_parent = first_proto.getparent()
    # tìm TOC1 sạch (không có field begin) làm mẫu
    toc1_proto = ps[2]
    toc3 = None
    for p in ps:
        st = p.find(W + "pPr/" + W + "pStyle")
        if st is not None and st.get(W + "val") == "TOC3":
            toc3 = p
            break
    toc3_proto = toc3 if toc3 is not None else toc2_proto
    # field begin runs của p[0] (TOC \o ... separate)
    fld_runs = [r for r in first_proto.findall(W + "r")]
    for p in ps[:-1]:
        body_parent.remove(p)
    cnt = [0, 0, 0]
    newps = []
    for i, (lvl, text, bm) in enumerate(headings):
        cnt[lvl - 1] += 1
        for k in range(lvl, 3):
            cnt[k] = 0
        num = ".".join(str(c) for c in cnt[:lvl]) + "."
        proto = {1: toc1_proto, 2: toc2_proto, 3: toc3_proto}[lvl]
        p = copy.deepcopy(proto)
        hl = p.find(W + "hyperlink")
        hl.set(W + "anchor", bm)
        ts = hl.findall(".//" + W + "t")
        # run đầu = số, run thứ 2 = tiêu đề, run cuối = số trang
        ts[0].text = num
        ts[1].text = text
        ts[-1].text = str(pages.get(bm, 1))
        for it in hl.iter(W + "instrText"):
            it.text = " PAGEREF %s \\h " % bm
        if i == 0:
            # chèn các run mở field (begin/instr/separate) trước hyperlink
            for r in fld_runs:
                hl.addprevious(copy.deepcopy(r))
        newps.append(p)
    for p in newps:
        last_p.addprevious(p)




def build(pages):
    doc = Document(TEMPLATE)
    body = doc.element.body
    orig = list(body)

    def txt(el):
        return "".join(t.text or "" for t in el.iter(W + "t"))

    assert txt(orig[34]).strip() == "MỤC LỤC", txt(orig[34])
    cover = orig[0:37]
    final_sect = orig[-1]
    assert final_sect.tag == W + "sectPr"

    # ---- bìa (bỏ dòng Gói thầu / Chủ đầu tư)
    for _i in (15, 17):
        cover[_i].getparent().remove(cover[_i])
    set_cover_value(cover[16], PROJECT)
    set_cover_value(cover[18], COMPANY)
    p10 = cover[10]
    rs = p10.findall(W + "r")
    rs[0].find(W + "t").text = "TÀI LIỆU HƯỚNG DẪN CÀI ĐẶT VÀ QUẢN TRỊ"
    for r in rs[1:]:
        p10.remove(r)
    # ---- Lịch sử phiên bản (sau bìa, trước MỤC LỤC)
    toc_title = cover[34]
    toc_title.addprevious(P("**LỊCH SỬ PHIÊN BẢN**", first=0, jc="center", before=240, after=120))
    toc_title.addprevious(T(["Phiên bản", "Ngày", "Nội dung", "Người thực hiện"], [VERSION_ROW],
                            [1300, 1700, 3772, 2300], center=(0, 1)))
    toc_title.addprevious(SP())

    # ---- nội dung
    CTX.headings.clear()
    CTX.bm_id = 1000
    FIGS.clear()
    FIG_NO[0] = 0
    new = []
    for f in (sec1, sec2, sec3, sec4, sec5, sec6, sec7):
        new += f()

    # ---- chèn ảnh chụp giao diện nếu có (assets/screens_hd) - hiện không dùng
    for el in orig[37:-1]:
        body.remove(el)
    for el in new:
        final_sect.addprevious(el)

    from docx.text.paragraph import Paragraph
    from docx.shared import Cm
    for pel, path in FIGS:
        Paragraph(pel, doc._body).add_run().add_picture(path, width=Cm(15.5))

    # ---- đánh số tĩnh: số mục ghi thẳng vào tiêu đề
    cnt = [0, 0, 0]
    nh = 0
    for el in body.iterchildren(W + "p"):
        st = el.find(W + "pPr/" + W + "pStyle")
        if st is None or st.get(W + "val") not in ("A1", "A2", "A3"):
            continue
        if not txt(el).strip():
            st.set(W + "val", "Normal")
            continue
        if txt(el).strip().upper() == "MỤC LỤC":
            continue
        lvl = int(st.get(W + "val")[1])
        cnt[lvl - 1] += 1
        for k in range(lvl, 3):
            cnt[k] = 0
        staticize_heading(el, ".".join(str(c) for c in cnt[:lvl]) + ".")
        assert CTX.headings[nh][0] == lvl, (nh, CTX.headings[nh])
        nh += 1
    assert nh == len(CTX.headings), (nh, len(CTX.headings))

    # ---- TOC
    sdt = [e for e in cover if e.tag == W + "sdt"][0]
    build_toc(sdt, CTX.headings, pages)

    # ---- bỏ ảnh/rel mồ côi
    xml = etree.tostring(body).decode()
    used = set(re.findall(r'r:(?:embed|id|link)="(rId\d+)"', xml))
    for rid, rel in list(doc.part.rels.items()):
        if "image" in rel.reltype and rid not in used:
            del doc.part.rels[rid]

    # ---- numbering: danh sách bullet
    numbering = doc.part.numbering_part.element
    abs_xml = (
        '<w:abstractNum %s w:abstractNumId="90"><w:multiLevelType w:val="hybridMultilevel"/>'
        '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/><w:lvlJc w:val="left"/>'
        '<w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman" w:hint="default"/></w:rPr></w:lvl>'
        "</w:abstractNum>" % NSDECL
    )
    first_num = numbering.find(W + "num")
    first_num.addprevious(X(abs_xml))
    numbering.append(X('<w:num %s w:numId="90"><w:abstractNumId w:val="90"/></w:num>' % NSDECL))

    # ---- thuộc tính tài liệu
    cp = doc.core_properties
    cp.author = COMPANY
    cp.last_modified_by = COMPANY
    cp.title = "Tài liệu hướng dẫn cài đặt và quản trị - Camera giám sát"
    cp.subject = PROJECT
    import datetime

    cp.modified = datetime.datetime.now()
    for part in doc.part.package.iter_parts():
        if str(part.partname) == "/docProps/app.xml":
            b = part.blob.decode("utf8")
            b = re.sub(r"<Company>.*?</Company>|<Company\s*/>", "<Company>%s</Company>" % esc(COMPANY), b)
            part._blob = b.encode("utf8")
    return doc


def scrub_trinam(path):
    """Thay mọi 'Trí Nam' còn sót trong mọi part XML (document, header/footer, docProps...)."""
    import zipfile

    tmp = path + ".tmp"
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.endswith((".xml", ".rels")):
                s = data.decode("utf8")
                s2 = s.replace("Công ty Cổ phần Tập đoàn Trí Nam", COMPANY).replace("Trí Nam", "Techainer")
                if s2 != s:
                    data = s2.encode("utf8")
            zout.writestr(item, data)
    os.replace(tmp, path)


def pdf_pages(docx_path):
    """Trả về (offset, danh sách text từng trang) bằng soffice + pdftotext."""
    d = tempfile.mkdtemp(prefix="hdchk_")
    subprocess.run(["soffice", "-env:UserInstallation=file://" + os.path.join(tempfile.gettempdir(), "cam_hd_lo"), "--headless", "--convert-to", "pdf", "--outdir", d, docx_path],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    pdf = os.path.join(d, os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")
    out = subprocess.run(["pdftotext", "-layout", pdf, "-"], check=True, capture_output=True).stdout.decode("utf8")
    return [p for p in out.split("\f")], pdf


def locate_pages(docx_path, headings):
    try:
        pages, _ = pdf_pages(docx_path)
    except Exception as ex:  # không có soffice/pdftotext
        print("! bỏ qua bước tính số trang TOC:", ex, file=sys.stderr)
        return {}
    res = {}
    cur = 0
    for lvl, text, bm in headings:
        pat = re.compile(r"^\s*\d+(\.\d+)*\.?\s+" + re.escape(text[:28]), re.M)
        for i in range(cur, len(pages)):
            ms = [m for m in pat.finditer(pages[i])]
            ok = False
            for m in ms:
                line = pages[i][m.start():pages[i].find("\n", m.start())]
                if "....." not in line:
                    ok = True
                    break
            if ok:
                res[bm] = i
                cur = i
                break
    if not res:
        return {}
    first = min(res.values())  # trang PDF của mục 1 = số trang 1
    return {bm: i - first + 1 for bm, i in res.items()}


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    doc = build({})
    headings = list(CTX.headings)
    apply_standard(doc)
    doc.save(OUT)
    scrub_trinam(OUT)
    pages = locate_pages(OUT, headings)
    if pages:
        doc = build(pages)
        apply_standard(doc)
        doc.save(OUT)
        scrub_trinam(OUT)
    print("OK ->", OUT)


if __name__ == "__main__":
    main()
