"""Tests for the early-career engineering filter.

The filter is pure and deterministic and the whole quality of the tool rides
on it, so this is the highest-value place to have tests. Run from the repo
root:  python3 -m pytest -q
"""

import pytest

from scraper.filter import (
    matches, role_category, seniority_signal, location_signal,
    extract_min_years_required,
)


# ── matches(): roles the candidate should see ─────────────────────────────────────
MATCHING_TITLES = [
    "Software Engineer Intern",
    "SDE Intern",
    "Backend Developer Intern",
    "Machine Learning Engineer",
    "AI Engineer (New Grad)",
    "Junior Data Scientist",
    "Data Analyst",
    "Robotics Software Engineer",
    "Embedded Systems Intern",
    "Computer Vision Intern",
    "Full Stack Developer",
    "Associate Software Engineer",
    "Graduate Engineer Trainee",
    "Founding Engineer",
    "Python Developer",
]


@pytest.mark.parametrize("title", MATCHING_TITLES)
def test_matches_target_roles(title):
    assert matches(title, "") is True


# ── matches(): roles the candidate should NOT see ─────────────────────────────────
REJECTED_TITLES = [
    "Senior Software Engineer",
    "Staff Machine Learning Engineer",
    "Principal Engineer",
    "Engineering Manager",
    "Tech Lead",
    "Software Engineer III",
    "Software Architect",
    "Sales Engineer",
    "Solutions Engineer",
    "QA Engineer",
    "Test Engineer",
    "Product Manager",
    "Program Manager",
    "UX Designer",
    "Account Executive",
    "Technical Recruiter",
    "GTM Engineer",          # the old mission -- must be out now
    "Growth Marketer",
    "Marketing Manager",
]


@pytest.mark.parametrize("title", REJECTED_TITLES)
def test_rejects_off_target_roles(title):
    assert matches(title, "") is False


# ── Years-of-experience cap (MAX_YEARS_EXPERIENCE = 3) ─────────────────────
def test_years_cap_keeps_low_and_unspecified():
    assert matches("Backend Developer", "Looking for 0-2 years of experience") is True
    assert matches("Backend Developer", "3 years experience preferred") is True   # == cap
    assert matches("Backend Developer", "") is True                                # no number


def test_years_cap_drops_high():
    assert matches("Backend Developer", "Requires 5+ years of experience") is False
    assert matches("Machine Learning Engineer", "8 years experience in ML") is False


def test_min_years_ignores_non_experience_years():
    # "10 years" here is about the company, not a requirement.
    assert extract_min_years_required("A 10 year old company hiring interns") is None
    assert extract_min_years_required("Need 4 years experience") == 4
    assert extract_min_years_required("2-4 years experience required") == 2


# ── Description fallback (sources with no clean title) ─────────────────────
def test_description_fallback():
    # Title alone wouldn't match; the description carries a strong phrase.
    assert matches("Exciting opportunity at Acme",
                   "We are hiring a software engineer intern to join us") is True
    assert matches("Exciting opportunity at Acme",
                   "Join our growth marketing team") is False


# ── role_category(): job -> resume track ───────────────────────────────────
@pytest.mark.parametrize("title,expected", [
    ("Machine Learning Engineer", "ai_ml"),
    ("Computer Vision Intern", "ai_ml"),
    ("Data Analyst", "data"),
    ("Junior Data Scientist", "data"),
    ("Robotics Software Engineer", "robotics"),
    ("Embedded Systems Intern", "robotics"),
    ("Founding Engineer", "startup"),
    ("Backend Developer", "dev"),
    ("Software Engineer Intern", "dev"),
])
def test_role_category(title, expected):
    assert role_category(title, "") == expected


def test_role_category_defaults_to_dev():
    assert role_category("Some Unlabeled Engineer Role", "") == "dev"


# ── seniority_signal(): tag only ───────────────────────────────────────────
def test_seniority_signal():
    assert seniority_signal("Software Engineer Intern") == "internship"
    assert seniority_signal("Junior Data Scientist") == "entry/new-grad"
    assert seniority_signal("Graduate Engineer Trainee") == "entry/new-grad"
    assert seniority_signal("Machine Learning Engineer") == ""


# ── location_signal(): tag only ────────────────────────────────────────────
@pytest.mark.parametrize("location,expected", [
    ("Remote", "remote"),
    ("Bengaluru, India", "india"),
    ("Pune", "india"),
    ("Remote - India", "remote (india)"),
    ("London, UK", ""),
    ("", ""),
])
def test_location_signal(location, expected):
    assert location_signal(location, "", "") == expected
