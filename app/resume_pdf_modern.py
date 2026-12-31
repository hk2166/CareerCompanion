"""Modern resume template: clean sans-serif (Helvetica), indigo accent,
contemporary section headings with a colored rule, ▸ bullets.

No external fonts needed — Helvetica is built into every PDF viewer and is
one of ReportLab's standard 14 fonts.
"""

import io
import re
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor, black
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether,
                                PageTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable)

INDIGO      = HexColor("#4F46E5")
INDIGO_DARK = HexColor("#312E81")
GRAY_DARK   = HexColor("#111827")
GRAY_MED    = HexColor("#6B7280")
GRAY_LIGHT  = HexColor("#F3F4F6")

MARGIN    = 36
BODY_SIZE = 9.5
LEADING   = 13.5
ENTRY_GAP = 5

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def _md(text):
    return _BOLD_RE.sub(r"<b>\1</b>", escape(text or ""))


def _s(name, **kw):
    base = dict(fontName="Helvetica", fontSize=BODY_SIZE, leading=LEADING,
                textColor=GRAY_DARK, spaceBefore=0, spaceAfter=0)
    base.update(kw)
    return ParagraphStyle(f"m_{name}", **base)


NAME_S    = _s("name",    fontName="Helvetica-Bold", fontSize=22, leading=26, textColor=INDIGO_DARK)
CONTACT_S = _s("contact", fontSize=8.5, textColor=GRAY_MED, leading=12)
SECTION_S = _s("section", fontName="Helvetica-Bold", fontSize=8.5,
               textColor=INDIGO, leading=11, spaceBefore=2)
BODY_S    = _s("body")
RIGHT_S   = _s("right",  alignment=TA_RIGHT, textColor=GRAY_MED)
ORG_S     = _s("org",    fontName="Helvetica-Oblique", textColor=GRAY_MED)
BULLET_S  = _s("bullet", leftIndent=14, spaceAfter=1.5)
DETAIL_S  = _s("detail", leftIndent=14, textColor=GRAY_MED)
SUMM_S    = _s("summ",   textColor=GRAY_MED, leading=14)


def _link(label, url):
    if not url:
        return escape(label or "")
    return f'<a href="{escape(url)}" color="#4F46E5">{escape(label or url)}</a>'


def _row(left, right, width, ls=BODY_S, rs=RIGHT_S):
    right_w = max(
        pdfmetrics.stringWidth(re.sub(r"<[^>]+>", "", right or ""),
                               rs.fontName, rs.fontSize) + 4, 28)
    t = Table([[Paragraph(left or "", ls), Paragraph(right or "", rs)]],
              colWidths=[width - right_w, right_w])
    t.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING",  (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ("VALIGN",      (0, 0), (-1, -1), "TOP"),
    ]))
    return t


def _section(title):
    return [
        Spacer(1, 7),
        Paragraph(escape(title.upper()), SECTION_S),
        HRFlowable(width="100%", thickness=1.5, color=INDIGO,
                   spaceAfter=3, spaceBefore=1),
    ]


def _header(data, width):
    parts = []
    if data.get("phone"):
        parts.append(escape(data["phone"]))
    if data.get("email"):
        parts.append(f'<a href="mailto:{escape(data["email"])}" color="#4F46E5">'
                     f'{escape(data["email"])}</a>')
    for lnk in (data.get("links") or []):
        if lnk.get("label"):
            parts.append(_link(lnk["label"], lnk.get("url")))

    sep = '  <font color="#D1D5DB">|</font>  '
    out = [Paragraph(escape(data.get("name") or ""), NAME_S)]
    if parts:
        out.append(Paragraph(sep.join(parts), CONTACT_S))
    out.append(HRFlowable(width="100%", thickness=2, color=INDIGO,
                          spaceBefore=5, spaceAfter=0))
    return out


def _bullets(items):
    return [Paragraph("▸  " + _md(b), BULLET_S)
            for b in items if (b or "").strip()]


