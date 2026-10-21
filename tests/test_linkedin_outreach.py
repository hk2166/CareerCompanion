"""LinkedIn outreach: email lookup order, DM format and guard, review queue,
part-by-part sending with history, one-button outreach, live view."""

import asyncio
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import enrich, llm, main
from app import linkedin_outreach as outreach
from scraper import linkedin_browser as lb
from scraper import linkedin_messenger as messenger
from scraper import linkedin_scraper as li


@pytest.fixture
def tmp_out(tmp_path, monkeypatch):
    monkeypatch.setattr(li, "OUT_DIR", tmp_path)
    monkeypatch.setattr(li, "OUT_CSV", tmp_path / "linkedin_connections.csv")
    monkeypatch.setattr(lb, "DATA_DIR", tmp_path)
    monkeypatch.setattr(lb, "SESSION_FILE", tmp_path / "linkedin_session.json")
    monkeypatch.setattr(outreach, "QUEUE_FILE", tmp_path / "linkedin_messages.json")
    monkeypatch.setattr(outreach, "SETTINGS_FILE", tmp_path / "linkedin_outreach.json")
    return tmp_path


def _row(slug, headline, name):
    return {"name": name, "headline": headline, "connected": "Connected on October 3, 2026",
            "profile_url": f"https://www.linkedin.com/in/{slug}/"}


def _url(slug):
    return f"https://www.linkedin.com/in/{slug}/"


def _queue(**items):
    outreach._write_queue({
        _url(slug): {
            "name": slug.title() + " Person", "headline": "Founder at X", "company": slug,
            "role": "founder", "profile_url": _url(slug),
            "message": f"Hi {slug}\n\nBuilt a thing.\n\nOpen to a call?", "status": status,
            "guard_note": "", "model": "m", "error": "", "drafted_at": "2026-10-21T10:00:00",
            "approved_at": f"2026-10-21T10:0{n}:00" if status != "draft" else None,
            "sent_at": None, "parts_sent": 0, "history": [], "thread_before": "",
        } for n, (slug, status) in enumerate(items.items())})


class _FakeSession:
    async def __aenter__(self):
        return object(), object()

    async def __aexit__(self, *exc):
        return False


@pytest.fixture
def fake_browser(monkeypatch):
    async def nothing(*a):
        pass
    monkeypatch.setattr(lb, "session", lambda **kw: _FakeSession())
    monkeypatch.setattr(messenger, "close_chat", nothing)
    monkeypatch.setattr(messenger, "idle", nothing)


@pytest.mark.parametrize("name, parts", [
    ("Vijay Kawale ⚡️", ("Vijay", "Kawale")),
    ("Chilumuru Sreekethana Reddy", ("Chilumuru", "Reddy")),
    ("Dr. Jane Doe, PhD", ("Jane", "Doe")),
    ("Madonna", ("Madonna", "")),
])
def test_split_name(name, parts):
    assert outreach.split_name(name) == parts


def test_split_parts():
    assert messenger.split_parts("Hi Ann\n\nOne.\nStill one.\n\n  \n\nTwo?") == \
        ["Hi Ann", "One.\nStill one.", "Two?"]


def test_work_email_first_then_personal_fallback(monkeypatch):
    calls = []

    def fake_request(method, path, body=None):
        calls.append(path)
        if path == "/email-finder":
            return {"data": {"found": False}}
        return {"data": {"found": True, "personalEmail": "asima@gmail.com"}}
    monkeypatch.setattr(enrich, "_enrich_request", fake_request)
    monkeypatch.setattr(enrich, "find_domain", lambda company: ("kenko.ai", "slug-guess"))
    monkeypatch.setattr(enrich, "checked", lambda email, source: (email, source, True))
    row = {"name": "Asima Mukhtar", "company_guess": "Kenko AI", "profile_url": _url("asima")}
    assert outreach.find_email(row) == ("asima@gmail.com", "personal", "verified")
    assert calls == ["/email-finder", "/linkedin-to-personal-email"]


def test_dead_work_email_is_not_kept(monkeypatch):
    monkeypatch.setattr(enrich, "_enrich_request", lambda m, p, b=None: (
        {"data": {"found": True, "email": "x@acme.com"}} if p == "/email-finder"
        else {"data": {"found": False}}))
    monkeypatch.setattr(enrich, "find_domain", lambda company: ("acme.com", "slug-guess"))
    monkeypatch.setattr(enrich, "checked", lambda email, source: None)
    row = {"name": "Dana Doe", "company_guess": "Acme", "profile_url": _url("d")}
    assert outreach.find_email(row) == ("", "", "not_found")


def test_find_emails_writes_results_into_the_csv(tmp_out, monkeypatch):
    li.save([_row("a", "Founder at A", "Ann Alpha"), _row("b", "Student", "Bob Beta")],
            li.DEFAULT_ROLES)
    monkeypatch.setattr(outreach, "find_email", lambda row: ("ann@a.com", "work", "verified"))
    outreach.find_emails(log=lambda m: None)
    rows = {r["name"]: r for r in li.load_rows()}
    assert rows["Ann Alpha"]["email"] == "ann@a.com"
    assert rows["Bob Beta"]["email_status"] == ""  # not matched, never looked up
    li.save([_row("a", "Founder at A", "Ann Alpha")], li.DEFAULT_ROLES)
    assert li.load_rows()[0]["email"] == "ann@a.com", "a re-scrape must keep found emails"


