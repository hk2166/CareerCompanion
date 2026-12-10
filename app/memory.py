"""Candidate memory: a human-editable markdown file of context about the candidate
that the drafter reads on every email, plus a GitHub sync that keeps a
projects section fresh automatically.

The file is candidate_memory.md in the profile/ folder. Edit it freely -- add
achievements, preferences, new links; the drafter treats it as ground truth
(its facts and numbers are allowed by the guard). Only the block between the
github-projects markers is machine-owned: sync_github() rewrites that block
from the live GitHub API and leaves everything else untouched.

Refresh from the CLI:  python3 scripts/refresh_memory.py
"""

from datetime import datetime, timezone

import requests

from app import config, profiles, tenant

MEMORY_FILE = config.PROFILE_DIR / "candidate_memory.md"  # the owner's


def _memory_file():
    if tenant.is_owner():
        return MEMORY_FILE
    return tenant.profile_dir() / MEMORY_FILE.name

_GH_START = "<!-- github-projects:start -->"
_GH_END = "<!-- github-projects:end -->"

# Keep the prompt bounded even if the memory file grows large.
MAX_PROMPT_CHARS = 7000


def load_memory(max_chars=MAX_PROMPT_CHARS):
    """The memory file's text for prompt use, '' if the file is missing."""
    try:
        text = _memory_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return text[:max_chars]


def _fetch_repos(username, timeout=15):
    resp = requests.get(
        f"https://api.github.com/users/{username}/repos",
        params={"sort": "updated", "per_page": 100},
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": "job-scraper/1.0"},
        timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def _format_projects(repos, limit):
    """Markdown bullets for the most recently active, non-fork repos."""
    own = [r for r in repos if isinstance(r, dict) and not r.get("fork")]
    lines = []
    for r in own[:limit]:
        bits = [b for b in [
            r.get("language") or "",
            f"{r['stargazers_count']} stars" if r.get("stargazers_count") else "",
            ", ".join(r.get("topics") or [])[:60],
        ] if b]
        desc = (r.get("description") or "").strip()
        line = f"- **{r['name']}**" + (f" ({'; '.join(bits)})" if bits else "")
        if desc:
            line += f": {desc}"
        line += f" -- {r['html_url']}"
        lines.append(line)
    return lines


def sync_github(username=None, limit=20):
    """Rewrite the github-projects block in the memory file from the live
    GitHub API. Returns (ok, detail). Never touches text outside the markers;
    appends a fresh section if the markers are missing. With no username given,
    uses the one in profile.json; if there is none, does nothing."""
    username = username or profiles.github_username()
    if not username:
        return False, "No GitHub username is set (add one to profile.json)."
    try:
        repos = _fetch_repos(username)
    except Exception as e:
        return False, f"GitHub fetch failed: {e}"

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    body = "\n".join([
        f"_Auto-synced from github.com/{username} on {stamp}. "
        f"Do not edit inside this block -- run scripts/refresh_memory.py instead._",
        "",
        *_format_projects(repos, limit),
    ])
    block = f"{_GH_START}\n{body}\n{_GH_END}"

    try:
        text = _memory_file().read_text(encoding="utf-8")
    except OSError:
        text = "# Candidate memory\n"

    if _GH_START in text and _GH_END in text:
        head, rest = text.split(_GH_START, 1)
        _, tail = rest.split(_GH_END, 1)
        new_text = head + block + tail
    else:
        new_text = text.rstrip() + f"\n\n## GitHub projects\n\n{block}\n"

    _memory_file().write_text(new_text, encoding="utf-8")
    n = len(_format_projects(repos, limit))
    return True, f"synced {n} projects from github.com/{username}"
