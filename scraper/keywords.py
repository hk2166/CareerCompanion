# Edit these lists to tune what counts as a match.
# Matching is case-insensitive, word-boundary matching against the job
# title (falling back to description only when a source gives us one --
# see filter.py). SENIORITY_NEGATIVE_KEYWORDS always win, even over a
# title hit.
#
# Mission: early-career (internship / new-grad / entry-level / junior)
# ENGINEERING roles for the candidate -- an early-career engineer who applies
# across five tracks, each with its own resume:
#     dev       -> software / backend / frontend / full-stack (Resume-Dev)
#     ai_ml     -> ML / AI / computer-vision / LLM / NLP       (Resume-AI&ML)
#     data      -> data science / data analyst / data eng      (Resume-Data)
#     robotics  -> robotics / perception / embedded / autonomy (Resume-Robotics)
#     startup   -> founding / product / generalist builder     (ResumeStartup)
#
# The old GTM-Engineer taxonomy this replaced is gone on purpose: it targeted
# growth/revops/marketing roles, which are the opposite of what the candidate applies
# to. Keep this list honest to the resumes -- every term here should be a role
# he'd actually send an application for.

# ── Role tracks ────────────────────────────────────────────────────────────
# Each track's keywords double as (a) match signals and (b) the way a posting
# gets tagged with the resume that fits it best (see filter.role_category).
# Keep phrases specific enough that a bare word like "engineer" never matches
# on its own -- that produced huge false-positive noise in testing.

DEV_KEYWORDS = [
    "software engineer", "software developer", "software development engineer",
    "sde", "sde intern", "sde 1", "sde-1", "sde i",
    "backend engineer", "back end engineer", "back-end engineer",
    "backend developer", "backend web developer",
    "frontend engineer", "front end engineer", "front-end engineer",
    "frontend developer", "front end developer", "ui engineer",
    "full stack engineer", "full-stack engineer", "fullstack engineer",
    "full stack developer", "full-stack developer", "fullstack developer",
    "web developer", "web development", "application developer",
    "application engineer", "api developer", "api engineer",
    "python developer", "python engineer", "javascript developer",
    "typescript developer", "react developer", "node developer",
    "node.js developer", "mern developer", "mern stack developer",
    "associate software engineer", "software engineer trainee",
    "graduate engineer trainee", "member of technical staff",
    "devops engineer", "cloud engineer", "platform engineer",
    "site reliability engineer",
]

AI_ML_KEYWORDS = [
    "machine learning engineer", "ml engineer", "ml intern",
    "machine learning intern", "machine learning developer",
    "ai engineer", "ai developer", "ai intern", "ai/ml engineer",
    "ai ml engineer", "applied ml engineer", "applied scientist",
    "applied ai engineer", "deep learning engineer", "deep learning intern",
    "computer vision engineer", "computer vision intern", "cv engineer",
    "nlp engineer", "nlp intern", "llm engineer", "generative ai engineer",
    "gen ai engineer", "genai engineer", "ai research engineer",
    "machine learning research", "ml research", "mlops engineer",
    "ml ops engineer", "ai automation engineer", "prompt engineer",
]

DATA_KEYWORDS = [
    "data scientist", "data science intern", "data science", "data analyst",
    "data analytics intern", "data analytics", "analytics engineer",
    "data engineer", "data engineering intern", "junior data scientist",
    "business intelligence analyst", "bi analyst", "bi developer",
    "analytics analyst", "quantitative analyst", "research analyst",
    "machine learning data", "data science engineer",
]

ROBOTICS_KEYWORDS = [
    "robotics engineer", "robotics software engineer", "robotics intern",
    "robotics developer", "perception engineer", "perception intern",
    "autonomy engineer", "autonomous systems engineer", "slam engineer",
    "controls engineer", "control systems engineer", "motion planning engineer",
    "embedded engineer", "embedded software engineer", "embedded systems engineer",
    "embedded systems", "embedded developer", "embedded software developer",
    "embedded intern", "embedded software intern", "firmware engineer", "firmware intern",
    "ros developer", "ros engineer", "mechatronics engineer",
    "computer vision robotics",
]

STARTUP_KEYWORDS = [
    "founding engineer", "founding software engineer", "founding ai engineer",
    "product engineer", "forward deployed engineer", "member of technical staff",
    "generalist engineer", "full stack ai engineer",
]

# All positive title signals, flattened. A posting must hit one of these in
# its title (or a DESCRIPTION_FALLBACK_KEYWORDS phrase in its description) to
# be considered at all.
TITLE_KEYWORDS = (
    DEV_KEYWORDS + AI_ML_KEYWORDS + DATA_KEYWORDS
    + ROBOTICS_KEYWORDS + STARTUP_KEYWORDS
)

