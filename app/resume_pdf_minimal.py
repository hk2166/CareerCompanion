"""Minimal resume template: generous margins, lots of whitespace, hairline
rules, subdued gray section labels.  Swiss/Nordic typographic aesthetic.
Everything in Helvetica; color is used only for hyperlinks.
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

DARK  = HexColor("#1A1A1A")
GRAY  = HexColor("#6B7280")
LGRAY = HexColor("#D1D5DB")
LINK  = HexColor("#374151")

MARGIN    = 54
BODY_SIZE = 10
LEADING   = 15
ENTRY_GAP = 8

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def _md(text):
    return _BOLD_RE.sub(r"<b>\1</b>", escape(text or ""))


def _s(name, **kw):
    base = dict(fontName="Helvetica", fontSize=BODY_SIZE, leading=LEADING,
                textColor=DARK, spaceBefore=0, spaceAfter=0)
    base.update(kw)
    return ParagraphStyle(f"mi_{name}", **base)


NAME_S    = _s("name",    fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=DARK)
CONTACT_S = _s("contact", fontSize=9, textColor=GRAY, leading=13)
SECTION_S = _s("section", fontName="Helvetica-Bold", fontSize=7.5,
               textColor=GRAY, leading=10, spaceBefore=2)
BODY_S    = _s("body")
RIGHT_S   = _s("right",  alignment=TA_RIGHT, textColor=GRAY)
ORG_S     = _s("org",    fontName="Helvetica-Oblique", textColor=GRAY)
BULLET_S  = _s("bullet", leftIndent=18, spaceAfter=2)
DETAIL_S  = _s("detail", leftIndent=18, textColor=GRAY)
SUMM_S    = _s("summ",   textColor=GRAY, leading=15.5)


def _link(label, url):
    if not url:
        return escape(label or "")
    return (f'<a href="{escape(url)}" color="#374151">'
            f'{escape(label or url)}</a>')


def _row(left, right, width, ls=BODY_S, rs=RIGHT_S):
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


def _section(title):
    return [
        Spacer(1, 14),
        Paragraph(escape(title.upper()), SECTION_S),
        HRFlowable(width="100%", thickness=0.5, color=LGRAY,
                   spaceAfter=6, spaceBefore=2),
    ]


def _header(data, width):
    parts = []
    if data.get("phone"):
        parts.append(escape(data["phone"]))
    if data.get("email"):
        parts.append(f'<a href="mailto:{escape(data["email"])}" color="#374151">'
                     f'{escape(data["email"])}</a>')
    for lnk in (data.get("links") or []):
        if lnk.get("label"):
            parts.append(_link(lnk["label"], lnk.get("url")))

    sep = "  ·  "
    out = [
        Spacer(1, 6),
        Paragraph(escape(data.get("name") or ""), NAME_S),
        Spacer(1, 4),
    ]
    if parts:
        out.append(Paragraph(sep.join(parts), CONTACT_S))
    out += [
        Spacer(1, 10),
        HRFlowable(width="100%", thickness=0.5, color=LGRAY, spaceAfter=0),
    ]
    return out


def _bullets(items):
    return [Paragraph("–  " + _md(b), BULLET_S)
            for b in items if (b or "").strip()]


def _education(items, width):
    out = []
    for e in items:
        school = escape(e.get("school") or "")
        if e.get("location"):
            school += f", {escape(e['location'])}"
        grade = f"GPA: {escape(e['grade'])}" if e.get("grade") else ""
        out.append([
            _row(f"<b>{_md(e.get('degree') or '')}</b>",
                 escape(e.get("dates") or ""), width),
            _row(school, grade, width, ORG_S, RIGHT_S),
            Spacer(1, ENTRY_GAP),
        ])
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
                          f' color="#374151">{escape(lnk["label"])}</a>')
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
            left += (f'  <a href="{escape(c["url"])}" color="#374151">↗</a>')
        block = [_row(left, escape(c.get("date") or ""), width)]
        if (c.get("description") or "").strip():
            block.append(Paragraph(_md(c["description"]), BODY_S))
        out.append(block + [Spacer(1, ENTRY_GAP - 2)])
    return out


def _skills(items, width):
    return [[Paragraph(
        f"<b>{escape(s.get('category') or '')}:</b>  {_md(s.get('items'))}",
        BODY_S)]
        for s in items if s.get("category") or s.get("items")]


def _activities(items, width):
    out = []
    for a in items:
        block = [Paragraph("–  " + _md(a.get("text")), BULLET_S)]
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
    buf = io.BytesIO()
    doc = BaseDocTemplate(
        buf, pagesize=letter,
        leftMargin=MARGIN, rightMargin=MARGIN,
        topMargin=28, bottomMargin=28,
        title=resolved.get("name") or "Resume",
        author=resolved.get("name") or "")
    width = doc.width
    frame = Frame(MARGIN, 28, width, doc.height, id="body",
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
