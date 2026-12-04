"""LinkedIn outreach: email lookup order, DM format and guard, review queue,
part-by-part sending with history, one-button outreach, live view."""

import asyncio
import threading
import time
from datetime import datetime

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
    # Tests run at any hour: an always-open window, no warm-up, unless a test says otherwise.
    outreach.save_settings(hours_start=0, hours_end=24, weekdays_only=False, warmup=False,
                           require_experience=False)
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
    replies = iter([outreach.DmDraft(intro="I hope you're doing well. I built StudyBuddy.",
                                     ask="Open to a chat?"),
                    outreach.DmDraft(intro="Saw you're building A. I built StudyBuddy, a tutor bot.",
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
    _, soft = outreach._dm_problems("Hi Ann\n\nI'm at Northwind Labs.\n\nCall?", _RULES)
    assert any("Northwind Labs" in p for p in soft)


def test_one_draft_per_company_and_never_own_employer(tmp_out, monkeypatch):
    li.save([_row("a", "Co-founder & CEO Kipps.AI | 40 under 40", "Aditi A"),
             _row("b", "CMO and Co-Founder at Kipps.AI", "Nishit N"),
             _row("c", "Founder at Other", "Cat C"),
             _row("d", "Co-Founder @ Northwind Labs ($18M+ ARR)", "Dev D")], li.DEFAULT_ROLES)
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
    cfg = outreach.save_settings(daily_cap=500, weekly_cap=0, gap_min=5, gap_max=1,
                                 hours_start=18, hours_end=9, review_first=False)
    assert {k: cfg[k] for k in ("daily_cap", "weekly_cap", "gap_min", "gap_max",
                                "hours_start", "hours_end", "review_first")} == \
        {"daily_cap": 40, "weekly_cap": 1, "gap_min": 30, "gap_max": 30,
         "hours_start": 18, "hours_end": 19, "review_first": False}


def _sent_on(*days):
    outreach._write_queue({_url(f"p{n}"): {"status": "sent", "sent_at": d}
                           for n, d in enumerate(days)})


def test_warmup_starts_at_5_and_grows_2_per_sending_day(tmp_out):
    outreach.save_settings(daily_cap=15, weekly_cap=200, warmup=True)
    now = datetime(2026, 10, 21, 12, 0)
    assert outreach.limits(now=now)["day_cap"] == 5
    _sent_on("2026-10-19T11:00:00", "2026-10-20T11:00:00", "2026-10-20T12:00:00")
    lim = outreach.limits(now=now)
    assert (lim["day_cap"], lim["warming_up"]) == (9, True)  # two earlier sending days
    outreach.save_settings(warmup=False)
    assert outreach.limits(now=now)["day_cap"] == 15


def test_weekly_cap_counts_the_last_7_days(tmp_out):
    outreach.save_settings(daily_cap=15, weekly_cap=3)
    _sent_on("2026-10-13T11:00:00", "2026-10-16T11:00:00", "2026-10-19T11:00:00",
             "2026-10-20T11:00:00")
    lim = outreach.limits(now=datetime(2026, 10, 21, 12, 0))
    assert (lim["week"], lim["left"]) == (3, 0) and "weekly cap" in lim["reason"]
    assert outreach.limits(now=datetime(2026, 10, 23, 12, 0))["left"] == 1


def test_sending_hours_and_weekdays(tmp_out):
    outreach.save_settings(hours_start=10, hours_end=19, weekdays_only=True)
    wed, sat = datetime(2026, 10, 21, 12, 0), datetime(2026, 10, 24, 12, 0)
    assert outreach.limits(now=wed)["left"] > 0
    late = outreach.limits(now=wed.replace(hour=21))
    assert late["left"] == 0 and late["left_today"] > 0 and "sending hours" in late["reason"]
    assert outreach.limits(now=sat)["left"] == 0


def test_no_browser_is_opened_when_sending_is_not_allowed(tmp_out, monkeypatch):
    _queue(ann="approved")
    outreach.save_settings(hours_start=0, hours_end=1)  # a window that's closed most of the day
    monkeypatch.setattr(outreach, "limits", lambda queue=None, now=None: {
        "left": 0, "reason": "it's outside sending hours"})
    monkeypatch.setattr(lb, "session", lambda **kw: pytest.fail("opened a browser"))
    logs = []
    asyncio.run(outreach.send_approved(log=logs.append, stop=threading.Event()))
    assert logs == ["Not sending now: it's outside sending hours."]


def test_send_loop_sends_parts_records_history_and_stops_at_cap(tmp_out, monkeypatch, fake_browser):
    _queue(ann="approved", bob="draft", cat="approved", dan="approved")
    outreach.save_settings(daily_cap=2, gap_min=30, gap_max=30)
    sent = []

    async def fake_send(page, human, item, on_part, qualifies=None):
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

    async def half(page, human, item, on_part, qualifies=None):
        on_part(0, "Hi ann")
        return "part 2 didn't clear after Send; check the chat before retrying", ""
    monkeypatch.setattr(messenger, "send_one", half)
    asyncio.run(outreach.send_approved(log=lambda m: None, stop=threading.Event()))
    item = outreach.load_queue()[_url("ann")]
    assert item["status"] == "failed" and item["parts_sent"] == 1
    assert "(1 of 3 parts sent)" in item["error"]


def test_existing_chat_is_not_sent_and_not_a_failure(tmp_out, monkeypatch, fake_browser):
    _queue(ann="approved", bob="approved", cat="approved", dan="approved")

    async def existing(page, human, item, on_part, qualifies=None):
        return messenger.EXISTING_CHAT, "Them: thanks for connecting!"
    monkeypatch.setattr(messenger, "send_one", existing)
    asyncio.run(outreach.send_approved(log=lambda m: None, stop=threading.Event()))
    q = outreach.load_queue()
    assert {i["status"] for i in q.values()} == {"failed"}
    assert all(i["thread_before"] == "Them: thanks for connecting!" for i in q.values())
    html = TestClient(main.app).get("/linkedin", params={"tab": "failed"}).text
    assert "Send anyway" in html and "thanks for connecting" in html
    TestClient(main.app).post("/linkedin/messages/approve", data={
        "url": _url("ann"), "message": q[_url("ann")]["message"], "override": "existing_chat"})
    assert outreach.load_queue()[_url("ann")]["allow_existing"] is True


def test_send_loop_stops_on_linkedin_pushback(tmp_out, monkeypatch, fake_browser):
    _queue(ann="approved", bob="approved")

    async def blocked(page, human, item, on_part, qualifies=None):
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
    outreach.save_settings(daily_cap=3, review_first=review_first)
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


def test_drafts_only_qualified_people_when_the_filter_is_on(tmp_out, monkeypatch):
    li.save([_row("a", "Founder at A", "Ann A"), _row("b", "Founder at B", "Bob B")], li.DEFAULT_ROLES)
    outreach.save_settings(require_experience=True)
    monkeypatch.setattr(outreach, "draft_dm", lambda row, settings, recent: (f"Hi {row['name']}", ""))
    monkeypatch.setattr(outreach.store, "get_settings", lambda: {})
    logs = []
    outreach.draft_messages(limit=5, log=logs.append)
    assert outreach.load_queue() == {} and "Run Check profiles first" in logs[-1]
    outreach.record_check(_url("b"), {"ok": True, "note": "2 yrs experience · BE 2020",
                                      "exp_months": 24, "degree": "BE 2020"})
    outreach.draft_messages(limit=5, log=logs.append)
    assert [i["name"] for i in outreach.load_queue().values()] == ["Bob B"]


def test_unqualified_at_send_time_is_skipped_not_failed(tmp_out, monkeypatch, fake_browser):
    _queue(ann="approved", bob="approved", cat="approved", dan="approved")
    li.save([_row(s, "Founder at X", s.title() + " Person") for s in ("ann", "bob", "cat", "dan")],
            li.DEFAULT_ROLES)
    outreach.save_settings(require_experience=True)
    outreach.approve(_url("dan"), "Hi dan\n\nBuilt a thing.\n\nCall?", override="unqualified")

    async def student(page, human, item, on_part, qualifies=None):
        if qualifies is None:
            return "", ""
        ok, note = qualifies("Experience\n\nIntern\n\nX\n\nJan 2026 - Present", "")
        return (messenger.UNQUALIFIED, note) if not ok else ("", "")
    monkeypatch.setattr(messenger, "send_one", student)
    asyncio.run(outreach.send_approved(log=lambda m: None, stop=threading.Event()))
    q = outreach.load_queue()
    assert [q[_url(s)]["status"] for s in ("ann", "bob", "cat")] == ["skipped"] * 3
    assert q[_url("ann")]["blocked_by"] == "unqualified"
    assert "no finished degree" in q[_url("ann")]["error"]
    assert q[_url("dan")]["status"] == "sent", "Send anyway skips the check"
    rows = {r["name"]: r for r in li.load_rows()}
    assert rows["Ann Person"]["eligible"] == "no" and rows["Ann Person"]["checked_at"]
    html = TestClient(main.app).get("/linkedin", params={"tab": "skipped"}).text
    assert 'name="override" value="unqualified"' in html


def test_check_profiles_records_results_and_respects_the_cap(tmp_out, monkeypatch, fake_browser):
    li.save([_row("a", "Founder at A", "Ann A"), _row("b", "B.Tech Student | Founder at B", "Bob B"),
             _row("c", "Founder at C", "Cat C"), _row("d", "Founder at D", "Dan D")], li.DEFAULT_ROLES)
    outreach.save_settings(check_cap=2)

    async def opened(page, human, row):
        return ""

    async def sections(page, human):
        return ("Experience\n\nCEO\n\nX\n\nJan 2020 - Present",
                "Education\n\nU\n\nBachelor of Engineering\n\n2014 - 2018")

    async def no_wait(*a):
        pass
    monkeypatch.setattr(messenger, "open_profile", opened)
    monkeypatch.setattr(outreach.lp, "read_sections", sections)
    monkeypatch.setattr(lb, "wait", no_wait)
    asyncio.run(outreach.check_profiles(limit=10, log=lambda m: None, stop=threading.Event()))
    rows = {r["name"]: r for r in li.load_rows()}
    assert [rows[n]["eligible"] for n in ("Ann A", "Cat C", "Dan D")] == ["yes", "yes", ""]
    assert rows["Bob B"]["eligible"] == "no" and not rows["Bob B"]["checked_at"], \
        "headline students aren't visited"
