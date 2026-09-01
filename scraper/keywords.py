# Edit these lists to tune what counts as a match.
# Matching is case-insensitive, word-boundary matching against the job
# title (falling back to description only when a source gives us one --
# see filter.py). NEGATIVE_KEYWORDS always wins, even over a title hit.
#
# Mission: find EVERY company hiring for a GTM Engineer / growth-engineering
# / RevOps-engineering role, as a cold-outreach signal -- not a personal
# job-application filter. That's the key difference from the personal-use
# tool this was originally vendored from: there, seniority/years-of-
# experience/no-code-only/grind-risk were hard excludes because the target
# was "would I personally take this job." Here the target is "does this
# company need a GTM Engineer," so a senior/heavy-code/high-experience
# posting is just as good a signal as a junior one -- possibly better. Those
# restrictions were removed on request (2026) once real data showed they
# were silently cutting matches from ~570 postings/run down to ~4.

# -- STRICT default (2026-09-01, on request): GTM Engineer / Growth Engineer
# titles ONLY. Everything else (RevOps, sales leadership, marketing ops,
# demand gen, ...) was producing low-quality matches -- fewer, higher-quality
# results is the deliberate trade. Word-boundary matching means seniority
# prefixes still pass ("Senior GTM Engineer", "Growth Engineer II") -- the
# strictness is about the ROLE, not the level.
GTM_ENGINEER_KEYWORDS = [
    "gtm engineer", "growth engineer",
]
# NOTE: deliberately NOT included as bare phrases -- "automation engineer",
# "workflow engineer", "ai agent engineer" are generic terms used across
# network/DevOps/QA/manufacturing/game-AI engineering and produced heavy
# false-positive noise when tested live (e.g. "Network Automation Engineer",
# "QA Automation Engineer", "Legal Workflow Engineer", KRAFTON's game-AI
# "AI Agent Engineer"). Only qualified GTM/marketing/sales/revenue variants
# of these terms are kept above. This is a precision fix, unrelated to the
# seniority/experience question above -- kept as-is.

# ---------------------------------------------------------------------------
# PARKED lists below: no longer part of TITLE_KEYWORDS (strict default above).
# To widen the net again, add any of them back into TITLE_KEYWORDS at the
# bottom of this file.
# ---------------------------------------------------------------------------

# -- Broader technical-GTM titles (parked) --
ADJACENT_ENGINEER_KEYWORDS = [
    "revenue engineer",
    "marketing engineer", "martech engineer", "marketing automation engineer",
    "revops engineer", "revenue operations engineer", "sales automation engineer",
    "growth hacker", "no-code engineer", "no code engineer",
    "workflow automation specialist", "outbound automation",
    "growth ops engineer", "marketing ops engineer",
]

# -- Go-to-market / GTM (parked) --
GTM_KEYWORDS = [
    "gtm specialist", "gtm ops", "gtm associate", "gtm analyst",
    "gtm manager", "gtm lead", "head of gtm",
    "growth marketer", "growth associate", "growth analyst", "growth manager",
    "growth lead", "head of growth",
    "demand generation specialist", "demand generation manager", "demand gen",
    "marketing automation specialist", "marketing automation associate",
    "marketing automation manager", "performance marketer",
]

# -- RevOps / marketing ops (parked) --
REVOPS_KEYWORDS = [
    "revops", "rev ops", "revenue operations", "revenue operations manager",
    "marketing operations", "marketing ops", "sales operations analyst",
    "sales operations manager", "crm administrator", "crm specialist",
    "crm manager",
]

# -- Broad root terms (parked) --
BROAD_ROOT_KEYWORDS = [
    "growth engineering", "revenue operations",
]

# Strict default: GTM Engineer / Growth Engineer only. Widen by re-adding
# parked lists, e.g.:
#   TITLE_KEYWORDS = GTM_ENGINEER_KEYWORDS + ADJACENT_ENGINEER_KEYWORDS + ...
TITLE_KEYWORDS = GTM_ENGINEER_KEYWORDS

# Entry-level signal words -- informational tag only (Seniority Signal
# column in the jobs table), never a filter. Doesn't affect matching either
# way, it's just a label for you to see who publicly says "junior."
ENTRY_LEVEL_SIGNALS = [
    "junior", "jr", "entry level", "entry-level", "associate",
    "early career", "new grad", "graduate", "apprentice",
]

# Excludes a posting even if it also hits a TITLE_KEYWORDS match above.
# Phrase-level (not bare "engineer"/"developer"/"software") so that
# "GTM Engineer" / "Growth Engineer" / "Marketing Automation Engineer" pass
# through while pure software/eng roles that happen to mention "growth" or
# "gtm" in a description still get rejected. This one stays regardless of
# seniority policy -- a Backend Engineer role is never a GTM signal.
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

# Only used as a fallback when a source doesn't give us a clean title match
# but the description is available (RemoteOK, WWR).
DESCRIPTION_FALLBACK_KEYWORDS = [
    "gtm engineer", "growth engineer",
]

# RSS feed URLs for GTM/growth newsletters and Substacks you want scanned
# for hiring-announcement mentions (sources/newsletters.py). Most Substacks
# serve one at <publication>.substack.com/feed -- open the newsletter and
# check. Empty by default; add your own, e.g.:
#   NEWSLETTER_FEEDS = ["https://example.substack.com/feed"]
NEWSLETTER_FEEDS = []
