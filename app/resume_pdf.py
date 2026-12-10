"""Renders the structured resume (app/resume.py) to a PDF that reproduces the
original LaTeX template in profile/: Computer Modern type, bold
uppercase section headings over a hairline rule, bold title / right-aligned
date rows, italic locations, boxed hyperlinks.

Pure Python (reportlab) on purpose -- Render has no TeX install, and the same
bytes serve the live editor preview and the email attachment, so what you see
in the dashboard is exactly what a recruiter receives.
"""

import io
import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor, black
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (BaseDocTemplate, Flowable, Frame, KeepTogether,
                                PageTemplate, Paragraph, Spacer, Table,
                                TableStyle)

from app import config

FONT_DIR = Path(__file__).resolve().parent / "resume_fonts"
LOGO_FILE = config.PROFILE_DIR / "logos.png"  # the owner's

MARGIN = 24.5
BODY_SIZE = 9
LEADING = 10.4
TOP_MARGIN = 19
LINK_BLUE = HexColor("#0000EE")
DOT = "\u2022"  # CMU has no U+25CF; the template's bullets are this dot
LOGO_W = 106


def _register_fonts():
    if "CMU" in pdfmetrics.getRegisteredFontNames():
        return
    faces = {"CMU": "500-roman", "CMU-Bold": "700-roman",
             "CMU-Italic": "500-italic", "CMU-BoldItalic": "700-italic"}
    for name, face in faces.items():
        pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / f"cmu-serif-{face}.ttf")))
    pdfmetrics.registerFontFamily("CMU", normal="CMU", bold="CMU-Bold",
                                  italic="CMU-Italic", boldItalic="CMU-BoldItalic")


def _style(name, **kw):
    base = dict(fontName="CMU", fontSize=BODY_SIZE, leading=LEADING,
                textColor=black, spaceBefore=0, spaceAfter=0)
    base.update(kw)
    return ParagraphStyle(name, **base)


BODY = _style("body")
RIGHT = _style("right", alignment=TA_RIGHT)
NAME = _style("name", fontName="CMU-Bold", fontSize=13.5, leading=16)
HEADING = _style("heading", fontName="CMU-Bold", fontSize=BODY_SIZE + 0.3,
                 leading=11)
# LaTeX itemize puts extra space between items but not between wrapped lines.
BULLET = _style("bullet", leftIndent=22, bulletIndent=13, bulletFontSize=11,
                bulletFontName="CMU-Bold", spaceAfter=1.8)
ENTRY_GAP = 2.5
INDENTED = _style("indented", leftIndent=22)
FIRST_INDENT = _style("first_indent", firstLineIndent=15)


# ── Inline markup ─────────────────────────────────────────────────────────

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def md(text):
    """Escape user text for reportlab's mini-XML and turn **x** into bold.
    Only bold is supported -- it's the only emphasis the template uses."""
    return _BOLD_RE.sub(r"<b>\1</b>", escape(text or ""))


def link(label, url):
    if not url:
        return escape(label or "")
    return (f'<a href="{escape(url, {chr(34): "&quot;"})}" color="#0000EE">'
            f"{escape(label or url)}</a>")


class _BoxedLinkCanvas(Canvas):
    """hyperref draws a thin box around every link; reportlab draws none.
    Stroke the box into the page content (rather than as an annotation
    border) so it shows the same in every viewer, browsers included."""

    def linkURL(self, url, rect, relative=0, thickness=0, color=None, **kw):
        super().linkURL(url, rect, relative=relative, thickness=0, **kw)
        x1, y1, x2, y2 = rect
        self.saveState()
        self.setLineWidth(0.5)
        self.setStrokeColor(black)
        lo, hi = min(y1, y2), max(y1, y2)
        self.rect(min(x1, x2) - 0.5, lo + 0.3, abs(x2 - x1) + 1,
                  (hi - lo) - 1.8, stroke=1, fill=0)
        self.restoreState()


class _Rule(Flowable):
    def __init__(self, width=0.5):
        super().__init__()
        self.line_width = width

    def wrap(self, avail_w, avail_h):
        self.width = avail_w
        return avail_w, 1.5

    def draw(self):
        self.canv.setLineWidth(self.line_width)
        self.canv.line(0, 1.2, self.width, 1.2)


def _row(left, right, width, left_style=BODY, right_style=RIGHT):
    """One line with text flush left and flush right (title ... date)."""
    right_w = max(pdfmetrics.stringWidth(re.sub(r"<[^>]+>", "", right or ""),
                                         right_style.fontName,
                                         right_style.fontSize) + 4, 30)
    t = Table([[Paragraph(left or "", left_style),
                Paragraph(right or "", right_style)]],
              colWidths=[width - right_w, right_w])
    t.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return t


def _heading(title):
    return [Spacer(1, 3), Paragraph(escape(title.upper()), HEADING), _Rule(),
            Spacer(1, 1)]


def _bullets(items):
    return [Paragraph(md(b), BULLET, bulletText=DOT)
            for b in items if (b or "").strip()]


# ── Sections ──────────────────────────────────────────────────────────────
# Each builder returns a list of blocks (lists of flowables); render_pdf wraps
# every block in a single KeepTogether. Builders must not wrap blocks
# themselves: KeepTogether reports a huge height to force a split, so one
# nested inside another never fits and pushes every section to a new page.