def test_draft_is_greeting_intro_ask_and_retries_once(monkeypatch):
    replies = iter([outreach.DmDraft(intro="I hope you're doing well. I built Sahayak.",
                                     ask="Open to a chat?"),
                    outreach.DmDraft(intro="Saw you're building A. I built Sahayak, a tutor bot.",
                                     ask="Do you take interns?")])
    monkeypatch.setattr(llm, "complete_structured", lambda **kw: next(replies))
    row = {"name": "ANN ALPHA", "headline": "Founder at A", "company_guess": "A",
           "role_match": "founder", "profile_url": _url("a")}
    message, note = outreach.draft_dm(row)
    greeting, intro, ask = outreach.parts(message)
    assert greeting.rstrip("!") in ("Hi Ann", "Hey Ann")
    assert "building A" in intro and ask == "Do you take interns?" and note == ""


_RULES = dict(source_text="", candidate_first_name="", contact_first_name="Ann",
              employers=[], known_urls=[], phone="", posting="", common_text="")


def test_wording_copied_from_another_message_is_flagged():
    msg = "Hi Ann\n\nI built a RAG tool over PDFs with FAISS and Gemini for grounded answers.\n\nOpen to a call?"
    other = "Hey Bob\n\nI built a RAG tool over PDFs with FAISS and Gemini for grounded answers."
    _, soft = outreach._dm_problems(msg, _RULES, [other])
    assert any("repeats wording" in p for p in soft)
    assert outreach._dm_problems(msg, _RULES, []) == ([], [])


def test_long_dms_and_employer_names_are_flagged():
    _, soft = outreach._dm_problems("Hi Ann\n\n" + "word " * 60 + "\n\nCall?", _RULES)
    assert any("keep it under" in p for p in soft)
    _, soft = outreach._dm_problems("Hi Ann\n\nI'm at InboxKit.\n\nCall?", _RULES)
    assert any("InboxKit" in p for p in soft)


def test_one_draft_per_company_and_never_own_employer(tmp_out, monkeypatch):
    li.save([_row("a", "Co-founder & CEO Kipps.AI | 40 under 40", "Aditi A"),
             _row("b", "CMO and Co-Founder at Kipps.AI", "Nishit N"),
             _row("c", "Founder at Other", "Cat C"),
             _row("d", "Co-Founder @ Inboxkit ($18M+ ARR)", "Dev D")], li.DEFAULT_ROLES)
    monkeypatch.setattr(outreach, "draft_dm", lambda row, settings, recent: (f"Hi {row['name']}", ""))
    monkeypatch.setattr(outreach.store, "get_settings", lambda: {})
    outreach.draft_messages(limit=10, log=lambda m: None)
    assert sorted(i["name"] for i in outreach.load_queue().values()) == ["Aditi A", "Cat C"]


def test_queue_routes_approve_edit_skip(tmp_out):
    _queue(ann="draft", bob="draft", cat="draft")
    client = TestClient(main.app)
    client.post("/linkedin/messages/approve", data={"url": _url("ann"), "message": "  Edited  "})
    client.post("/linkedin/messages/status", data={"url": _url("bob"), "to": "skipped"})
    q = outreach.load_queue()
    assert (q[_url("ann")]["status"], q[_url("ann")]["message"]) == ("approved", "Edited")
    assert q[_url("bob")]["status"] == "skipped"
    html = client.get("/linkedin", params={"tab": "draft"}).text
    assert "Cat Person" in html and "Ann Person" not in html


def test_approve_all_skips_flagged_drafts(tmp_out):
    _queue(ann="draft", bob="draft")
    outreach.update(_url("bob"), guard_note="[guard] check numbers")
    assert outreach.approve_clean_drafts() == 1
    assert outreach.load_queue()[_url("bob")]["status"] == "draft"


def test_settings_are_clamped(tmp_out):
    assert outreach.save_settings(500, 5, 1, review_first=False) == \
        {"daily_cap": 40, "gap_min": 30, "gap_max": 30, "review_first": False}


def test_send_loop_sends_parts_records_history_and_stops_at_cap(tmp_out, monkeypatch, fake_browser):
    _queue(ann="approved", bob="draft", cat="approved", dan="approved")
    outreach.save_settings(2, 30, 30)
    sent = []

    async def fake_send(page, human, item, on_part):
        for i, part in enumerate(outreach.parts(item["message"])):
            on_part(i, part)
        sent.append(item["name"])
        return "", ""
    monkeypatch.setattr(messenger, "send_one", fake_send)
    asyncio.run(outreach.send_approved(log=lambda m: None, stop=threading.Event()))
    q = outreach.load_queue()
    assert sent == ["Ann Person", "Cat Person"]
    assert [h["text"] for h in q[_url("ann")]["history"]] == ["Hi ann", "Built a thing.", "Open to a call?"]
    assert q[_url("ann")]["parts_sent"] == 3 and q[_url("ann")]["status"] == "sent"
    assert q[_url("dan")]["status"] == "approved"


