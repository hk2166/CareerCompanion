"""LinkedIn connections: headline filter, CSV merge, and the dashboard routes."""

import time

import pytest
from fastapi.testclient import TestClient

from app import linkedin_outreach as outreach
from app import main
from scraper import linkedin_browser as lb
from scraper import linkedin_scraper as li


@pytest.fixture
def tmp_out(tmp_path, monkeypatch):
    monkeypatch.setattr(li, "OUT_DIR", tmp_path)
    monkeypatch.setattr(li, "OUT_CSV", tmp_path / "linkedin_connections.csv")
    monkeypatch.setattr(lb, "SESSION_FILE", tmp_path / "linkedin_session.json")
    monkeypatch.setattr(outreach, "QUEUE_FILE", tmp_path / "linkedin_messages.json")
    monkeypatch.setattr(outreach, "SETTINGS_FILE", tmp_path / "linkedin_outreach.json")
    return tmp_path


def _row(slug, headline, name=None):
    return {"name": name or slug, "headline": headline,
            "connected": "Connected on October 3, 2026",
            "profile_url": f"https://www.linkedin.com/in/{slug}/"}


@pytest.mark.parametrize("headline, role", [
    ("Building @Kenko AI", "building"),
    ("Building OZi", "building"),
    ("🚀 Building Smallest.ai | IIT Bombay", "building"),
    ("SDE @Mable.ai | Building @Apiffer", "building"),
    ("B.Tech CSE Student | Building Full-Stack & AI Projects", ""),
    ("Director of Engineering at Acme", ""),
    ("Co-Founder at Restart", "co-founder"),
    ("Founder & CEO @ Frugal Innovations", "founder"),
    ("Head of Growth @Alchemyst AI", "head of"),
])
def test_role_match(headline, role):
    assert li.role_match(headline, li.DEFAULT_ROLES) == role


@pytest.mark.parametrize("headline, company", [
    ("Founder & CEO @ Frugal Innovations | Ex-IBM", "Frugal Innovations"),
    ("Co-Founder at Restart", "Restart"),
    ("Building UnDate & Filmfair Events | NUS ’26", "UnDate & Filmfair Events"),
    ("Co-founder & CEO Kipps.AI | ET Edge 40 under 40", "Kipps.AI"),
    ("Co-Founder, Morsa | Helping manufacturers", "Morsa"),
    ("Co-Founder | SakanaAI", "SakanaAI"),
    ("Eisenhower Fellow | iKala Co-Founder | ex-Google", "iKala"),
    ("Co-Founder at Galaxy.ai -\u200b> We’re hiring!", "Galaxy.ai"),
    ("Co-Founder & CEO", ""),
    ("B.Tech CSE Student | React • Node.js", ""),
])
def test_guess_company(headline, company):
    assert li.guess_company(headline) == company


def test_save_merges_instead_of_replacing(tmp_out):
    li.save([_row("a", "Founder at A"), _row("b", "Engineer")], li.DEFAULT_ROLES)
    li.save([_row("b", "CTO at B"), _row("c", "Student")], li.DEFAULT_ROLES)
    rows = {r["name"]: r for r in li.load_rows()}
    assert sorted(rows) == ["a", "b", "c"]
    assert (rows["b"]["role_match"], rows["b"]["company_guess"]) == ("cto", "B")


def test_rescore_reapplies_roles(tmp_out):
    li.save([_row("a", "Founder at A"), _row("b", "CTO at B")], li.DEFAULT_ROLES)
    li.rescore(["cto"])
    assert [r["role_match"] for r in li.load_rows()] == ["", "cto"]


def test_page_shows_counts_and_filters_by_role(tmp_out):
    li.save([_row("a", "Founder at A", "Ann Alpha"), _row("b", "CTO at B", "Bob Beta"),
             _row("c", "Student", "Cat Gamma")], li.DEFAULT_ROLES)
    client = TestClient(main.app)
    html = client.get("/linkedin").text
    assert 'id="n-total">3<' in html and 'id="n-matched">2<' in html
    assert "Ann Alpha" in html and "Bob Beta" in html and "Cat Gamma" not in html
    html = client.get("/linkedin", params={"role": "cto"}).text
    assert "Bob Beta" in html and "Ann Alpha" not in html


def test_empty_state_and_csv_download(tmp_out):
    client = TestClient(main.app)
    assert "Nothing scraped yet" in client.get("/linkedin").text
    assert client.get("/linkedin/connections.csv").status_code == 404
    li.save([_row("a", "Founder at A")], li.DEFAULT_ROLES)
    r = client.get("/linkedin/connections.csv")
    assert r.status_code == 200 and "Founder at A" in r.text


def _wait_idle():
    for _ in range(300):
        if not main._li_state["running"]:
            return
        time.sleep(0.01)
    raise AssertionError("background LinkedIn job never finished")


def test_connect_runs_in_background_and_reports_status(tmp_out, monkeypatch):
    calls = []

    async def fake_scrape(*, login_only, log):
        calls.append(login_only)
        log("Logged in.")
    monkeypatch.setattr(li, "scrape", fake_scrape)
    client = TestClient(main.app)
    assert client.post("/linkedin/connect", follow_redirects=False).status_code == 303
    _wait_idle()
    s = client.get("/linkedin/status").json()
    assert calls == [True]
    assert (s["running"], s["action"], s["log"], s["error"]) == (False, "connect", ["Logged in."], None)


def test_failed_scrape_shows_first_error_line(tmp_out, monkeypatch):
    async def boom(**kw):
        raise RuntimeError("Not logged in.\ncall log: ...")
    monkeypatch.setattr(li, "scrape", boom)
    client = TestClient(main.app)
    client.post("/linkedin/scrape", follow_redirects=False)
    _wait_idle()
    s = client.get("/linkedin/status").json()
    assert (s["action"], s["error"]) == ("scrape", "Not logged in.")
