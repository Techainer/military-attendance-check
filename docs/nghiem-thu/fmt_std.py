"""Chuẩn trình bày "Format tài liệu" (bộ tài liệu nghiệm thu).

Áp dụng như bước hậu xử lý cuối cùng, ngay trước doc.save():

    from fmt_std import apply_standard
    apply_standard(doc)

Chuẩn:
  - Lề: trên 2,5 cm; dưới 2 cm; trái 3,5 cm; phải 1,5 cm.
  - Times New Roman 14 toàn văn bản (đặt cả docDefaults, style Normal, và
    rFonts trên từng run để không rơi về font theme).
  - Đoạn văn: trước 3pt, sau 3pt, giãn dòng Multiple 1,15, căn đều hai bên,
    thụt đầu dòng 1 tab (1,27 cm), các dòng sau sát lề.
  - Ngoại lệ không thụt/không căn đều: heading, mục lục (TOC), ô bảng,
    đoạn chứa ảnh, chú thích (Caption), khối mã, đoạn căn giữa/phải sẵn.
  - Bảng: Times New Roman 12 (khối mã giữ Consolas, tối thiểu 11pt).
"""
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

FONT = "Times New Roman"
BODY_SZ = 28        # half-points = 14pt
TABLE_SZ = 24       # 12pt (theo bảng mẫu trong template của khách)
CODE_MIN_SZ = 22    # 11pt
CODE_FONTS = {"Consolas", "Courier New", "Courier", "Menlo", "Monaco", "DejaVu Sans Mono"}
FIRST_LINE = 720    # twips = 1,27 cm

W = qn


def _get(parent, tag, first=False):
    el = parent.find(W(tag))
    if el is None:
        el = OxmlElement(tag)
        if first:
            parent.insert(0, el)
        else:
            parent.append(el)
    return el