def test_partial_send_keeps_what_went_out(tmp_out, monkeypatch, fake_browser):
    _queue(ann="approved")

    async def half(page, human, item, on_part):
        on_part(0, "Hi ann")
        return "part 2 didn't clear after Send; check the chat before retrying", ""
    monkeypatch.setattr(messenger, "send_one", half)
    asyncio.run(outreach.send_approved(log=lambda m: None, stop=threading.Event()))
    item = outreach.load_queue()[_url("ann")]
    assert item["status"] == "failed" and item["parts_sent"] == 1
    assert "(1 of 3 parts sent)" in item["error"]


def test_existing_chat_is_not_sent_and_not_a_failure(tmp_out, monkeypatch, fake_browser):
    _queue(ann="approved", bob="approved", cat="approved", dan="approved")

    async def existing(page, human, item, on_part):
        return messenger.EXISTING_CHAT, "Them: thanks for connecting!"
    monkeypatch.setattr(messenger, "send_one", existing)
    asyncio.run(outreach.send_approved(log=lambda m: None, stop=threading.Event()))
    q = outreach.load_queue()
    assert {i["status"] for i in q.values()} == {"failed"}
    assert all(i["thread_before"] == "Them: thanks for connecting!" for i in q.values())
    html = TestClient(main.app).get("/linkedin", params={"tab": "failed"}).text
    assert "Send anyway" in html and "thanks for connecting" in html
    TestClient(main.app).post("/linkedin/messages/approve", data={
        "url": _url("ann"), "message": q[_url("ann")]["message"], "allow_existing": "1"})
    assert outreach.load_queue()[_url("ann")]["allow_existing"] is True


def test_send_loop_stops_on_linkedin_pushback(tmp_out, monkeypatch, fake_browser):
    _queue(ann="approved", bob="approved")

    async def blocked(page, human, item, on_part):
        raise lb.Blocked("LinkedIn redirected to /checkpoint/challenge")
    monkeypatch.setattr(messenger, "send_one", blocked)
    with pytest.raises(RuntimeError, match="pushed back"):
        asyncio.run(outreach.send_approved(log=lambda m: None, stop=threading.Event()))
    assert {i["status"] for i in outreach.load_queue().values()} == {"approved"}


def test_sent_history_renders_as_bubbles(tmp_out):
    _queue(ann="sent")
    outreach.update(_url("ann"), history=[{"at": "2026-10-21T15:04:09", "text": "Hi ann"}])
    html = TestClient(main.app).get("/linkedin", params={"tab": "sent"}).text
    assert 'class="bubble sent">Hi ann<time>15:04</time>' in html


@pytest.mark.parametrize("review_first, approved, sends", [(True, 0, 0), (False, 2, 1)])
def test_start_outreach_drafts_then_reviews_or_sends(tmp_out, monkeypatch, review_first,
                                                     approved, sends):
    outreach.save_settings(3, 30, 30, review_first=review_first)
    _queue(ann="draft")
    drafted, runs = [], []

    def fake_draft(*, limit, role, log, stop):
        drafted.append((limit, role))
        with outreach._lock:
            q = outreach.load_queue()
            q[_url("bob")] = {**q[_url("ann")], "name": "Bob", "profile_url": _url("bob")}
            outreach._write_queue(q)

    async def fake_send(*, log, stop):
        runs.append(1)
    monkeypatch.setattr(outreach, "draft_messages", fake_draft)
    monkeypatch.setattr(outreach, "send_approved", fake_send)
    outreach.start_outreach(role="founder", log=lambda m: None, stop=threading.Event())
    assert drafted == [(2, "founder")], "drafts only what today's remaining slots need"
    q = outreach.load_queue()
    assert sum(i["status"] == "approved" for i in q.values()) == approved
    assert len(runs) == sends


def test_outreach_button_starts_the_job(tmp_out, monkeypatch):
    seen = []
    monkeypatch.setattr(outreach, "start_outreach",
                        lambda *, role, log, stop: seen.append(role))
    client = TestClient(main.app)
    assert client.post("/linkedin/outreach", data={"role": "cto"},
                       follow_redirects=False).status_code == 303
    for _ in range(300):
        if not main._li_state["running"]:
            break
        time.sleep(0.01)
    assert seen == ["cto"] and main._li_state["action"] == "outreach"


def test_live_endpoints(tmp_out, monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setitem(lb.LIVE, "frame", None)
    assert client.get("/linkedin/frame.jpg").status_code == 204
    monkeypatch.setitem(lb.LIVE, "frame", b"\xff\xd8jpeg")
    monkeypatch.setitem(lb.LIVE, "x", 640.0)
    r = client.get("/linkedin/frame.jpg")
    assert r.status_code == 200 and r.content == b"\xff\xd8jpeg"
    d = client.get("/linkedin/live").json()
    assert d["has_frame"] and d["x"] == 640.0 and "log" in d
