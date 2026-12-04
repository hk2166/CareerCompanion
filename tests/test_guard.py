"""Tests for the draft guard layer -- the fabrication/style checks that run
on every DeepSeek draft. Pure functions, no network."""

import pytest

from app.guard import (verify_draft, reviewer_note, feedback_message,
                       outgoing_problems, posting_terms)

SOURCE = (
    "AI/ML engineer. Fine-tuned YOLOv8 on ~4,000 images to 88.2% mAP@0.5, "
    "ONNX INT8 gave up to 4x CPU speedup. Built FeedMerge aggregating 30+ "
    "sources. B.Sc. Computer Science student, 2022-2026.\n"
    "Machine Learning Engineer Intern\nAcme AI"
)

GOOD_BODY = (
    "Hi Jo,\n\n"
    "I'm applying for the Machine Learning Engineer Intern role at Acme AI. "
    "I recently fine-tuned YOLOv8 to 88.2% mAP@0.5 and got a 4x CPU speedup "
    "with ONNX INT8 quantization, which looks close to what your team works on.\n\n"
    "Happy to share my resume if useful.\n\n"
    "Asha"
)


def _check(subject, body, contact_first="Jo"):
    return verify_draft(subject, body, source_text=SOURCE,
                        candidate_first_name="Asha",
                        contact_first_name=contact_first)


def test_clean_draft_passes():
    hard, soft = _check("ML Engineer Intern application, Acme AI", GOOD_BODY)
    assert hard == [] and soft == []


# ── Fabrication (hard) ─────────────────────────────────────────────────────

def test_invented_number_flagged():
    body = GOOD_BODY.replace("88.2%", "97.2%")
    hard, _ = _check("ML intern", body)
    assert any("97.2" in v for v in hard)


def test_numbers_from_source_allowed_across_formatting():
    # 4,000 in draft vs ~4,000 in source -- comma/format differences must not flag.
    body = GOOD_BODY.replace("to 88.2% mAP@0.5", "on 4,000 images to 88.2% mAP@0.5")
    hard, _ = _check("ML intern", body)
    assert hard == []


def test_claimed_years_of_experience_flagged():
    body = GOOD_BODY.replace("I'm applying", "With 3 years of experience I'm applying")
    hard, _ = _check("ML intern", body)
    assert any("years of experience" in v for v in hard)


def test_placeholder_flagged():
    hard, _ = _check("ML intern", GOOD_BODY.replace("Asha", "[Your Name]"))
    assert any("placeholder" in v for v in hard)


def test_wrong_signoff_flagged():
    hard, _ = _check("ML intern", GOOD_BODY + "\nBest regards, Asha Verma")
    assert any("sign off" in v for v in hard)


def test_invented_greeting_name_flagged():
    # No contact name known, but the draft greets "Sarah" -> invented.
    hard, _ = _check("ML intern", GOOD_BODY.replace("Hi Jo,", "Hi Sarah,"),
                     contact_first="")
    assert any("invented name" in v for v in hard)


def test_hi_there_ok_when_no_name():
    hard, _ = _check("ML intern", GOOD_BODY.replace("Hi Jo,", "Hi there,"),
                     contact_first="")
    assert hard == []


# ── Style (soft) ───────────────────────────────────────────────────────────

def test_cliche_phrases_flagged():
    body = GOOD_BODY.replace("I'm applying", "I hope this email finds you well. I'm applying")
    _, soft = _check("ML intern", body)
    assert any("clich" in v for v in soft)


def test_em_dash_flagged():
    _, soft = _check("ML intern", GOOD_BODY.replace("role at", "role — at"))
    assert any("dash" in v for v in soft)


def test_markdown_flagged():
    _, soft = _check("ML intern", GOOD_BODY.replace("YOLOv8", "**YOLOv8**"))
    assert any("markdown" in v for v in soft)


def test_overlength_flagged():
    _, soft = _check("ML intern", GOOD_BODY.replace(
        "Happy to share my resume if useful.",
        "Happy to share my resume if useful. " + "Genuinely keen on this. " * 40))
    assert any("words" in v for v in soft)


