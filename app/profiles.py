"""The candidate's profile: one summary per resume track.

Each matched posting is tagged with a role track by scraper.filter.role_category
(robotics / ai_ml / data / dev / startup), and the drafter writes the outreach
email from the matching track profile. This is what makes the tool speak to a
robotics lead about perception work and to a data team about EDA and pipelines,
using the same real background framed for the role.

The data lives in profile.json inside the current user's profile folder
(tenant.profile_dir(): the `profile/` folder for the owner), not in code. Those summaries are the ONLY source of truth
the drafter may use about the candidate (the system prompt forbids inventing
anything), so keep them to concrete projects, tools and results. The dashboard
Settings profile, if filled, layers on top (see profile_for_category).

Employers are listed in profile.json too. A drafted email may name AT MOST ONE
of them (the most relevant) and must never present two roles as held at the
same time; app/guard.py enforces that via employers(). Every function reads
the file at call time, and returns an empty value when it is missing.
"""

import json
import os
import re

from app import config, tenant

TRACKS = ["dev", "ai_ml", "data", "robotics", "startup"]

# Human-readable labels for logs / dashboard.
TRACK_LABELS = {
    "dev": "Software / Full-stack",
    "ai_ml": "AI / ML",
    "data": "Data science / Analytics",
    "robotics": "Robotics / Embedded",
    "startup": "Startup / Founding",
}


def load_profile():
    """profile.json as a dict, {} when the file is missing or not an object."""
    try:
        data = json.loads((tenant.profile_dir() / "profile.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def employers():
    """Current employer first, then the others."""
    p = load_profile()
    current = (p.get("current_employer") or "").strip()
    others = [e for e in p.get("other_employers") or [] if isinstance(e, str) and e.strip()]
    return ([current] if current else []) + others


def resume_files():
    """Track -> resume PDF path (relative to the repo root)."""
    files = load_profile().get("resume_files")
    return dict(files) if isinstance(files, dict) else {}


def github_username():
    return (load_profile().get("github_username") or "").strip()


def candidate_name(settings=None):
    """The Settings sender_name if set, else the profile name, else ''."""
    if settings and (settings.get("sender_name") or "").strip():
        return settings["sender_name"].strip()
    return (load_profile().get("name") or "").strip()


def _resume_facts():
    """Project names and schools from the owner's resume.json, read at call
    time, so a copy of this project can be scanned for them without any of
    them being written down in a shipped file."""
    try:
        data = json.loads((tenant.profile_dir() / "resume.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    found = []
    for item in data.get("projects") or []:
        name = (item.get("name") or "") if isinstance(item, dict) else ""
        found += [name, re.split(r"\s+[-\u2013\u2014]\s+", name)[0]]
    for item in data.get("education") or []:
        school = (item.get("school") or "") if isinstance(item, dict) else ""
        found += [school, re.sub(r"\s*\(.*?\)", "", school)]
        if school.startswith("Indian Institute of Technology "):
            found.append("IIT " + school[len("Indian Institute of Technology "):])
    return [s.strip() for s in found if len(s.strip()) >= 4]


def private_strings():
    """Strings that identify the candidate: name, name parts of 4+ chars,
    employers, GitHub username, anything in profile.json's private_strings,
    and the project names and schools in resume.json. De-duplicated, order kept."""
    p = load_profile()
    name = (p.get("name") or "").strip()
    found = [name] + [w for w in re.split(r"\s+", name) if len(w) >= 4]
    found += employers()
    found.append(github_username())
    found += [s for s in p.get("private_strings") or [] if isinstance(s, str)]
    found += _resume_facts()
    return list(dict.fromkeys(s for s in found if s))


def profile_for_category(category, settings=None):
    """Return the effective candidate profile for a role track:
        {name, headline, resume_summary, extra_notes, tone_instructions, resume_file}

    The track profile in profile.json is the base. Anything filled into the
    dashboard Settings layers on top: a Settings name/headline overrides the
    track's, a Settings resume_summary is carried as extra_notes (added
    context, not a replacement, so the per-resume framing is preserved), and
    tone_instructions always apply. This keeps the five-resume behaviour while
    letting the candidate add global context or tweak tone without touching
    code.
    """
    if not (tenant.profile_dir() / "profile.json").exists():
        # A recipient's copy: everything comes from Settings.
        s = settings or {}
        return {
            "name": candidate_name(settings),
            "headline": (s.get("sender_headline") or "").strip(),
            "resume_summary": (s.get("resume_summary") or "").strip(),
            "extra_notes": "",
            "tone_instructions": (s.get("tone_instructions") or "").strip(),
            "resume_file": "",
            "track_label": TRACK_LABELS.get(category, category),
        }
    tracks = load_profile().get("tracks") or {}
    base = tracks.get(category) or tracks.get("dev") or {}
    headline = base.get("headline", "")
    extra_notes = ""
    tone = ""

    if settings:
        if (settings.get("sender_headline") or "").strip():
            headline = settings["sender_headline"].strip()
        if (settings.get("resume_summary") or "").strip():
            extra_notes = settings["resume_summary"].strip()
        tone = (settings.get("tone_instructions") or "").strip()

    return {
        "name": candidate_name(settings),
        "headline": headline,
        "resume_summary": base.get("summary", ""),
        "extra_notes": extra_notes,
        "tone_instructions": tone,
        "resume_file": resume_files().get(category, ""),
        "track_label": TRACK_LABELS.get(category, category),
    }


def has_profile(settings):
    """True when profile.json exists, or Settings has a name and a summary."""
    if (tenant.profile_dir() / "profile.json").exists():
        return True
    s = settings or {}
    return bool((s.get("sender_name") or "").strip()
                and (s.get("resume_summary") or "").strip())


CV_EXTENSIONS = (".pdf", ".docx", ".txt")


def uploaded_cv():
    """Path of the uploaded CV kept in the profile folder, or None."""
    for ext in CV_EXTENSIONS:
        p = tenant.profile_dir() / f"cv{ext}"
        if p.exists():
            return p
    return None


def save_uploaded_cv(raw, filename):
    """Keep the uploaded CV as profile/cv.<ext>, replacing any earlier one."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in CV_EXTENSIONS:
        raise ValueError("CV must be a .pdf, .docx or .txt file")
    folder = tenant.profile_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("cv.*"):
        old.unlink()
    path = tenant.profile_dir() / f"cv{ext}"
    path.write_bytes(raw)
    return path


def attachment_label():
    """What gets attached on send, in words, for the drafts page."""
    from app import resume  # resume imports profiles
    if resume.load()[1] in ("saved", "seed"):
        return "your Resume page PDF for this track"
    cv = uploaded_cv()
    if cv:
        return f"your uploaded CV ({cv.name})"
    return "nothing yet: upload your CV in Settings"
