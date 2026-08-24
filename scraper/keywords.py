# Edit these lists to tune what counts as a match.
# Matching is case-insensitive, word-boundary matching against the job
# title (falling back to description only when a source gives us one --
# see filter.py). NEGATIVE_KEYWORDS and SENIORITY_NEGATIVE_KEYWORDS always
# win, even over a title hit.
#
# Mission: junior/entry-level GTM Engineer roles (and adjacent technical-GTM
# roles) for personal job applications -- NOT a SendKit lead-gen signal, and
# NOT AE/SDR/BDR-style manual outbound grind (cold calling, manual
# follow-ups, manual LinkedIn DMs).

# -- GTM Engineer / technical-GTM roles (primary target) --
GTM_ENGINEER_KEYWORDS = [
    "gtm engineer", "growth engineer", "revenue engineer",
    "marketing engineer", "martech engineer", "marketing automation engineer",
    "revops engineer", "revenue operations engineer", "sales automation engineer",
    "growth hacker", "no-code engineer", "no code engineer",
    "workflow automation specialist", "outbound automation",
    "growth ops engineer", "marketing ops engineer",
]
# NOTE: deliberately NOT included as bare phrases -- "automation engineer",
# "workflow engineer", "ai agent engineer" are generic terms used across
# network/DevOps/QA/manufacturing/game-AI engineering and produced heavy
# false-positive noise when tested live (e.g. "Network Automation Engineer",
# "QA Automation Engineer", "Legal Workflow Engineer", KRAFTON's game-AI
# "AI Agent Engineer"). Only qualified GTM/marketing/sales/revenue variants
# of these terms are kept above.

# -- Go-to-market / GTM (secondary/adjacent -- reasonable roles for someone
# becoming a GTM engineer, still subject to SENIORITY_NEGATIVE_KEYWORDS below) --
GTM_KEYWORDS = [
    "gtm specialist", "gtm ops", "gtm associate", "gtm analyst",
    "growth marketer", "growth associate", "growth analyst",
    "demand generation specialist", "demand gen",
    "marketing automation specialist", "marketing automation associate",
    "performance marketer",
]

# -- RevOps / marketing ops (secondary/adjacent, technical-leaning) --
REVOPS_KEYWORDS = [
    "revops", "rev ops", "revenue operations",
    "marketing operations", "marketing ops", "sales operations analyst",
    "crm administrator", "crm specialist",
]

# -- Broad root terms. Kept narrow on purpose: bare "gtm"/"outbound"/"b2b"
# catch too much AE/SDR noise for this mission, so only "gtm engineer"-
# adjacent roots stay.
BROAD_ROOT_KEYWORDS = [
    "growth engineering", "revenue operations",
]

TITLE_KEYWORDS = (
    GTM_ENGINEER_KEYWORDS + GTM_KEYWORDS + REVOPS_KEYWORDS + BROAD_ROOT_KEYWORDS
)

# Entry-level signal words -- used to TAG a match (Seniority Signal column),
# not to hard-filter. Most genuine junior postings won't say "junior" in the
# title at all, so requiring these would drop good matches.
ENTRY_LEVEL_SIGNALS = [
    "junior", "jr", "entry level", "entry-level", "associate",
    "early career", "new grad", "graduate", "apprentice",
]

# Excludes a posting even if it also hits a TITLE_KEYWORDS match above.
# Phrase-level (not bare "engineer"/"developer"/"software") so that
# "GTM Engineer" / "Growth Engineer" / "Marketing Automation Engineer" pass
# through while pure software/eng roles that happen to mention "growth" or
# "gtm" in a description still get rejected.
NEGATIVE_KEYWORDS = [
    "intern", "internship",
    "software engineer", "backend engineer", "frontend engineer",
    "front end engineer", "back end engineer", "full stack engineer",
    "full-stack engineer", "data engineer", "qa engineer", "test engineer",
    "site reliability engineer", "security engineer", "platform engineer",
    "embedded engineer", "hardware engineer", "network engineer",
    "devops engineer", "machine learning engineer", "ml engineer",
    "data scientist", "mobile engineer", "ios engineer", "android engineer",
    "software developer", "web developer", "application developer",
]

# Excludes a posting even if it otherwise matches -- this is what keeps out
# senior/leadership titles for a mission targeting junior/entry-level roles.
# ("manager" is deliberately NOT in here -- some "GTM Manager"/"Growth
# Manager" postings are effectively entry/associate-level individual work,
# so it's left to the Seniority Signal tag rather than a hard exclude.)
SENIORITY_NEGATIVE_KEYWORDS = [
    "senior", "sr", "snr", "staff", "principal", "director", "vp",
    "vice president", "head of", "chief", "president", "executive",
    "lead engineer", "team lead",
]

# Description-level phrases that signal a posting is actually AE/SDR-style
# manual outbound grind (cold calling, quota-driven dialing, manual
# follow-ups) even if the title looked like a GTM/growth role. Hard exclude
# (not just a tag) -- you asked for a small, high-quality list, and this is
# exactly the kind of role you don't want to do.
GRIND_RISK_KEYWORDS = [
    "cold calling", "cold call", "dials a day", "dials per day",
    "outbound calls per day", "quota", "ote", "commission-only",
    "door to door", "door-to-door", "manual linkedin", "linkedin outreach quota",
]

# Only used as a fallback when a source doesn't give us a clean title match
# but the description is available (RemoteOK, WWR).
DESCRIPTION_FALLBACK_KEYWORDS = [
    "gtm engineer", "growth engineer", "marketing automation engineer",
    "revops engineer",
]

# Hard exclude. You want the no-code/low-code end of "GTM Engineer" (Clay,
# Zapier, n8n, HubSpot/Salesforce workflows) -- not roles that are really
# software engineering with a GTM label on them. These phrases signal real
# programming depth is required.
HEAVY_CODE_SIGNALS = [
    "computer science degree", "cs degree", "bachelor's in computer science",
    "bs in computer science", "degree in computer science",
    "proficient in python", "proficient in java", "strong python",
    "software engineering experience", "backend development",
    "back-end development", "full stack development", "full-stack development",
    "build apis", "rest api development", "api development",
    "data structures and algorithms", "ship code to production",
    "write production code", "production-grade code",
    "computer science or related field", "years of software engineering",
]

# Hard exclude. Postings whose description states a years-of-experience
# requirement above this are dropped. A posting with NO stated requirement
# is kept (most genuinely junior/entry postings don't spell out a number at
# all). See filter.extract_min_years_required() -- best-effort text scan,
# not perfect, since job descriptions are free text.
MAX_YEARS_EXPERIENCE = 2

# RSS feed URLs for GTM/growth newsletters and Substacks you want scanned
# for hiring-announcement mentions (sources/newsletters.py). Most Substacks
# serve one at <publication>.substack.com/feed -- open the newsletter and
# check. Empty by default; add your own, e.g.:
#   NEWSLETTER_FEEDS = ["https://example.substack.com/feed"]
NEWSLETTER_FEEDS = []