def _set_rfonts(rpr, font=FONT):
    rf = rpr.find(W("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.insert(0, rf)
    for k in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
        if rf.get(W(k)) is not None:
            del rf.attrib[W(k)]
    for k in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(W(k), font)


def _set_sz(rpr, half_points):
    for tag in ("w:sz", "w:szCs"):
        el = rpr.find(W(tag))
        if el is None:
            el = OxmlElement(tag)
            rpr.append(el)
        el.set(W("w:val"), str(half_points))


def _run_font(r):
    rpr = r.find(W("w:rPr"))
    if rpr is None:
        return None, None
    rf = rpr.find(W("w:rFonts"))
    sz = rpr.find(W("w:sz"))
    return (rf.get(W("w:ascii")) if rf is not None else None,
            int(sz.get(W("w:val"))) if sz is not None else None)


def _style_id(p):
    ppr = p.find(W("w:pPr"))
    if ppr is None:
        return ""
    ps = ppr.find(W("w:pStyle"))
    return ps.get(W("w:val")) if ps is not None else ""


def _is_heading_style(sid, doc):
    s = (sid or "").lower()
    if s.startswith("heading") or s.startswith("toc") or s in ("title", "subtitle", "caption") \
            or s.startswith("muc") or s.startswith("tieude"):
        return True
    try:
        st = doc.styles.get_by_id(sid) if sid else None
        if st is not None and st.name and (st.name.lower().startswith("heading")
                                           or st.name.lower().startswith("toc")
                                           or st.name.lower() == "caption"):
            return True
        # style có outlineLvl -> là heading
        if st is not None:
            ppr = st.element.find(W("w:pPr"))
            if ppr is not None and ppr.find(W("w:outlineLvl")) is not None:
                return True
    except Exception:
        pass
    return False


def _defaults(doc):
    styles = doc.styles.element
    dd = _get(styles, "w:docDefaults", first=True)
    rprd = _get(dd, "w:rPrDefault")
    rpr = _get(rprd, "w:rPr")
    _set_rfonts(rpr)
    _set_sz(rpr, BODY_SZ)
    pprd = _get(dd, "w:pPrDefault")
    ppr = _get(pprd, "w:pPr")
    sp = _get(ppr, "w:spacing")
    sp.set(W("w:before"), "60")
    sp.set(W("w:after"), "60")
    sp.set(W("w:line"), "276")
    sp.set(W("w:lineRule"), "auto")

    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(14)
    _set_rfonts(normal.element.get_or_add_rPr())
    pf = normal.paragraph_format
    pf.space_before = Pt(3)
    pf.space_after = Pt(3)
    pf.line_spacing = 1.15
    # mọi style còn lại: ép font TNR (giữ cỡ chữ riêng của heading/TOC)
    for st in doc.styles:
        try:
            el = st.element
        except Exception:
            continue
        rpr = el.find(W("w:rPr"))
        if rpr is None:
            continue
        rf = rpr.find(W("w:rFonts"))
        if rf is not None and rf.get(W("w:ascii")) in CODE_FONTS:
            continue
        _set_rfonts(rpr)
        sid = (st.style_id or "").lower() if hasattr(st, "style_id") else ""
        if sid.startswith("toc") and rpr.find(W("w:sz")) is not None:
            _set_sz(rpr, BODY_SZ)


def _margins(doc):
    for s in doc.sections:
        s.top_margin = Cm(2.5)
        s.bottom_margin = Cm(2)
        s.left_margin = Cm(3.5)
        s.right_margin = Cm(1.5)


def _fix_runs(container, in_table):
    for r in container.iter(W("w:r")):
        font, sz = _run_font(r)
        rpr = r.find(W("w:rPr"))
        if rpr is None:
            rpr = OxmlElement("w:rPr")
            r.insert(0, rpr)
        if font in CODE_FONTS:
            if sz is not None and sz < CODE_MIN_SZ:
                _set_sz(rpr, CODE_MIN_SZ)
            continue
        _set_rfonts(rpr)
        if in_table:
            if sz != TABLE_SZ:
                _set_sz(rpr, TABLE_SZ)
        elif sz is not None and sz < BODY_SZ:
            # thân bài nhỏ hơn 14pt -> 14pt (chuẩn: toàn văn bản cỡ 14)
            _set_sz(rpr, BODY_SZ)


def _is_code_para(p):
    for r in p.iter(W("w:r")):
        f, _ = _run_font(r)
        if f in CODE_FONTS:
            return True
    return False


def _fix_paragraph(p, doc):
    sid = _style_id(p)
    ppr = p.find(W("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        p.insert(0, ppr)
    has_text = any((t.text or "").strip() for t in p.iter(W("w:t")))
    has_img = p.find(".//" + W("w:drawing")) is not None or p.find(".//" + W("w:pict")) is not None
    heading = _is_heading_style(sid, doc) or ppr.find(W("w:outlineLvl")) is not None
    in_sdt = any(a.tag == W("w:sdt") for a in p.iterancestors())
    numbered = ppr.find(W("w:numPr")) is not None
    jc = ppr.find(W("w:jc"))
    jcv = jc.get(W("w:val")) if jc is not None else None

    # khoảng cách 3/3pt, 1.15 cho mọi đoạn trừ heading/TOC (giữ của template)
    if not heading and not in_sdt:
        sp = ppr.find(W("w:spacing"))
        if sp is None:
            sp = OxmlElement("w:spacing")
            ppr.append(sp)
        sp.set(W("w:before"), "60")
        sp.set(W("w:after"), "60")
        sp.set(W("w:line"), "276")
        sp.set(W("w:lineRule"), "auto")

    if heading or in_sdt or has_img or not has_text or _is_code_para(p):
        return
    if jcv in ("center", "right", "end"):
        return
    # thân bài: căn đều + thụt dòng đầu 1 tab
    if jc is None:
        jc = OxmlElement("w:jc")
        ppr.append(jc)
    jc.set(W("w:val"), "both")
    if not numbered:
        ind = ppr.find(W("w:ind"))
        if ind is None:
            ind = OxmlElement("w:ind")
            ppr.append(ind)
        for k in ("w:hanging", "w:hangingChars", "w:firstLineChars"):
            if ind.get(W(k)) is not None:
                del ind.attrib[W(k)]
        ind.set(W("w:firstLine"), str(FIRST_LINE))
        if ind.get(W("w:left")) is None and ind.get(W("w:start")) is None:
            ind.set(W("w:left"), "0")


def staticize_heading(p, label):
    """Ghi số mục thẳng vào tiêu đề (chuỗi `label` + dấu cách) và tắt auto-numbering."""
    ppr = p.find(W("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        p.insert(0, ppr)
    old = ppr.find(W("w:numPr"))
    if old is not None:
        ppr.remove(old)
    num = OxmlElement("w:numPr")
    il = OxmlElement("w:ilvl"); il.set(W("w:val"), "0")
    ni = OxmlElement("w:numId"); ni.set(W("w:val"), "0")
    num.append(il); num.append(ni)
    # numPr phải đứng sau pStyle/keepNext/pageBreakBefore... đặt đúng thứ tự schema
    order = ["pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl"]
    pos = 0
    for i, ch in enumerate(list(ppr)):
        if ch.tag.split("}")[1] in order:
            pos = i + 1
    ppr.insert(pos, num)
    ind = ppr.find(W("w:ind"))
    if ind is None:
        ind = OxmlElement("w:ind")
        sp = ppr.find(W("w:spacing"))
        jc = ppr.find(W("w:jc"))
        anchor = jc if jc is not None else None
        if anchor is not None:
            anchor.addprevious(ind)
        else:
            ppr.append(ind)
    for k in list(ind.attrib):
        del ind.attrib[k]
    ind.set(W("w:left"), "0")
    ind.set(W("w:firstLine"), "0")
    r0 = p.find(W("w:r"))
    nr = OxmlElement("w:r")
    if r0 is not None and r0.find(W("w:rPr")) is not None:
        import copy
        nr.append(copy.deepcopy(r0.find(W("w:rPr"))))
    t = OxmlElement("w:t")
    t.text = label + " "
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    nr.append(t)
    if r0 is not None:
        r0.addprevious(nr)
    else:
        p.append(nr)


def _widen_stt(tbl, cols, minw=800):
    """Cột STT/TT hẹp quá (chữ 12pt) bị xuống dòng -> nới ra, bù từ cột rộng nhất."""
    tr = tbl.find(W("w:tr"))
    if tr is None or not cols:
        return
    tc = tr.find(W("w:tc"))
    txt = "".join(t.text or "" for t in tc.iter(W("w:t"))).strip().upper() if tc is not None else ""
    if txt not in ("STT", "TT") or tc.find(".//" + W("w:gridSpan")) is not None:
        return
    w0 = int(cols[0].get(W("w:w")))
    if w0 >= minw:
        return
    wid = max(range(1, len(cols)), key=lambda i: int(cols[i].get(W("w:w")))) if len(cols) > 1 else None
    if wid is None:
        return
    d = minw - w0
    cols[0].set(W("w:w"), str(minw))
    cols[wid].set(W("w:w"), str(int(cols[wid].get(W("w:w"))) - d))
    for row in tbl.findall(W("w:tr")):
        tcs = row.findall(W("w:tc"))
        if len(tcs) == len(cols):
            for idx, delta in ((0, d), (wid, -d)):
                tw = tcs[idx].find(W("w:tcPr") + "/" + W("w:tcW"))
                if tw is not None and tw.get(W("w:type")) == "dxa":
                    tw.set(W("w:w"), str(int(tw.get(W("w:w"))) + delta))


def _fit_tables(doc):
    """Co các bảng rộng hơn vùng chữ (sau khi đổi lề) cho vừa khổ trang."""
    body = doc.element.body
    pending = []

    def text_width(sp):
        pg = sp.find(W("w:pgSz"))
        mar = sp.find(W("w:pgMar"))
        return int(pg.get(W("w:w"))) - int(mar.get(W("w:left"))) - int(mar.get(W("w:right")))

    def flush(sp):
        if sp is None:
            return
        tw = text_width(sp)
        for tbl in pending:
            grid = tbl.find(W("w:tblGrid"))
            if grid is None:
                continue
            cols = grid.findall(W("w:gridCol"))
            tot = sum(int(c.get(W("w:w"))) for c in cols)
            if tot <= tw:
                _widen_stt(tbl, cols)
                continue
            k = tw / tot
            for c in cols:
                c.set(W("w:w"), str(int(int(c.get(W("w:w"))) * k)))
            for tc in tbl.iter(W("w:tcW")):
                if tc.get(W("w:type")) == "dxa":
                    tc.set(W("w:w"), str(int(int(tc.get(W("w:w"))) * k)))
            tw_el = tbl.find(W("w:tblPr") + "/" + W("w:tblW"))
            if tw_el is not None and tw_el.get(W("w:type")) == "dxa":
                tw_el.set(W("w:w"), str(tw))
            _widen_stt(tbl, cols)
            ti = tbl.find(W("w:tblPr") + "/" + W("w:tblInd"))
            if ti is not None:
                tbl.find(W("w:tblPr")).remove(ti)
        pending.clear()

    for ch in body.iterchildren():
        if ch.tag == W("w:tbl"):
            pending.append(ch)
        elif ch.tag == W("w:p"):
            sp = ch.find(W("w:pPr") + "/" + W("w:sectPr"))
            if sp is not None:
                flush(sp)
        elif ch.tag == W("w:sectPr"):
            flush(ch)


def apply_standard(doc):
    _margins(doc)
    _fit_tables(doc)
    _defaults(doc)
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == W("w:tbl"):
            _fix_runs(child, in_table=True)
            for p in child.iter(W("w:p")):
                ppr = p.find(W("w:pPr"))
                if ppr is None:
                    ppr = OxmlElement("w:pPr")
                    p.insert(0, ppr)
                sp = ppr.find(W("w:spacing"))
                if sp is None:
                    sp = OxmlElement("w:spacing")
                    ppr.append(sp)
                sp.set(W("w:before"), "0")
                sp.set(W("w:after"), "0")
                sp.set(W("w:line"), "240")
                sp.set(W("w:lineRule"), "auto")
                ind = ppr.find(W("w:ind"))
                if ind is not None and ind.get(W("w:firstLine")) is not None:
                    ind.set(W("w:firstLine"), "0")
        elif child.tag == W("w:p"):
            _fix_runs(child, in_table=False)
            _fix_paragraph(child, doc)
        elif child.tag == W("w:sdt"):
            _fix_runs(child, in_table=False)
    # header/footer cũng TNR
    for s in doc.sections:
        for hf in (s.header, s.footer, s.first_page_header, s.first_page_footer):
            try:
                _fix_runs(hf._element, in_table=False)
            except Exception:
                pass
    return doc
