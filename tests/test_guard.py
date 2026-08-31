"""Tests for the draft guard layer -- the fabrication/style checks that run
on every DeepSeek draft. Pure functions, no network."""

import pytest

from app.guard import verify_draft, reviewer_note, feedback_message

SOURCE = (
    "AI/ML engineer. Fine-tuned YOLOv8 on ~4,000 images to 91.4% mAP@0.5, "
    "ONNX INT8 gave up to 4x CPU speedup. Built LiveSync aggregating 48+ "
    "sources. B.Tech AI/ML student, 2024-2028.\n"
    "Machine Learning Engineer Intern\nAcme AI"
)

GOOD_BODY = (
    "Hi Jo,\n\n"
    "I'm applying for the Machine Learning Engineer Intern role at Acme AI. "
    "I recently fine-tuned YOLOv8 to 91.4% mAP@0.5 and got a 4x CPU speedup "
    "with ONNX INT8 quantization, which looks close to what your team works on.\n\n"
    "Happy to share my resume if useful.\n\n"
    "Hemant"
)


def _check(subject, body, contact_first="Jo"):
    return verify_draft(subject, body, source_text=SOURCE,
                        candidate_first_name="Hemant",
                        contact_first_name=contact_first)


def test_clean_draft_passes():
    hard, soft = _check("ML Engineer Intern application, Acme AI", GOOD_BODY)
    assert hard == [] and soft == []


# ── Fabrication (hard) ─────────────────────────────────────────────────────

def test_invented_number_flagged():
    body = GOOD_BODY.replace("91.4%", "97.2%")
    hard, _ = _check("ML intern", body)
    assert any("97.2" in v for v in hard)


def test_numbers_from_source_allowed_across_formatting():
    # 4,000 in draft vs ~4,000 in source -- comma/format differences must not flag.
    body = GOOD_BODY.replace("to 91.4% mAP@0.5", "on 4,000 images to 91.4% mAP@0.5")
    hard, _ = _check("ML intern", body)
    assert hard == []


def test_claimed_years_of_experience_flagged():
    body = GOOD_BODY.replace("I'm applying", "With 3 years of experience I'm applying")
    hard, _ = _check("ML intern", body)
    assert any("years of experience" in v for v in hard)


def test_placeholder_flagged():
    hard, _ = _check("ML intern", GOOD_BODY.replace("Hemant", "[Your Name]"))
    assert any("placeholder" in v for v in hard)


def test_wrong_signoff_flagged():
    hard, _ = _check("ML intern", GOOD_BODY + "\nBest regards, Hemant Yadav")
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

EMPLOYERS = ["InboxKit", "GPU.NET", "The MA Studio"]


def _check_emp(body):
    return verify_draft("ML intern", body, source_text=SOURCE + " InboxKit GPU.NET",
                        candidate_first_name="Hemant", contact_first_name="Jo",
                        employers=EMPLOYERS)


def test_two_employers_flagged():
    body = GOOD_BODY.replace(
        "I recently fine-tuned",
        "I intern at InboxKit and work at GPU.NET, and I recently fine-tuned")
    hard, _ = _check_emp(body)
    assert any("most ONE" in v for v in hard)


def test_one_employer_past_framing_ok():
    body = GOOD_BODY.replace(
        "I recently fine-tuned",
        "Previously at GPU.NET I built backend services, and I recently fine-tuned")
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


# ── Reporting helpers ──────────────────────────────────────────────────────

def test_reviewer_note_empty_when_clean():
    assert reviewer_note([], []) == ""


def test_reviewer_note_marks_hard_violations():
    note = reviewer_note(["numbers invented: 97.2"], ["style thing"])
    assert note.startswith("[guard]") and "NEEDS CAREFUL REVIEW" in note


def test_feedback_message_lists_all():
    msg = feedback_message(["bad number"], ["cliché"])
    assert "bad number" in msg and "cliché" in msg and "subject" in msg
