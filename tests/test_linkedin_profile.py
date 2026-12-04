"""Who qualifies: a finished degree and at least a year of real work, read from
profile text in LinkedIn's format (synthetic people, real layout)."""

from datetime import datetime

import pytest

from scraper import linkedin_profile as lp

NOW = datetime(2026, 10, 21)

VETERAN_EXP = """Experience

Founder & CEO

Acme Labs · Full-time

Jan 2025 - Present · 1 yr 10 mos

Pune, Maharashtra, India · Remote

With 25+ years since 2001 - 2020 at big companies, I now help founders.

Director – Innovation Lab

BigCo · Full-time

Jun 2014 - Dec 2024 · 10 yrs 7 mos

United States · Hybrid"""

VETERAN_EDU = """Education

Nagpur University

Master of Business Administration - MBA, IT Management

Aug 1999 – Aug 2001

Grade: First division

Nagpur University

Bachelor of Engineering - BE, Computer Science

Jul 1995 – Jul 1999

Show all 3 educations"""

YOUNG_EXP = """Experience

Co-Founder

Startup

Jun 2026 - Present · 5 mos

Robotics team

Carmaker

2026 – 2026

Software Engineer Intern

Scale Co

Oct 2025 · 1 mo

Research

University

2024 – 2024"""


def test_counts_real_roles_and_ignores_years_in_descriptions():
    assert lp.experience_months(VETERAN_EXP, NOW) == 22 + 127


def test_internships_dont_count_and_year_only_dates_count_narrowly():
    # 5 months as co-founder (Jun-Oct 2026); "2026 – 2026" is read as one month, which
    # falls inside that span; "2024 – 2024" adds one more. The internship is ignored.
    assert lp.experience_months(YOUNG_EXP, NOW) == 6


def test_overlapping_roles_are_merged():
    text = "A\n\nX\n\nJan 2024 - Dec 2024 · 1 yr\n\nB\n\nY\n\nJun 2024 - Mar 2025 · 10 mos"
    assert lp.experience_months(text, NOW) == 15


@pytest.mark.parametrize("edu, expected", [
    (VETERAN_EDU, [("Master", 2001, True), ("Bachelor", 1999, True)]),
    ("Education\n\nExample University\n\nBachelor of Technology - BTech, AI\n\n2024 - 2028", [("Bachelor", 2028, False)]),
    ("Education\n\nIIT\n\nB.Tech, CSE\n\n2022 - 2026", [("B.Tech", 2026, True)]),   # ended this summer
    ("Education\n\nHigh School\n\nHigh School Diploma\n\n2018 - 2020", []),
    ("Education\n\nSF State\n\nComputer Science", []),
    # no dates at all: counted as finished (students nearly always show an end year)
    ("Education\n\nSan Jose State\n\nBachelor of Science, Computer Science\n\nCity School\n\nHigh School Diploma",
     [("Bachelor", None, True)]),
    ("Education\n\nX\n\nActivities and societies: B.A. club, debate\n\n2010 - 2014", []),
    ("Education\n\nAjou University\n\nDivision of Media, Information & Technology\n\n2002 – 2009\n\nGraphic Design",
     [("University", 2009, True)]),
    ("Education\n\nIIT Delhi\n\nComputer Science\n\n2023 – 2027", [("University", 2027, False)]),
    ("Education\n\nStanford University\n\nSummer program\n\n2024 – 2024", []),
    ("Education\n\nDPS Senior Secondary School\n\nScience\n\n2016 – 2020", []),
])
def test_degrees(edu, expected):
    assert lp.degrees(edu, NOW) == expected


def test_assess_reasons():
    ok = lp.assess(VETERAN_EXP, VETERAN_EDU, now=NOW)
    assert ok["ok"] and ok["note"] == "12 yrs 5 mos experience · Master 2001"
    still = lp.assess(VETERAN_EXP, "Education\n\nX\n\nBachelor of Technology\n\n2024 - 2028", now=NOW)
    assert not still["ok"] and still["note"] == "still studying (Bachelor, ends 2028)"
    young = lp.assess(YOUNG_EXP, VETERAN_EDU, now=NOW)
    assert not young["ok"] and young["note"] == "only 6 mos of experience (internships not counted)"
    assert lp.assess(VETERAN_EXP, "", now=NOW)["note"] == "no finished degree shown on the profile"


@pytest.mark.parametrize("headline, hint", [
    ("B.Tech CSE Student | React", 'headline says "Student"'),
    ("SDE Intern @X", 'headline says "Intern"'),
    ("Founder | NIT '27", "headline shows graduation in 2027"),
    ("Building UnDate | NUS ’26", ""),   # graduated in mid-2026
    ("Founder & CEO @ Acme | Ex-IBM", ""),
])
def test_student_hint(headline, hint):
    assert lp.student_hint(headline, NOW) == hint
