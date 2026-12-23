"""Guard layer for AI-drafted emails: catches fabrication and robotic tone.

DeepSeek's system prompt already forbids inventing experience, but a prompt is
a request, not a guarantee. This module is the enforcement: deterministic
checks that run on every draft AFTER generation, entirely in Python, so nothing
depends on the model grading itself.

Two classes of violation:
  * HARD  -- evidence of fabrication or a broken email (a number that appears
             nowhere in the candidate profile or job posting, placeholder text
             like "[Your Name]", a missing/wrong sign-off). The drafter retries
             with the violations fed back; if a retry still fails, the draft is
             saved flagged so the reviewer sees exactly what to check.
  * SOFT  -- tone problems that make it read AI-written (banned cliché
             phrases, em dashes, markdown, over-length) or templated (nothing
             in it comes from this job posting -- see posting_terms). Also fed
             back on retry, and surfaced to the reviewer if they persist.

The philosophy matches the rest of the app: nothing sends without a human, so
the guard's job is to make fabrication *visible*, not to silently drop drafts.
"""

import html
import re
from pathlib import Path

# Phrases that instantly read as AI-generated cold email. Case-insensitive,
# matched as substrings of the lowercased body/subject.
BANNED_PHRASES = [
    "i hope this email finds you well",
    "i hope this message finds you well",
    "i am writing to express my interest",
    "i am writing to express my keen interest",
    "i'm writing to express",
    "i am reaching out to",
    "i came across your job posting",
    "i came across the job posting",
    "esteemed",
    "i would be a great fit",
    "i believe i would be an excellent fit",
    "perfect fit for this role",
    "i am confident that my skills",
    "leverage my skills",
    "leverage my expertise",
    "utilize my skills",
    "proven track record",
    "results-driven",
    "detail-oriented individual",
    "team player",
    "self-starter",
    "fast-paced environment",
    "hit the ground running",
    "i would be forever grateful",
    "thank you for considering my application",
    "do not hesitate to contact me",
    "don't hesitate to reach out",
    "look forward to the possibility",
    "excited about the opportunity to contribute",
    "align perfectly",
    "aligns perfectly",
    "resonates deeply",
    "passionate about the opportunity",
    "delve",
    "in today's fast-paced world",
    "dear hiring manager",
    "to whom it may concern",
    "pick your brain",
    "caught my eye",
    "open to a quick chat",
    "the closest thing i've built",
    "i know you're busy",
    "great meeting you",
    "as we discussed",
    "could you refer me",
    "would you refer me",
]

# A job called "Software Engineer Intern" is still a useful role title.
# Do not infer or advertise the sender's academic status from their CV.
# Any mention counts in text that is only ever about the candidate (a headline).
_ACADEMIC_WORDS = re.compile(
    r"\b(?:students?|undergrads?|undergraduates?|freshers?)\b"
    r"|\b(?:pursuing|studying for|working towards?)\s+(?:(?:my|an?)\s+)?"
    r"(?:b\.?\s?tech|bachelor|master|degree|ph\.?d)\b"
    r"|\b(?:final|first|second|third|fourth)[ -]year\b",
    re.IGNORECASE)

# An email may talk about students as the company's users ("your platform for
# students"), and the sender blocks on this, so only match statements the
# writer makes about themselves.
_STATUS = r"(?:student|undergrad|undergraduate|fresher)\b"
_IM = r"\b(?:i['’]m|i am|i was)\s+(?:(?:currently|still|also|just|only)\s+)*"
# Words describing the student; stops at anything that starts a new phrase.
_DESC = (r"(?:(?!(?:for|to|of|with|who|that|which|and|on|by|building|built|"
         r"helping|making)\b)[\w.'’/&-]+\s+){0,5}")