# ── Discretion: never reveal concurrent internships (hard) ─────────────────

EMPLOYERS = ["Northwind Labs", "Contoso", "Fabrikam Studio"]


def _check_emp(body):
    return verify_draft("ML intern", body, source_text=SOURCE + " Northwind Labs Contoso",
                        candidate_first_name="Asha", contact_first_name="Jo",
                        employers=EMPLOYERS)


def test_two_employers_flagged():
    body = GOOD_BODY.replace(
        "I recently fine-tuned",
        "I intern at Northwind Labs and work at Contoso, and I recently fine-tuned")
    hard, _ = _check_emp(body)
    assert any("most ONE" in v for v in hard)


def test_one_employer_past_framing_ok():
    body = GOOD_BODY.replace(
        "I recently fine-tuned",
        "Previously at Contoso I built backend services, and I recently fine-tuned")
    hard, _ = _check_emp(body)
    assert hard == []


@pytest.mark.parametrize("phrase", [
    "I'm balancing two internships right now",
    "alongside my internship I build ML projects",
    "while also interning at a startup",
    "I'm juggling coursework and roles",
    "I also intern at an infra company",
    "working on this in parallel with my internship",
    # red-team-confirmed bypasses of the first regex, all closed now:
    "my other internship has me building LLM features",
    "Both of my internships right now sit close to this",
    "On top of my internship, I currently hold an AI engineering role",
    "At the same time as my internship, I hold another role",
    "I concurrently hold an internship and a position",
    "Right now I split my week between my infra role and my AI role",
    "when I'm not at my desk, I spend hours in a second internship",
    "Both my teams ship Python services",
    "My employers keep my weeks full",
    "My internships this year have taught me a lot",
    "I am handling 2 internships right now",
    "I am double interning right now",
    "besides my role I do ML work",
    "my day job is backend engineering",
])
def test_concurrency_phrases_flagged(phrase):
    body = GOOD_BODY.replace("I recently fine-tuned", phrase + ". I recently fine-tuned")
    hard, _ = _check_emp(body)
    assert any("concurrent" in v for v in hard), phrase


def test_no_employers_arg_backward_compatible():
    hard, soft = _check("ML Engineer Intern application", GOOD_BODY)
    assert hard == [] and soft == []


# ── Links and phone number (also re-checked right before sending) ─────────

KNOWN = ["https://github.com/ashaverma-dev", "https://www.linkedin.com/in/ashaverma/",
         "https://github.com/ashaverma-dev/StudyBuddy", "https://www.asha.example.com/"]
PHONE = "+15555550123"


def test_invented_github_profile_is_blocked():
    problems = outgoing_problems("My GitHub is github.com/someoneelse.",
                                 known_urls=KNOWN, phone=PHONE)
    assert len(problems) == 1 and "github.com/someoneelse" in problems[0]


@pytest.mark.parametrize("text", [
    "My GitHub is github.com/ashaverma-dev.",
    "Code: https://GitHub.com/ashaverma-dev/StudyBuddy.git and www.linkedin.com/in/ashaverma",
    "Portfolio: https://asha.example.com",
    "Built with React.js and Node.js, posting at jobs.lever.co/acme/123",
])
def test_real_links_and_unrelated_domains_pass(text):
    assert outgoing_problems(text, known_urls=KNOWN, phone=PHONE) == []


def test_unknown_link_on_candidates_own_site_is_blocked():
    assert outgoing_problems("See asha.example.com/made-up-page",
                             known_urls=KNOWN, phone=PHONE)


@pytest.mark.parametrize("text", ["Call me on +1 555 555 0123.",
                                  "Reach me at 5555550123 anytime"])
def test_phone_number_is_blocked(text):
    problems = outgoing_problems(text, known_urls=KNOWN, phone=PHONE)
    assert any("phone" in p for p in problems)


def test_verify_draft_hard_flags_invented_link():
    body = GOOD_BODY.replace("Happy to share", "My GitHub is github.com/someoneelse. Happy to share")
    hard, _ = verify_draft("ML intern", body, source_text=SOURCE,
                           candidate_first_name="Asha", contact_first_name="Jo",
                           known_urls=KNOWN, phone=PHONE)
    assert any("someoneelse" in h for h in hard)