def _education(items, width):
    out = []
    for e in items:
        school = escape(e.get("school") or "")
        if e.get("location"):
            school += f", {escape(e['location'])}"
        grade = f"GPA: {escape(e['grade'])}" if e.get("grade") else ""
        block = [
            _row(f"<b>{_md(e.get('degree') or '')}</b>",
                 escape(e.get("dates") or ""), width),
            _row(school, grade, width, ORG_S, RIGHT_S),
            Spacer(1, ENTRY_GAP),
        ]
        out.append(block)
    return out


def _experience(items, width):
    out = []
    for e in items:
        block = [
            _row(f"<b>{escape(e.get('title') or '')}</b>",
                 escape(e.get("dates") or ""), width),
            _row(f"<i>{escape(e.get('org') or '')}</i>",
                 escape(e.get("location") or ""), width, ORG_S, RIGHT_S),
        ]
        block += _bullets(e.get("bullets") or [])
        out.append(block + [Spacer(1, ENTRY_GAP)])
    return out


def _projects(items, width):
    out = []
    for p in items:
        title = f"<b>{escape(p.get('name') or '')}</b>"
        for lnk in (p.get("links") or []):
            if lnk.get("label"):
                title += (f'  <a href="{escape(lnk.get("url",""))}"'
                          f' color="#4F46E5">{escape(lnk["label"])}</a>')
        block = [_row(title, escape(p.get("date") or ""), width)]
        block += _bullets(p.get("bullets") or [])
        out.append(block + [Spacer(1, ENTRY_GAP)])
    return out


def _certifications(items, width):
    out = []
    for c in items:
        left = f"<b>{escape(c.get('title') or '')}</b>"
        if c.get("issuer"):
            left += f" — <i>{escape(c['issuer'])}</i>"
        if c.get("url"):
            left += (f'  <a href="{escape(c["url"])}" color="#4F46E5">↗</a>')
        block = [_row(left, escape(c.get("date") or ""), width)]
        if (c.get("description") or "").strip():
            block.append(Paragraph(_md(c["description"]), BODY_S))
        out.append(block + [Spacer(1, ENTRY_GAP - 1)])
    return out


def _skills(items, width):
    return [[Paragraph(
        f"<b>{escape(s.get('category') or '')}:</b>  {_md(s.get('items'))}",
        BODY_S)]
        for s in items if s.get("category") or s.get("items")]


def _activities(items, width):
    out = []
    for a in items:
        block = [Paragraph("▸  " + _md(a.get("text")), BULLET_S)]
        if (a.get("detail") or "").strip():
            block.append(Paragraph(_md(a["detail"]), DETAIL_S))
        out.append(block)
    return out


SECTIONS = [
    ("education",     "Education",     _education),
    ("experience",    "Experience",    _experience),
    ("projects",      "Projects",      _projects),
    ("certifications","Certifications",_certifications),
    ("skills",        "Skills",        _skills),
    ("activities",    "Activities",    _activities),
]


def render_pdf(resolved):
    """Render *resolved* (output of app.resume.resolve) to PDF bytes."""
    buf = io.BytesIO()
    doc = BaseDocTemplate(
        buf, pagesize=letter,
        leftMargin=MARGIN, rightMargin=MARGIN,
        topMargin=22, bottomMargin=22,
        title=resolved.get("name") or "Resume",
        author=resolved.get("name") or "")
    width = doc.width
    frame = Frame(MARGIN, 22, width, doc.height, id="body",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="main", frames=[frame])])

    story = _header(resolved, width)
    headings = resolved.get("headings") or {}

    if (resolved.get("summary") or "").strip():
        story += _section(headings.get("summary") or "Summary")
        story.append(Paragraph(_md(resolved["summary"]), SUMM_S))

    for key, default_title, build in SECTIONS:
        blocks = build(resolved.get(key) or [], width)
        if blocks:
            title = headings.get(key) or default_title
            story.append(KeepTogether(_section(title) + blocks[0]))
            story += [KeepTogether(b) for b in blocks[1:]]

    doc.build(story)
    return buf.getvalue()