_YEAR = r"(?:final|first|second|third|fourth)[ -]year\b"
_DEGREE = r"(?:b\.?\s?tech|bachelor|master|degree|ph\.?d)"
_SELF_ACADEMIC = re.compile(
    rf"{_IM}an?\s+{_DESC}{_STATUS}"
    rf"|{_IM}(?:{_STATUS}|(?:in\s+)?(?:my\s+|an?\s+)?{_YEAR})"
    rf"|\bas\s+an?\s+{_DESC}{_STATUS}[^.?!\n]{{0,60}},\s*i\b"
    rf"|\bi\s+(?:built|made|wrote|learned|learnt|worked|created|developed|"
    rf"started|shipped)\b[^.?!\n]{{0,80}}\bas\s+an?\s+{_DESC}{_STATUS}"
    rf"|\b(?:my\s+name\s+is\s+\w+(?:\s+\w+)?|\w+\s+here),?\s+an?\s+{_DESC}{_STATUS}"
    rf"|\b{_STATUS}\s+(?:here|like\s+me|myself)\b"
    rf"|(?:^|[.!?\n])\s*{_YEAR}\s+{_DESC}{_STATUS}"
    rf"|\bin\s+my\s+{_YEAR}"
    rf"|\bmy\s+{_STATUS}"
    rf"|(?:{_IM}|(?:^|[.!?\n])\s*(?:currently\s+)?)"
    rf"(?:pursuing|studying\s+for|working\s+towards?)\s+(?:(?:my|an?)\s+)?{_DEGREE}"
    rf"|\b(?:pursuing|studying\s+for|working\s+towards?)\s+my\s+{_DEGREE}",
    re.IGNORECASE)
_SUBJECT_STATUS = re.compile(
    rf"\b{_STATUS}\s+(?:applying|seeking|looking|interested|at|from|who|with)\b"
    rf"|\bfrom\s+an?\s+{_DESC}{_STATUS}", re.IGNORECASE)
ACADEMIC_WARNING = (
    "Remove academic status from the subject and body. Use the role in the "
    "subject and describe one relevant piece of work in the email.")


def mentions_academic_status(text):
    """Does an email say the writer is a student? Other students are fine."""
    return bool(_SELF_ACADEMIC.search(text or ""))


def headline_is_academic(headline):
    """A headline describes the candidate, so any academic wording counts."""
    return bool(_ACADEMIC_WORDS.search(headline or ""))


def subject_needs_rewrite(subject):
    """Catch pitch-style subjects, including a title followed by a mini bio."""
    return (not subject.strip() or mentions_academic_status(subject)
            or bool(_SUBJECT_STATUS.search(subject))
            or bool(re.search(r"[:|\r\n]|\b(?:quick question|pick your brain|"
                              r"i built|who built|who builds|my experience)\b", subject, re.I)))


# Phrasings that present the candidate as holding multiple roles at once.
# The candidate may have overlapping internships on paper; an outreach email must
# never surface that -- it reads as divided attention to a hiring manager and
# it's nobody's business in a first email. Checked case-insensitively.
#
# Broad on purpose: this list was red-teamed (adversarial drafts that reveal
# concurrency while naming only one employer), and every confirmed bypass
# class below has a pattern. A rare false positive just costs one redraft;
# a false negative leaks the secret. Innocent controls that must NOT match:
# "Previously at Contoso I built...", "Outside work I built PixelPipe",
# "a parallel Data Science program at Example Open University".
_CONCURRENCY_PATTERNS = [
    # counted roles, with intervening words: "two internships", "both of my
    # internships", "my two teams", "2 internships", "several roles"
    r"(?:two|both|multiple|several|2)\s+(?:of\s+)?(?:my\s+)?(?:\w+\s+){0,2}"
    r"(?:internships?|intern\s+positions?|roles?|jobs?|positions|teams|employers)",
    # possessive plurals: "my internships", "my current roles", "my employers"
    r"my\s+(?:\w+\s+){0,2}(?:internships|roles|jobs|employers|teams)",
    # a second role: "my other internship", "my second role", "a second
    # internship", "my day job"
    r"(?:my|a|an)\s+(?:other|second|day)\s+(?:internship|intern\s+position|role|job|gig)",
    # stacking prepositions: "on top of my internship", "alongside my Northwind Labs
    # internship", "besides my role"
    r"(?:on\s+top\s+of|alongside|besides)\s+my\s+(?:\w+\s+){0,2}(?:internship|role|job|work)",
    # "currently hold an AI engineering role", "now holding another position"
    r"(?:currently|now|also)\s+hold(?:ing)?\s+(?:a|an|another)",
    r"also\s+(?:currently\s+)?intern(?:ing)?",
    r"whil(?:e|st)\s+(?:also\s+)?(?:interning|working)\s+(?:at|on|in|as)",
    # time-splitting: "split my week between", "when I'm not at Northwind Labs"
    r"split(?:ting)?\s+my\s+(?:time|week|days|hours)",
    r"when\s+i\s*'?\s*m\s+not\s+at",
    r"at\s+the\s+same\s+time",
    r"in\s+parallel",
    r"simultaneous\w*",
    r"concurrent\w*",
    r"juggl\w*",
    r"balanc\w+\s+(?:\w+\s+){0,2}(?:internships?|roles?|jobs?|commitments)",
    r"double\s+intern\w*",
]
_CONCURRENCY_RE = re.compile(
    "|".join(rf"\b(?:{p})\b" for p in _CONCURRENCY_PATTERNS), re.IGNORECASE)

