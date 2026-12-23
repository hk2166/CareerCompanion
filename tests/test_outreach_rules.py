"""Rules for first emails: no student status, plain subjects, one question."""

import pytest

from app import drafter, guard, sender

BODY = "Hi Jo,\n\nI built a job feed parser. {}\n\nAsha"


def _soft(subject="Backend Engineer", text=""):
    _, soft = guard.verify_draft(subject, BODY.format(text), source_text="",
                                 candidate_first_name="Asha",
                                 contact_first_name="Jo")
    return soft


@pytest.mark.parametrize("text", [
    "I'm a student.",
    "I’m a final-year computer science student at Example University.",
    "I am currently an undergrad.",
    "I'm in my final year.",
    "I'm a third-year CS major.",
    "As a CS student, I built a parser.",
    "I built this as a student.",
    "My name is Asha, a computer science student.",
    "Final-year CS student here.",
    "I built it during my undergrad.",
    "I'm pursuing a B.Tech in computer science.",
    "I'm working towards my degree.",
])
def test_own_student_status_is_blocked(text):
    assert guard.outgoing_problems(text, known_urls=[]) == [guard.ACADEMIC_WARNING]
    hard, _ = guard.verify_draft("Backend Engineer", BODY.format(text),
                                 source_text="", candidate_first_name="Asha",
                                 contact_first_name="Jo")
    assert guard.ACADEMIC_WARNING in hard


@pytest.mark.parametrize("text", [
    "How does your platform for students handle grading?",
    "I'm building a tool for every student in a class.",
    "I'm an engineer who built student dashboards.",
    "Can a teacher log in as a student to check a lesson?",
    "You help people pursuing a degree find funding.",
    "Your first-year retention work is the part I'd ask about.",
    "I'm applying for the Software Engineer Intern role.",
])
def test_talking_about_other_students_is_allowed(text):
    assert guard.outgoing_problems(text, known_urls=[]) == []


def test_send_check_blocks_own_status_but_not_a_student_product(monkeypatch):
    monkeypatch.setattr(drafter, "outgoing_rules", lambda job=None, data=None: ([], ""))
    draft = {"job_id": None, "subject": "Backend Engineer"}
    assert sender.outgoing_problems({**draft, "body": "I'm a CS student."})
    assert not sender.outgoing_problems({**draft, "body": "Your app for students."})


@pytest.mark.parametrize("subject", [
    "", "Backend Engineer: I love APIs", "Backend Engineer | Asha",
    "Quick question", "Engineer who built a job feed",
    "CS student applying for Backend Engineer", "Note from a CS student",
])
def test_pitch_subjects_are_flagged(subject):
    assert any("subject without a pitch" in v for v in _soft(subject))


@pytest.mark.parametrize("subject", [
    "Backend Engineer", "Software Engineer Intern, Frostline",
    "Frontend Engineer, Student Platform",
])
def test_plain_role_subjects_pass(subject):
    assert _soft(subject) == []


def test_only_one_question():
    assert _soft(text="Which queue do you use?") == []
    assert any("only one specific question" in v
               for v in _soft(text="Which queue do you use? Is it Kafka?"))


def test_invented_number_in_subject_is_flagged():
    hard, _ = guard.verify_draft("Backend Engineer 97", BODY.format(""), source_text="",
                                 candidate_first_name="Asha", contact_first_name="Jo")
    assert any("97" in v for v in hard)


@pytest.mark.parametrize("headline,shown", [
    ("Final-year CS student who builds data tools", False),
    ("Engineer who builds data tools", True),
])
def test_student_headline_is_left_out_of_the_prompt(headline, shown):
    prompt = drafter.build_prompt(contact={}, company={"name": "Frostline"}, job=None,
                                  profile={"name": "Asha", "headline": headline},
                                  track_label="Backend")
    assert (headline in prompt) is shown
