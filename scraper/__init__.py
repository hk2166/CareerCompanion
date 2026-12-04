"""Job scraper for early-career engineering roles.

Pulls postings from 15 sources (6 per-company ATS platforms + 8 job boards
including The Muse's pre-filtered Entry Level/Internship feed + HN "who is
hiring" + newsletters) and filters them down to internship / new-grad /
entry-level roles across five tracks -- software, AI/ML, data, robotics,
and startup -- matched to the candidate's five resumes.

Tune what counts as a match in `keywords.py`; the matching logic and the
role-track / seniority / location tagging live in `filter.py`.
"""
