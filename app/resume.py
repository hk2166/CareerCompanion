"""The editable resume: one master library of education / experience /
projects / certifications / skills / activities, plus per-track selections
(which items each of the five resume variants shows, in what order, and that
track's own professional summary).

Adding a project once makes it available to every track; ticking it on a
track puts it on that variant. The rendered PDF (app/resume_pdf.py) is what
the sender attaches, and the track's plain text is given to the drafter so
emails and the attached resume never disagree.

Storage: local files only, no database. Saves go to
profile/resume_saved.json, and the version before the last save is kept
in resume_saved.prev.json so one bad save is always recoverable. Until
something is saved, the seed transcribed from the original PDFs is used --
profile/resume.json.
"""

import copy
import json
import os
import re
import tempfile
import threading

from app import config, profiles

SEED_FILE = config.PROFILE_DIR / "resume.json"
SAVED_FILE = config.PROFILE_DIR / "resume_saved.json"
PREVIOUS_FILE = config.PROFILE_DIR / "resume_saved.prev.json"
TEMPLATE_FILE = config.ROOT / "app" / "resume_template.json"
TRACKS = profiles.TRACKS  # dev, ai_ml, data, robotics, startup
SECTION_KEYS = ["education", "experience", "projects", "certifications",
                "skills", "activities"]


def _read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _write(path, data):
    """Write to a temp file, then rename over the target, so a crash mid-save
    can never leave a half-written resume behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load_seed():
    return json.loads(SEED_FILE.read_text(encoding="utf-8"))


def load():
    """(data, source) where source is 'saved', 'seed' or 'template'."""
    saved = _read(SAVED_FILE)
    if saved:
        return saved, "saved"
    if SEED_FILE.exists():
        return load_seed(), "seed"
    return json.loads(TEMPLATE_FILE.read_text(encoding="utf-8")), "template"


def load_previous():
    """The version before the last save, or None if there isn't one."""
    return _read(PREVIOUS_FILE)


_save_lock = threading.RLock()


def save(data):
    clean = normalize(data)
    with _save_lock:
        prev = _read(SAVED_FILE)
        if prev is None:
            PREVIOUS_FILE.unlink(missing_ok=True)
        else:
            _write(PREVIOUS_FILE, prev)
        _write(SAVED_FILE, clean)
    return clean


def undo():
    with _save_lock:
        previous = load_previous()
        return save(previous) if previous else None


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40]


def normalize(data):
    """Validate and tidy an edited resume coming back from the browser.
    Guarantees unique ids on every item, drops track references to deleted
    items, and fills in missing keys -- so a half-edited payload can never
    produce a resume the renderer chokes on. Raises ValueError on garbage."""
    if not isinstance(data, dict):
        raise ValueError("resume must be a JSON object")
    out = copy.deepcopy(data)
    for key in ("name", "phone", "email"):
        out[key] = str(out.get(key) or "").strip()
    out["links"] = [{"label": str(l.get("label") or "").strip(),
                     "url": str(l.get("url") or "").strip()}
                    for l in (out.get("links") or []) if isinstance(l, dict)]
    summaries = out.get("summaries") if isinstance(out.get("summaries"), dict) else {}
    out["summaries"] = {t: str(summaries.get(t) or "") for t in TRACKS}
    out["headings"] = out.get("headings") if isinstance(out.get("headings"), dict) else {}

    # Persist the chosen template name; default to classic.
    tpl = str(data.get("template") or "classic")
    out["template"] = tpl if tpl in ("classic", "modern", "leaflet", "minimal") else "classic"

    seen = set()
    for key in SECTION_KEYS:
        items = []
        for item in out.get(key) or []:
            if not isinstance(item, dict):
                continue
            base = item.get("id") or f"{key[:4]}-{_slug(item.get('name') or item.get('title') or item.get('category') or item.get('text') or item.get('degree'))}"
            uid, n = base, 2
            while uid in seen:
                uid, n = f"{base}-{n}", n + 1
            seen.add(uid)
            item["id"] = uid
            if "bullets" in item:
                item["bullets"] = [str(b) for b in item.get("bullets") or []
                                   if str(b).strip()]
            items.append(item)
        out[key] = items

    tracks = out.get("tracks") if isinstance(out.get("tracks"), dict) else {}
    out["tracks"] = {}
    for t in TRACKS:
        sel = tracks.get(t) if isinstance(tracks.get(t), dict) else {}
        out["tracks"][t] = {
            key: [i for i in (sel.get(key) or []) if i in seen]
            for key in SECTION_KEYS
        }
    return out


