"""The drafter wires the grounding check in: a templated first draft gets the
'nothing from this posting' feedback on its retry, and a grounded retry
comes out with no reviewer note. The LLM is faked -- no network."""

from app import drafter, llm, memory, resume

POSTING = (
    "We build cold-chain telematics for trucking fleets. Reefer sensors on "
    "each trailer stream temperatures into our pipeline, and you'll own the "
    "anomaly alerts dispatchers see when a load starts warming. You'll work "
    "with dispatchers, shippers and carriers to cut spoiled loads."
)
TEMPLATE = ("Hi Jo,\n\nI'm applying for the Software Engineer Intern role at "
            "Frostline. I've attached my resume and would love to chat.\n\nHemant")
GROUNDED = ("Hi Jo,\n\nI'm applying for the Software Engineer Intern role at "
            "Frostline. The reefer anomaly alerts for dispatchers caught my eye. "
            "I've attached my resume and would love to chat.\n\nHemant")


def test_template_draft_is_retried_with_grounding_feedback(monkeypatch):
    calls = []

    def fake_llm(*, system, messages, schema, max_tokens):
        calls.append(messages[-1]["content"])
        return schema(subject="Software Engineer Intern, Frostline",
                      body=TEMPLATE if len(calls) == 1 else GROUNDED)

    monkeypatch.setattr(llm, "complete_structured", fake_llm)
    monkeypatch.setattr(llm, "active_model", lambda: "fake")
    monkeypatch.setattr(memory, "load_memory", lambda: "")
    monkeypatch.setattr(resume, "load", lambda: (resume.load_seed(), "seed"))

    subject, body, _, note = drafter.draft_email(
        contact={"full_name": "Jo Park", "persona": "cto"},
        company={"name": "Frostline"},
        job={"title": "Software Engineer Intern", "description": POSTING,
             "role_category": "dev"},
        settings=None)

    assert len(calls) == 2
    assert "template" in calls[1] and "reefer" in calls[1].lower()
    assert body == GROUNDED and note == ""
