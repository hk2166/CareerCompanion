import re

# Domain must end in an alphabetic TLD, so a trailing sentence period isn't
# swallowed ("jobs@acme.com.").
_EMAIL_RE = re.compile(
    r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.[a-zA-Z]{2,}\b")
# Retina asset names ("logo@2x.png") look like addresses in HTML descriptions.
_ASSET_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")

# Generic addresses that aren't a real HR/recruiter contact.
_NOISE_PREFIXES = ("noreply", "no-reply", "donotreply", "support", "info", "help")


def extract_contact_email(description):
    """Best-effort: some job descriptions include a recruiter/HR email
    directly in the text. Returns the first plausible one found, or ''
    if none. This is NOT a lookup or enrichment -- it only reads what's
    already in the posting text, so it will be blank most of the time."""
    if not description:
        return ""
    for match in _EMAIL_RE.findall(description):
        local_part = match.split("@")[0].lower()
        if match.lower().endswith(_ASSET_SUFFIXES):
            continue
        if not local_part.startswith(_NOISE_PREFIXES):
            return match
    return ""