def _header(data, width):
    contact = []
    if data.get("phone"):
        contact.append(f"<b>Phone:</b> {escape(data['phone'])}")
    if data.get("email"):
        contact.append(f"<b>Email:</b> {escape(data['email'])}")
    links = f" {DOT} ".join(link(l.get("label"), l.get("url"))
                            for l in data.get("links") or [] if l.get("label"))
    out = [Spacer(1, 12), Paragraph(escape(data.get("name") or ""), NAME)]
    out += [Paragraph(c, BODY) for c in contact]
    if links:
        out.append(Paragraph(links, BODY))
    return out


def _draw_logo(canvas, doc):
    """University logos, top-right of the first page as in the template."""
    from app import tenant
    logo = LOGO_FILE if tenant.is_owner() else tenant.profile_dir() / LOGO_FILE.name
    if not logo.exists():
        return
    h = LOGO_W * 68 / 364
    w, page_h = doc.pagesize
    canvas.drawImage(str(logo), w - MARGIN - LOGO_W, page_h - 20 - h,
                     width=LOGO_W, height=h, mask="auto")


def _education(items, width):
    out = []
    for e in items:
        degree = md(e.get("degree"))
        school = escape(e.get("school") or "")
        if e.get("location"):
            school += f", {escape(e['location'])}"
        grade = f"Grade: {escape(e['grade'])}" if e.get("grade") else ""
        out.append([_row(degree, escape(e.get("dates") or ""), width),
                    _row(school, grade, width),
                    Spacer(1, ENTRY_GAP)])
    return out


def _experience(items, width):
    out = []
    for e in items:
        block = [
            _row(f"<b>{escape(e.get('title') or '')}</b>",
                 escape(e.get("dates") or ""), width),
            _row(escape(e.get("org") or ""),
                 f"<i>{escape(e.get('location') or '')}</i>", width),
        ]
        block += _bullets(e.get("bullets") or [])
        out.append(block + [Spacer(1, ENTRY_GAP)])
    return out


def _projects(items, width):
    out = []
    for p in items:
        title = f"<b>{escape(p.get('name') or '')}</b>"
        for l in p.get("links") or []:
            if l.get("label"):
                title += f" ( {link(l['label'], l.get('url'))})"
        block = [_row(title, escape(p.get("date") or ""), width)]
        block += _bullets(p.get("bullets") or [])
        out.append(block + [Spacer(1, ENTRY_GAP)])
    return out


def _certifications(items, width):
    out = []
    for c in items:
        left = f"<b>{escape(c.get('title') or '')}</b>"
        if c.get("issuer"):
            left += f" {escape(c['issuer'])}"
        if c.get("url"):
            left += f" ( {link('Link', c['url'])})"
        block = [_row(left, escape(c.get("date") or ""), width)]
        if (c.get("description") or "").strip():
            block.append(Paragraph(md(c["description"]), FIRST_INDENT))
        out.append(block)
    return out


def _skills(items, width):
    return [[Paragraph(f"<b>{escape(s.get('category') or '')}:</b> "
                       f"{md(s.get('items'))}", BODY)]
            for s in items if (s.get("category") or s.get("items"))]


def _activities(items, width):
    out = []
    for a in items:
        block = [Paragraph(md(a.get("text")), BULLET, bulletText=DOT)]
        if (a.get("detail") or "").strip():
            block.append(Paragraph(md(a["detail"]), INDENTED))
        out.append(block)
    return out


SECTIONS = [
    # (data key, heading, builder)
    ("education", "Education", _education),
    ("experience", "Internships", _experience),
    ("projects", "Projects", _projects),
    ("certifications", "Certifications", _certifications),
    ("skills", "Skills", _skills),
    ("activities", "Extra-Curricular Activities", _activities),
]


def render_pdf(resolved):
    """resolved: the output of app.resume.resolve(data, track) -- a flat
    resume with only the chosen items, in order. Returns PDF bytes."""
    _register_fonts()
    buf = io.BytesIO()
    doc = BaseDocTemplate(
        buf, pagesize=letter, leftMargin=MARGIN, rightMargin=MARGIN,
        topMargin=TOP_MARGIN, bottomMargin=MARGIN,
        title=f"{resolved.get('name') or 'Resume'} - Resume",
        author=resolved.get("name") or "")
    width = doc.width
    # Zero frame padding: rows are built at the full text width, and the
    # default 6pt padding would indent paragraphs relative to them.
    frame = Frame(MARGIN, MARGIN, width, doc.height, id="body",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([
        PageTemplate(id="first", frames=[frame], onPage=_draw_logo,
                     autoNextPageTemplate="rest"),
        PageTemplate(id="rest", frames=[frame]),
    ])
    headings = resolved.get("headings") or {}

    story = _header(resolved, width)
    story.append(Spacer(1, 4))
    if (resolved.get("summary") or "").strip():
        story += _heading(headings.get("summary") or "Professional Summary")
        story.append(Paragraph(md(resolved["summary"]), BODY))
    for key, title, build in SECTIONS:
        blocks = build(resolved.get(key) or [], width)
        if blocks:
            # Keep each heading with its first entry so a heading is never
            # stranded at the bottom of a page.
            story.append(KeepTogether(_heading(headings.get(key) or title) + blocks[0]))
            story += [KeepTogether(b) for b in blocks[1:]]

    doc.build(story, canvasmaker=_BoxedLinkCanvas)
    return buf.getvalue()