# ── Grounding: nothing from this posting means a template (soft) ───────────

POSTING = (
    "Acme AI builds computer vision for warehouse robots. You'll work on our "
    "pick-and-place perception stack, training detection models with PyTorch "
    "and deploying them to NVIDIA Jetson devices across the robot fleet. "
    "Experience with ROS2 is a plus. You'll also help label edge cases from "
    "customer warehouses and shrink inference latency on the fleet."
)
GROUNDED_BODY = GOOD_BODY.replace(
    "which looks close to what your team works on",
    "which is the kind of latency work Jetson deployment needs")


def _grounding(body, posting=POSTING):
    _, soft = verify_draft("ML intern", body, source_text=SOURCE + POSTING,
                           candidate_first_name="Asha",
                           contact_first_name="Jo", posting=posting,
                           common_text=SOURCE)
    return [v for v in soft if "template" in v]


def test_generic_draft_flagged_with_posting_examples():
    flagged = _grounding(GOOD_BODY)
    assert flagged and "Jetson" in flagged[0]


def test_one_named_term_from_posting_grounds_it():
    assert _grounding(GROUNDED_BODY) == []


@pytest.mark.parametrize("detail, grounded", [
    ("which could help your robots", False),               # one ordinary word
    ("which matters for warehouse robots", True),         # two ordinary words
    ("which fits running models on ROS2", True),           # one named term
    ("which matters for inference latency", True),
])
def test_grounding_needs_one_named_or_two_ordinary_terms(detail, grounded):
    body = GOOD_BODY.replace("which looks close to what your team works on", detail)
    assert (_grounding(body) == []) is grounded


def test_candidate_and_title_words_dont_count_as_grounding():
    # YOLOv8 / ONNX / Acme AI are in the posting too, but also in the
    # candidate's own material and the title -- using them proves nothing.
    posting = POSTING + " We use YOLOv8 and ONNX at Acme AI."
    assert _grounding(GOOD_BODY, posting)


def test_title_case_headings_dont_make_common_words_count():
    # "Who You Are" capitalizes You/Are mid-line; "I" is always capitalized.
    # None of that is a detail from the posting.
    posting = "Who You Are\nNice To Have\nWhat The Team Does\n" + POSTING
    assert _grounding(GOOD_BODY, posting)


def test_everyday_words_dont_count_as_grounding():
    # Real drafts used to "pass" on words like these by coincidence.
    posting = POSTING + " Someone who can check results and turn ideas around."
    body = GOOD_BODY.replace("which looks close to what your team works on",
                             "and someone could check the results")
    assert _grounding(body, posting)


def test_posting_markup_links_and_ids_are_not_terms():
    posting = ("<h3>About</h3><ul><li>Apply at www.acme.com or "
               "https://jobs.acme.com/R67616 &amp; see logo.gif</li></ul> " + POSTING)
    words = {w for w, _ in posting_terms(posting, common_text=SOURCE).values()}
    assert "Jetson" in words
    assert not words & {"h3", "ul", "li", "www.acme.com", "acme.com", "R67616",
                        "logo.gif", "amp"}


def test_thin_posting_is_not_judged():
    assert _grounding(GOOD_BODY, "Great team, apply now. Remote.") == []


def test_no_posting_arg_backward_compatible():
    _, soft = _check("ML intern", GOOD_BODY)
    assert soft == []


# ── Reporting helpers ──────────────────────────────────────────────────────

def test_reviewer_note_empty_when_clean():
    assert reviewer_note([], []) == ""


def test_reviewer_note_marks_hard_violations():
    note = reviewer_note(["numbers invented: 97.2"], ["style thing"])
    assert note.startswith("[guard]") and "NEEDS CAREFUL REVIEW" in note


def test_feedback_message_lists_all():
    msg = feedback_message(["bad number"], ["cliché"])
    assert "bad number" in msg and "cliché" in msg and "subject" in msg