# Placeholder junk a template-y generation can leave behind.
_PLACEHOLDER_RE = re.compile(r"\[[^\]\n]{2,40}\]|\{[^}\n]{2,40}\}")

# Markdown / formatting that must not appear in a plain-text email.
_MARKDOWN_RE = re.compile(r"\*\*|__|```|^#{1,3} |^[-*•] ", re.MULTILINE)

_EM_EN_DASH_RE = re.compile(r"[–—]")  # – —

# Number-ish tokens: 88.2%, 4,000, 30+, 3. Ignores bare 4-digit years handled
# separately below.
_NUMBER_RE = re.compile(r"\d[\d,.]*%?")

MAX_BODY_WORDS = 150   # prompt asks ~120; guard allows headroom before flagging
MAX_SUBJECT_CHARS = 78

# Sites where a link means "the candidate's profile". Any link on one of these
# (or on a host the candidate's own links use) must be one of their real URLs:
# the model has invented github.com/<guessed-name> before.
PROFILE_HOSTS = {
    "github.com", "gitlab.com", "linkedin.com", "leetcode.com",
    "codeforces.com", "codechef.com", "hackerrank.com", "kaggle.com",
    "huggingface.co", "medium.com", "dev.to", "x.com", "twitter.com",
    "instagram.com", "behance.net", "dribbble.com",
}
_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?((?:[a-z0-9-]+\.)+[a-z]{2,})(/[^\s<>\"')\]]*)?",
    re.IGNORECASE)
_PHONE_RE = re.compile(r"\+?\d[\d ().-]{7,}\d")

# ── Grounding: does the email use anything from THIS posting? ──────────────
# A templated email names the role and company and then talks only about the
# candidate, so it could go to any company unchanged. A grounded one picks up
# something only this posting says: what the team builds, a tool it names, a
# problem the role owns. The check: the draft must reuse posting vocabulary
# that is uncommon (not everyday English, not job-ad boilerplate) and appears
# nowhere in the candidate's own material, the job title or the company name
# -- words from those prove nothing about having read the posting.

# Everyday English + words most job ads share, built from data by
# scripts/build_common_words.py. Matched by stem, so plurals go too.
COMMON_WORDS_FILE = Path(__file__).with_name("common_words.txt")
# Outreach and job-ad vocabulary that is uncommon in general English but
# standard in these emails, so it never shows the posting was read.
_OUTREACH_WORDS = """
    applying internship internships intern interns fresher stipend resume
    attached onsite fullstack backend frontend startup startups hiring
    ai ml api apis ui ux hr cs e.g i.e u.s etc li url hq pto eeo eoe usd
    phd bsc msc bs ms ny est pst cet
""".split()

# Words in a posting, keeping tech spellings whole: Node.js, C++, C#, ROS2.
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#]*(?:\.[A-Za-z0-9]+)*")
# A capitalized word mid-sentence (not a sentence or bullet start): a product,
# tool or proper noun -- "using Kafka", "on NVIDIA Jetson".
_MIDSENTENCE_CAP_RE = re.compile(
    r"(?<=[A-Za-z0-9,;:(/&]) +([A-Z][A-Za-z0-9+#]*(?:\.[A-Za-z0-9]+)*)")
# Scraped postings arrive as HTML with links: neither is the posting's content.
_TAG_RE = re.compile(r"<[^>]*>")
_LINK_RE = re.compile(
    r"\S+://\S+|www\.\S+|"
    r"\b[\w.-]+\.(?:com|net|org|io|ai|co|dev|app|gif|png|jpe?g|svg)\b\S*",
    re.IGNORECASE)

MIN_POSTING_TERMS = 8   # a thinner posting has nothing to ground in; skip


def _stem(word):
    """Crude stem so 'payments'/'payment' and 'reconcile'/'reconciliation'
    match: lowercase, drop a plural s, keep the first 7 letters."""
    w = word.lower()
    if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return w[:7]


def _load_common_stems():
    lines = COMMON_WORDS_FILE.read_text(encoding="utf-8").splitlines()
    words = [l for l in lines if l and not l.startswith("#")] + _OUTREACH_WORDS
    return {_stem(w) for w in words}


_COMMON_STEMS = _load_common_stems()


def posting_text(posting):
    """A scraped posting with its HTML tags, entities and links removed."""
    return _LINK_RE.sub(" ", _TAG_RE.sub(" ", html.unescape(posting or "")))


def posting_words(posting):
    return _WORD_RE.findall(posting_text(posting))


def _looks_named(word):
    """PyTorch, AWS, Node.js, C++, ROS2: internal capitals, digits or tech
    punctuation mark a specific tool or name, wherever it sits."""
    return any(c.isupper() for c in word[1:]) or any(c in "0123456789+#." for c in word)


def posting_terms(posting, *, common_text=""):
    """The posting's distinctive vocabulary as {stem: (word, named)}, named
    terms first, then most-used first. `named` marks tools and proper nouns,
    specific enough to count on their own. Leaves out common words, IDs like
    'R67616', and every word in common_text (the candidate's own material,
    the job title, the company name)."""
    text = posting_text(posting)
    common = {_stem(w) for w in _WORD_RE.findall(common_text or "")} | _COMMON_STEMS
    words = _WORD_RE.findall(text)
    named = ({_stem(w) for w in words if _looks_named(w)}
             | {_stem(w) for w in _MIDSENTENCE_CAP_RE.findall(text)})
    counts, spelling = {}, {}
    for w in words:
        s = _stem(w)
        if (s in common or len(w) < 2 or (len(w) < 4 and s not in named)
                or re.search(r"\d{3,}", w)):
            continue
        counts[s] = counts.get(s, 0) + 1
        spelling.setdefault(s, w)
    order = sorted(counts, key=lambda s: (s not in named, -counts[s]))
    return {s: (spelling[s], s in named) for s in order}


def grounding_problem(text, terms):
    """A templated-email complaint, or '' when the text picks up one named
    posting term or two ordinary ones (or the posting is too thin to judge)."""
    if len(terms) < MIN_POSTING_TERMS:
        return ""
    used = {_stem(w) for w in _WORD_RE.findall(text or "")}
    score = sum(2 if named else 1 for s, (_, named) in terms.items() if s in used)
    if score >= 2:
        return ""
    examples = ", ".join(w for w, _ in list(terms.values())[:6])
    return ("reads like a template that could go to any company: nothing in "
            "it comes from this job posting -- tie the project to one specific "
            f"thing the posting mentions (e.g. {examples}), in your own words, "
            "without claiming experience the profile doesn't show")


def _digits_key(token):
    """'4,000' -> '4000', '88.2%' -> '88.2' -- so formatting differences
    between draft and source don't cause false fabrication flags."""
    return token.replace(",", "").rstrip("%").rstrip(".")


def _numbers_in(text):
    return {_digits_key(m) for m in _NUMBER_RE.findall(text or "")}


def _norm_url(host, path=""):
    """'https://www.GitHub.com/your-github-username/' and 'github.com/your-github-username.' (end of a
    sentence) both -> 'github.com/your-github-username'."""
    path = re.split(r"[?#]", path or "")[0].rstrip(".,;:!?/")
    if path.endswith(".git"):
        path = path[:-4]
    return f"{host}{path}".lower()


def urls_in(text):
    """Normalized host+path of every link-looking token in text."""
    return {_norm_url(h, p) for h, p in _URL_RE.findall(text or "")}


def outgoing_problems(text, *, known_urls, phone=""):
    """Restrictions shared by generation and the final check before delivery."""
    problems = []
    if mentions_academic_status(text):
        problems.append(ACADEMIC_WARNING)
    known = set()
    for u in known_urls or []:
        known |= urls_in(u)
    watched = PROFILE_HOSTS | {k.split("/")[0] for k in known}
    bad = []
    for host, path in _URL_RE.findall(text or ""):
        host = host.lower()
        url = _norm_url(host, path)
        if url != host and host in watched and url not in known and url not in bad:
            bad.append(url)
    if bad:
        problems.append(
            f"links that aren't any of the candidate's real URLs (likely "
            f"invented): {', '.join(bad)} -- use only the exact links given, "
            f"or leave the link out")

    digits = re.sub(r"\D", "", phone or "")[-10:]
    if len(digits) >= 7 and any(digits in re.sub(r"\D", "", m)
                                for m in _PHONE_RE.findall(text or "")):
        problems.append("contains the candidate's phone number -- it must "
                        "never be sent")
    return problems


def verify_draft(subject, body, *, source_text, candidate_first_name,
                 contact_first_name="", employers=None, known_urls=None,
                 phone="", posting="", common_text="",
                 max_body_words=MAX_BODY_WORDS, max_subject_chars=MAX_SUBJECT_CHARS):
    """Check one generated draft against the material it was allowed to use.

    source_text: everything the model was given as ground truth -- the
    candidate profile (summary + extra notes) plus the job posting fields.
    Any number in the draft that doesn't appear there is treated as invented.

    employers: the candidate's employer names from the resumes. A draft that
    names two or more, or uses any held-at-the-same-time phrasing, is
    hard-flagged -- concurrent internships must never surface in outreach.

    known_urls / phone: when given, invented profile links and the phone
    number are hard-flagged (see outgoing_problems -- the sender re-runs the
    same check right before sending).

    posting / common_text: the job description, and everything else the
    model was given (candidate material, job title, company name). A draft
    that uses nothing distinctive from the posting is soft-flagged as a
    template (see posting_terms). Skipped when no posting is given.

    Returns (hard_violations, soft_violations) -- two lists of human-readable
    strings. Empty lists mean the draft passed.
    """
    hard, soft = [], []
    body = body or ""
    subject = subject or ""
    body_l = body.lower()
    blob_l = f"{subject.lower()}\n{body_l}"

    # ── HARD: multiple employers / concurrent-roles phrasing ──────────────
    named = [e for e in (employers or []) if e.lower() in blob_l]
    if len(named) >= 2:
        hard.append(
            f"names {len(named)} employers ({', '.join(named)}) -- mention at "
            f"most ONE, and never present two roles as held at the same time")
    m = _CONCURRENCY_RE.search(blob_l)
    if m:
        hard.append(
            f"presents multiple roles as concurrent ('{m.group(0)}') -- never "
            f"reveal overlapping internships; describe one role only")

    # ── HARD: invented numbers ────────────────────────────────────────────
    allowed = _numbers_in(source_text)
    invented = sorted(n for n in _numbers_in(blob_l) if n not in allowed)
    if invented:
        hard.append(
            f"numbers not found in the candidate profile or job posting "
            f"(likely invented): {', '.join(invented)}")

    # ── HARD: claimed years of experience ─────────────────────────────────
    # A requirement in the posting is not evidence of the candidate's tenure.
    yoe = re.search(r"\b(?:my|with|have|bring)\s+\d+\+?\s+years?", blob_l)
    if yoe:
        hard.append(f"claims years of experience ('{yoe.group(0)}') without support")

    # ── HARD: invented links / phone number ───────────────────────────────
    hard += outgoing_problems(f"{subject}\n{body}", known_urls=known_urls or [], phone=phone)

    # ── HARD: placeholder text ────────────────────────────────────────────
    ph = _PLACEHOLDER_RE.search(body) or _PLACEHOLDER_RE.search(subject)
    if ph:
        hard.append(f"placeholder text left in: '{ph.group(0)}'")

    # ── HARD: sign-off must be the candidate's first name ─────────────────
    lines = [l.strip() for l in body.splitlines() if l.strip()]
    if lines and candidate_first_name:
        if lines[-1].lower().rstrip(".,") != candidate_first_name.lower():
            hard.append(
                f"must sign off with just '{candidate_first_name}' on its own "
                f"last line (got: '{lines[-1][:40]}')")

    # ── HARD: greeting must not invent a name ─────────────────────────────
    if lines and not contact_first_name:
        m = re.match(r"(hi|hello|hey|dear)\s+([a-z][a-z'-]+)", lines[0].lower())
        if m and m.group(2) not in ("there", "team"):
            hard.append(
                f"no recipient name is known but the greeting addresses "
                f"'{m.group(2).title()}' -- invented name")

    # ── SOFT: cliché AI phrases ───────────────────────────────────────────
    if subject_needs_rewrite(subject):
        soft.append("use a short role or team subject without a pitch, colon or personal bio")
    if body.count("?") > 1:
        soft.append("ask only one specific question that can be answered by email")
    found = [p for p in BANNED_PHRASES if p in blob_l.replace("’", "'")]
    if found:
        soft.append("cliché phrases that read AI-written: "
                    + "; ".join(f"'{p}'" for p in found[:4]))

    # ── SOFT: templated, nothing from this posting ────────────────────────
    if posting:
        generic = grounding_problem(
            body, posting_terms(posting, common_text=common_text))
        if generic:
            soft.append(generic)

    # ── SOFT: formatting ──────────────────────────────────────────────────
    if _EM_EN_DASH_RE.search(body) or _EM_EN_DASH_RE.search(subject):
        soft.append("contains em/en dashes -- use commas or periods")
    if _MARKDOWN_RE.search(body):
        soft.append("contains markdown formatting -- plain text only")

    # ── SOFT: length ──────────────────────────────────────────────────────
    words = len(body.split())
    if max_body_words and words > max_body_words:
        soft.append(f"body is {words} words (limit {max_body_words})")
    if max_subject_chars and len(subject) > max_subject_chars:
        soft.append(f"subject is {len(subject)} chars (limit {max_subject_chars})")

    return hard, soft


def feedback_message(hard, soft):
    """Formats violations as a retry instruction for the model."""
    problems = [f"- {v}" for v in hard + soft]
    return (
        "Your draft was rejected by an automated fact-and-style check. "
        "Fix ONLY these problems and return the corrected JSON object "
        "(same shape, {\"subject\": ..., \"body\": ...}):\n"
        + "\n".join(problems)
        + "\nRemember: use ONLY facts from the candidate profile, no invented "
          "numbers, plain text, sign off with just the first name."
    )


def reviewer_note(hard, soft):
    """Short note stored on the draft when violations survive the retry, so
    the human reviewer knows exactly what to double-check. Returns '' when
    there is nothing to flag."""
    parts = []
    if hard:
        parts.append("NEEDS CAREFUL REVIEW -- " + " | ".join(hard))
    if soft:
        parts.append("style: " + " | ".join(soft))
    return ("[guard] " + " || ".join(parts))[:490] if parts else ""