def resolve(data, track):
    """Flatten the master resume into the one variant for `track`: only the
    selected items, in the track's order, with the track's summary."""
    track = track if track in TRACKS else "dev"
    sel = (data.get("tracks") or {}).get(track) or {}
    resolved = {
        "name": data.get("name", ""),
        "phone": data.get("phone", ""),
        "email": data.get("email", ""),
        "links": data.get("links") or [],
        "headings": data.get("headings") or {},
        "summary": (data.get("summaries") or {}).get(track, ""),
    }
    for key in SECTION_KEYS:
        by_id = {i.get("id"): i for i in data.get(key) or []}
        resolved[key] = [by_id[i] for i in sel.get(key) or [] if i in by_id]
    return resolved


def urls(data):
    """Every URL anywhere in the resume: contact links, project and
    certificate links. These are the candidate's real URLs."""
    if isinstance(data, dict):
        found = [data["url"]] if isinstance(data.get("url"), str) and data["url"] else []
        return found + [u for v in data.values() for u in urls(v)]
    if isinstance(data, list):
        return [u for v in data for u in urls(v)]
    return []


def plain_text(resolved):
    """The variant as plain text -- ground truth for the email drafter."""
    strip = lambda s: re.sub(r"\*\*(.+?)\*\*", r"\1", s or "")
    lines = [f"Summary: {strip(resolved.get('summary'))}"]
    for e in resolved.get("education") or []:
        lines.append(f"Education: {strip(e.get('degree'))}, {e.get('school', '')} "
                     f"({e.get('dates', '')})")
    for e in resolved.get("experience") or []:
        lines.append(f"Experience: {e.get('title', '')} at {e.get('org', '')} "
                     f"({e.get('dates', '')}): "
                     + " ".join(strip(b) for b in e.get("bullets") or []))
    for p in resolved.get("projects") or []:
        lines.append(f"Project: {p.get('name', '')} ({p.get('date', '')}): "
                     + " ".join(strip(b) for b in p.get("bullets") or []))
    for c in resolved.get("certifications") or []:
        lines.append(f"Certification: {c.get('title', '')}, {c.get('issuer', '')}: "
                     f"{strip(c.get('description'))}")
    for s in resolved.get("skills") or []:
        lines.append(f"Skills ({s.get('category', '')}): {strip(s.get('items'))}")
    for a in resolved.get("activities") or []:
        lines.append(f"Activity: {strip(a.get('text'))} {strip(a.get('detail'))}".rstrip())
    return "\n".join(lines)


TEMPLATES = ("classic", "modern", "leaflet", "minimal")


def render_track_pdf(track, data=None, template=None):
    """PDF bytes for one track.

    *template* overrides the template stored in *data* (useful for tests).
    Falls back to "classic" if neither is set.
    """
    if data is None:
        data, _ = load()
    resolved = resolve(data, track)
    tpl = template or data.get("template", "classic")
    if tpl == "modern":
        from app.resume_pdf_modern import render_pdf
    elif tpl == "leaflet":
        from app.resume_pdf_leaflet import render_pdf
    elif tpl == "minimal":
        from app.resume_pdf_minimal import render_pdf
    else:
        from app.resume_pdf import render_pdf
    return render_pdf(resolved)