# Track -> keyword list, in priority order. First track whose keywords match
# the title wins the resume assignment, so the more specific tracks come first
# ("Robotics Software Engineer" should land on robotics, not dev). See
# filter.role_category and app/profiles.py.
ROLE_TRACKS = [
    ("robotics", ROBOTICS_KEYWORDS),
    ("ai_ml", AI_ML_KEYWORDS),
    ("data", DATA_KEYWORDS),
    ("startup", STARTUP_KEYWORDS),
    ("dev", DEV_KEYWORDS),
]

# ── Seniority ──────────────────────────────────────────────────────────────
# Explicit early-career signals -- used to TAG a match (Seniority Signal
# column) and, softly, to prioritise. Most good entry roles don't spell these
# out, so a hit is a bonus, never a requirement.
INTERNSHIP_SIGNALS = [
    "intern", "internship", "co-op", "co op", "coop", "summer intern",
    "industrial trainee", "apprentice", "apprenticeship", "working student",
]
ENTRY_LEVEL_SIGNALS = [
    "junior", "jr", "entry level", "entry-level", "associate", "trainee",
    "graduate", "new grad", "new graduate", "early career", "campus",
    "university grad", "fresher", "sde 1", "sde-1", "sde i", "grad engineer",
]

# Hard exclude, even over a title hit. This is what keeps senior/leadership
# roles out of a list meant for a student. "manager" and "lead" are here on
# purpose -- an Engineering Manager or Tech Lead is not an entry role.
SENIORITY_NEGATIVE_KEYWORDS = [
    "senior", "sr", "snr", "staff", "principal", "distinguished",
    "lead", "team lead", "tech lead", "architect", "manager", "director",
    "vp", "vice president", "head of", "chief", "president", "cto", "ceo",
    "iii", "iv",  # Engineer III / IV -- mid-to-senior levels
    "10+ years", "expert",
]

# Hard exclude (phrase-level), even over a title hit. These are roles that
# share words with the candidate's targets ("engineer", "developer") but aren't ones
# he applies for -- customer-facing, QA/ops, IT-support, design, and PM tracks.
# Phrase-level on purpose: "sales engineer" is out, but "Software Engineer,
# Sales Platform" still passes (it never contains the phrase "sales engineer").
NEGATIVE_KEYWORDS = [
    "sales engineer", "solutions engineer", "solution engineer",
    "pre-sales engineer", "presales engineer", "sales development",
    "account executive", "business development", "customer success",
    "support engineer", "technical support", "it support", "help desk",
    "helpdesk", "implementation engineer", "professional services",
    "field engineer", "recruiter", "technical recruiter", "talent",
    "qa engineer", "quality assurance", "test engineer", "sdet", "tester",
    "network engineer", "system administrator", "sysadmin", "database administrator",
    "technical writer", "scrum master", "project manager", "product manager",
    "program manager", "designer", "ux researcher", "marketing", "salesforce administrator",
]

# Only used as a fallback when a source gives us no clean title match but a
# description is available (RemoteOK, WWR, Remotive). Kept to strong,
# unambiguous role phrases so a description that merely mentions "python"
# doesn't pull in an unrelated posting.
DESCRIPTION_FALLBACK_KEYWORDS = [
    "software engineer intern", "software engineering intern",
    "machine learning intern", "data science intern", "data analyst intern",
    "ai engineer intern", "robotics intern", "embedded systems intern",
    "backend engineer intern", "frontend engineer intern",
    "full stack intern", "sde intern", "new grad software engineer",
    "entry level software engineer", "junior software engineer",
    "junior data scientist", "junior machine learning engineer",
]

# Hard exclude. A stated experience requirement above this drops the posting.
# A posting with NO stated number is kept -- most genuine intern/entry roles
# never print one. Set to 3 (not 2) so "1-3 years" junior roles survive; see
# filter.extract_min_years_required.
MAX_YEARS_EXPERIENCE = 3

# ── Location vocabulary ────────────────────────────────────────────────────
# Used to TAG a posting's location (remote / india / both) so the dashboard
# and the optional location filter can reason about it. Tagging never drops a
# posting by itself -- see filter.location_signal and the LOCATION_MODE toggle
# wired through app/pipeline.py.
REMOTE_SIGNALS = [
    # No bare "anywhere"/"distributed": "build distributed systems" is not a
    # remote signal.
    "remote", "work from home", "wfh", "work from anywhere",
    "distributed team", "fully remote", "remote-first", "remote first",
]
INDIA_SIGNALS = [
    "india", "bengaluru", "bangalore", "hyderabad", "pune", "mumbai",
    "delhi", "new delhi", "gurgaon", "gurugram", "noida", "chennai",
    "kolkata", "ahmedabad", "remote india", "remote - india", "ncr",
]

# RSS feed URLs for engineering / startup hiring newsletters and Substacks to
# scan for hiring-announcement mentions (sources/newsletters.py). Empty by
# default; add your own, e.g. ["https://example.substack.com/feed"].
NEWSLETTER_FEEDS = []
