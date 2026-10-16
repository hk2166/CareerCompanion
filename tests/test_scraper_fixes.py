"""Regressions: remote tagging, email extraction, date/uid normalization."""

import pytest

from scraper.contact import extract_contact_email
from scraper.filter import extract_min_years_required, location_signal
from scraper.sources.util import normalize_date, valid_uid


def test_description_words_dont_tag_onsite_job_remote():
    desc = "You will build distributed systems. This role is not remote."
    assert location_signal("San Francisco, CA", "Software Engineer", desc) == ""


def test_description_used_when_location_missing():
    assert location_signal("", "", "We are a fully remote team") == "remote"


def test_en_dash_year_range_uses_lower_bound():
    assert extract_min_years_required("3–5 years of experience") == 3


@pytest.mark.parametrize("text,expected", [
    ("Send your CV to jobs@acme.com.", "jobs@acme.com"),
    ('<img src="logo@2x.png"> apply at hr@acme.io', "hr@acme.io"),
])
def test_contact_email(text, expected):
    assert extract_contact_email(text) == expected


@pytest.mark.parametrize("value,expected", [
    (1727600000, "2024-09-29T08:53:20+00:00"),
    ("1727600000000", "2024-09-29T08:53:20+00:00"),
    ("Mon, 29 Sep 2025 10:00:00 +0000", "2025-09-29T10:00:00+00:00"),
    ("2025-09-29T10:00:00Z", "2025-09-29T10:00:00+00:00"),
    (None, ""),
])
def test_normalize_date(value, expected):
    assert normalize_date(value) == expected


@pytest.mark.parametrize("uid,ok", [
    ("lever:None", False), ("wwr:", False), ("", False), ("lever:abc", True),
])
def test_valid_uid(uid, ok):
    assert valid_uid(uid) is ok
