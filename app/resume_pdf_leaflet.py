"""Leaflet resume template: narrow dark-indigo sidebar (contact + skills) on
the left, clean white main column on the right.

Page 1 uses two frames.  Overflow pages use a full-width single frame so
long resumes don't push content into the sidebar area.
"""

import io
import re
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.platypus import (BaseDocTemplate, Frame, FrameBreak,
                                KeepTogether, PageTemplate, Paragraph,
                                Spacer, Table, TableStyle, HRFlowable)

PAGE_W, PAGE_H = letter

SIDEBAR_W   = 164
SIDEBAR_PAD = 15        # horizontal padding inside sidebar
MAIN_L_PAD  = 20        # space between sidebar edge and main content
RIGHT_M     = 28
BOTTOM_M    = 22
TOP_M       = 0

# Sidebar palette
SB_BG      = HexColor("#1E1B4B")
SB_WHITE   = HexColor("#EDE9FE")
SB_ACCENT  = HexColor("#A78BFA")
SB_MUTED   = HexColor("#7C3AED")
SB_RULE    = HexColor("#3730A3")

# Main palette
MN_ACCENT  = HexColor("#4F46E5")
MN_DARK    = HexColor("#111827")
MN_GRAY    = HexColor("#6B7280")

BODY_SZ    = 9
LEADING    = 12.5

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def _md(text):
    return _BOLD_RE.sub(r"<b>\1</b>", escape(text or ""))


def _sb(name, **kw):
    base = dict(fontName="Helvetica", fontSize=BODY_SZ - 0.5, leading=LEADING,
                textColor=SB_WHITE, spaceBefore=0, spaceAfter=0)
    base.update(kw)
    return ParagraphStyle(f"lf_sb_{name}", **base)


def _mn(name, **kw):
    base = dict(fontName="Helvetica", fontSize=BODY_SZ, leading=LEADING + 0.5,
                textColor=MN_DARK, spaceBefore=0, spaceAfter=0)
    base.update(kw)
    return ParagraphStyle(f"lf_mn_{name}", **base)


# Sidebar styles
SB_NAME   = _sb("name",  fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=white)
SB_LABEL  = _sb("label", fontName="Helvetica-Bold", fontSize=7.5,
                textColor=SB_ACCENT, leading=10, spaceBefore=8)
SB_BODY   = _sb("body",  leading=12)
SB_CATEG  = _sb("categ", fontName="Helvetica-Bold", textColor=SB_WHITE)

# Main styles
MN_SECTION = _mn("section", fontName="Helvetica-Bold", fontSize=8.5,
                 textColor=MN_ACCENT, leading=11, spaceBefore=2)
MN_BODY    = _mn("body")
MN_ORG     = _mn("org",   fontName="Helvetica-Oblique", textColor=MN_GRAY)
MN_RIGHT   = _mn("right", alignment=TA_RIGHT, textColor=MN_GRAY)
MN_BULLET  = _mn("bullet", leftIndent=14, spaceAfter=1.5)
MN_SUMM    = _mn("summ",  textColor=MN_GRAY, leading=13.5)
MN_DETAIL  = _mn("detail", leftIndent=14, textColor=MN_GRAY)


def _mn_row(left, right, width, ls=MN_BODY, rs=MN_RIGHT):
    rw = max(pdfmetrics.stringWidth(re.sub(r"<[^>]+>", "", right or ""),
                                    rs.fontName, rs.fontSize) + 4, 28)
    t = Table([[Paragraph(left or "", ls), Paragraph(right or "", rs)]],
              colWidths=[width - rw, rw])
    t.setStyle(TableStyle([
        ("LEFTPADDING",   (0, 0), (-1, -1), 0), ("RIGHTPADDING",  (0, 0), (-1, -1), 0),
        ("TOPPADDING",    (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ("VALIGN",        (0, 0), (-1, -1), "TOP"),
    ]))
    return t


def _mn_section(title):
    return [
        Spacer(1, 7),
        Paragraph(escape(title.upper()), MN_SECTION),
        HRFlowable(width="100%", thickness=1.3, color=MN_ACCENT,
                   spaceAfter=3, spaceBefore=1),
    ]


def _mn_bullets(items):
    return [Paragraph("▸  " + _md(b), MN_BULLET)
            for b in items if (b or "").strip()]


def _build_sidebar(data):
    story = [
        Spacer(1, 20),
        Paragraph(escape(data.get("name") or ""), SB_NAME),
        Spacer(1, 6),
        HRFlowable(width="100%", thickness=1, color=SB_RULE, spaceAfter=6),
        Paragraph("CONTACT", SB_LABEL),
        Spacer(1, 3),
    ]
    if data.get("phone"):
        story.append(Paragraph(escape(data["phone"]), SB_BODY))
    if data.get("email"):
        story.append(Paragraph(
            f'<a href="mailto:{escape(data["email"])}" color="#A78BFA">'
            f'{escape(data["email"])}</a>', SB_BODY))
    for lnk in (data.get("links") or []):
        if lnk.get("label"):
            story.append(Paragraph(
                f'<a href="{escape(lnk.get("url",""))}" color="#A78BFA">'
                f'{escape(lnk["label"])}</a>', SB_BODY))

    skills = data.get("skills") or []
    if skills:
        story += [
            HRFlowable(width="100%", thickness=0.5, color=SB_RULE,
                       spaceBefore=8, spaceAfter=0),
            Paragraph("SKILLS", SB_LABEL),
            Spacer(1, 3),
        ]
        for s in skills:
            if s.get("category"):
                story.append(Paragraph(escape(s["category"]), SB_CATEG))
            if s.get("items"):
                cleaned = re.sub(r"\*\*(.+?)\*\*", r"\1", s["items"] or "")
                story.append(Paragraph(escape(cleaned), SB_BODY))
            story.append(Spacer(1, 4))

    return story


def _build_main(data, width):
    headings = data.get("headings") or {}
    story = [Spacer(1, 20)]

    if (data.get("summary") or "").strip():
        story += _mn_section(headings.get("summary") or "Summary")
        story.append(Paragraph(_md(data["summary"]), MN_SUMM))

    for key, default_title in [
        ("experience",    "Experience"),
        ("projects",      "Projects"),
        ("education",     "Education"),
        ("certifications","Certifications"),
        ("activities",    "Activities"),
    ]:
        items = data.get(key) or []
        if not items:
            continue
        title = headings.get(key) or default_title
        blocks = []

        if key == "experience":
            for e in items:
                block = [
                    _mn_row(f"<b>{escape(e.get('title') or '')}</b>",
                            escape(e.get("dates") or ""), width),
                    _mn_row(f"<i>{escape(e.get('org') or '')}</i>",
                            escape(e.get("location") or ""), width, MN_ORG, MN_RIGHT),
                ]
                block += _mn_bullets(e.get("bullets") or [])
                blocks.append(block + [Spacer(1, 5)])

        elif key == "projects":
            for p in items:
                t = f"<b>{escape(p.get('name') or '')}</b>"
                for lnk in (p.get("links") or []):
                    if lnk.get("label"):
                        t += (f'  <a href="{escape(lnk.get("url",""))}"'
                              f' color="#4F46E5">{escape(lnk["label"])}</a>')
                block = [_mn_row(t, escape(p.get("date") or ""), width)]
                block += _mn_bullets(p.get("bullets") or [])
                blocks.append(block + [Spacer(1, 5)])

        elif key == "education":
            for e in items:
                school = escape(e.get("school") or "")
                if e.get("location"):
                    school += f", {escape(e['location'])}"
                grade = f"GPA: {escape(e['grade'])}" if e.get("grade") else ""
                blocks.append([
                    _mn_row(f"<b>{_md(e.get('degree') or '')}</b>",
                            escape(e.get("dates") or ""), width),
                    _mn_row(school, grade, width, MN_ORG, MN_RIGHT),
                    Spacer(1, 5),
                ])

        elif key == "certifications":
            for c in items:
                left = f"<b>{escape(c.get('title') or '')}</b>"
                if c.get("issuer"):
                    left += f" — <i>{escape(c['issuer'])}</i>"
                block = [_mn_row(left, escape(c.get("date") or ""), width)]
                if (c.get("description") or "").strip():
                    block.append(Paragraph(_md(c["description"]), MN_BODY))
                blocks.append(block + [Spacer(1, 4)])

        elif key == "activities":
            for a in items:
                block = [Paragraph("▸  " + _md(a.get("text")), MN_BULLET)]
                if (a.get("detail") or "").strip():
                    block.append(Paragraph(_md(a["detail"]), MN_DETAIL))
                blocks.append(block)

        if blocks:
            story.append(KeepTogether(_mn_section(title) + blocks[0]))
            story += [KeepTogether(b) for b in blocks[1:]]

    return story


def _draw_sidebar_bg(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(SB_BG)
    canvas.rect(0, 0, SIDEBAR_W, PAGE_H, fill=1, stroke=0)
    canvas.restoreState()


def render_pdf(resolved):
    buf = io.BytesIO()
    doc = BaseDocTemplate(
        buf, pagesize=letter,
        leftMargin=0, rightMargin=0, topMargin=0, bottomMargin=0,
        title=resolved.get("name") or "Resume",
        author=resolved.get("name") or "")

    sb_inner = SIDEBAR_W - 2 * SIDEBAR_PAD
    mn_inner = PAGE_W - SIDEBAR_W - MAIN_L_PAD - RIGHT_M

    sb_frame = Frame(SIDEBAR_PAD, BOTTOM_M, sb_inner, PAGE_H - 2 * BOTTOM_M,
                     id="sidebar",
                     leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    mn_frame = Frame(SIDEBAR_W + MAIN_L_PAD, BOTTOM_M, mn_inner, PAGE_H - 2 * BOTTOM_M,
                     id="main_p1",
                     leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    # Page 2+: full-width, no sidebar
    p2_lm = 36
    mn_p2 = Frame(p2_lm, BOTTOM_M, PAGE_W - 2 * p2_lm, PAGE_H - 2 * BOTTOM_M,
                  id="main_p2",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    doc.addPageTemplates([
        PageTemplate(id="first", frames=[sb_frame, mn_frame],
                     onPage=_draw_sidebar_bg,
                     autoNextPageTemplate="rest"),
        PageTemplate(id="rest",  frames=[mn_p2]),
    ])

    story = (_build_sidebar(resolved)
             + [FrameBreak()]
             + _build_main(resolved, mn_inner))
    doc.build(story)
    return buf.getvalue()
