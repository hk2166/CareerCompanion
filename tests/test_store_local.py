import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import store_local

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _db_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(store_local, "DB_DIR", tmp_path / "db")


def _seed_draft(status="pending_review", **job):
    co = store_local.upsert_company("Acme", domain="acme.io")
    ct = store_local.insert_contacts(
        [{"company_id": co["id"], "email": "x@acme.io", "full_name": "X"}])[0]
    jb = store_local.insert_jobs([{"uid": "j1", "company_id": co["id"],
                                   "title": "ML Intern",
                                   "role_category": "ai_ml", **job}])[0]
    d = store_local.insert_draft({"contact_id": ct["id"],
                                  "company_id": co["id"], "job_id": jb["id"],
                                  "subject": "s", "body": "b"})
    if status != "pending_review":
        store_local.update_draft(d["id"], {"status": status})
    return co, ct, jb, d


def test_upsert_company_inserts_then_updates():
    a = store_local.upsert_company("Acme", domain="acme.io")
    assert a["id"] == 1 and a["outreach_state"] == "new" and a["notes"] is None
    b = store_local.upsert_company("Acme", notes="hi")
    assert b["id"] == 1 and b["notes"] == "hi" and b["domain"] == "acme.io"


def test_company_state_and_ordering():
    a = store_local.upsert_company("A")
    b = store_local.upsert_company("B")
    store_local.set_company_state(a["id"], "drafted", notes="n")
    assert [c["name"] for c in store_local.companies_by_state("new")] == ["B"]
    assert store_local.get_company(a["id"])["notes"] == "n"
    assert [c["name"] for c in store_local.list_companies()] == ["A", "B"]
    assert [c["id"] for c in store_local.all_companies()] == [1, 2]
    assert store_local.get_company_by_name("B")["id"] == b["id"]


def test_insert_jobs_ignores_duplicate_uids():
    co = store_local.upsert_company("Acme")
    assert len(store_local.insert_jobs([{"uid": "a", "company_id": co["id"]},
                                        {"uid": "b", "company_id": co["id"]}])) == 2
    new = store_local.insert_jobs([{"uid": "a", "company_id": co["id"]},
                                   {"uid": "c", "company_id": co["id"]}])
    assert [j["uid"] for j in new] == ["c"] and new[0]["id"] == 3
    assert store_local.existing_job_uids(["a", "b", "c", "z"]) == {"a", "b", "c"}
    assert [j["id"] for j in store_local.all_jobs()] == [3, 2, 1]


def test_truncated_last_job_line_is_skipped_and_repaired():
    co = store_local.upsert_company("Acme")
    store_local.insert_jobs([{"uid": "a", "company_id": co["id"]}])
    with open(store_local.DB_DIR / "jobs.jsonl", "a") as f:
        f.write('{"id": 2, "uid": "b"')  # crash mid-append
    assert store_local.existing_job_uids(["a", "b"]) == {"a"}
    new = store_local.insert_jobs([{"uid": "c", "company_id": co["id"]}])
    assert new[0]["id"] == 2
    assert store_local.existing_job_uids(["a", "b", "c"]) == {"a", "c"}


def test_malformed_middle_job_line_raises():
    co = store_local.upsert_company("Acme")
    store_local.insert_jobs([{"uid": "a", "company_id": co["id"]},
                             {"uid": "b", "company_id": co["id"]}])
    path = store_local.DB_DIR / "jobs.jsonl"
    lines = path.read_text().splitlines()
    path.write_text("{oops\n" + lines[1] + "\n")
    with pytest.raises(RuntimeError, match="jobs.jsonl is not valid JSON"):
        store_local.existing_job_uids(["a"])


def test_latest_job_and_company_tracks():
    co = store_local.upsert_company("Acme")
    store_local.insert_jobs([
        {"uid": "a", "company_id": co["id"], "role_category": "dev",
         "first_seen": "2026-01-01T00:00:00+00:00"},
        {"uid": "b", "company_id": co["id"], "role_category": "ai_ml",
         "first_seen": "2026-02-01T00:00:00+00:00"},
        {"uid": "c", "company_id": co["id"], "role_category": "dev"}])
    assert store_local.latest_job_for_company(co["id"])["uid"] == "c"
    assert store_local.get_job(2)["uid"] == "b"
    assert store_local.get_job(99) is None
    assert store_local.company_tracks([co["id"], 99]) == {co["id"]: ["ai_ml", "dev"]}
    assert store_local.all_job_descriptions() == []


def test_insert_contacts_dedupes_and_none_email_never_conflicts():
    co = store_local.upsert_company("Acme")
    cid = co["id"]
    first = store_local.insert_contacts([
        {"company_id": cid, "email": "a@x.io"},
        {"company_id": cid, "email": "a@x.io"},
        {"company_id": cid, "email": None},
        {"company_id": cid, "email": None}])
    assert len(first) == 3 and first[0]["verified"] is False
    assert first[0]["created_at"].endswith("+00:00")
    assert store_local.insert_contacts([{"company_id": cid, "email": "a@x.io"}]) == []
    assert len(store_local.contacts_for_company(cid)) == 3
    assert store_local.get_contact(1)["email"] == "a@x.io"
    assert store_local.get_contact(99) is None
    store_local.update_contact(1, {"verified": True})
    assert store_local.get_contact(1)["verified"] is True


def test_claim_draft_returns_row_once():
    _seed_draft(status="approved")
    assert store_local.claim_draft_for_send(1)["status"] == "sending"
    assert store_local.claim_draft_for_send(1) is None


_WORKER = (
    "import sys\n"
    "from pathlib import Path\n"
    "from app import store_local\n"
    "store_local.DB_DIR = Path(sys.argv[1])\n"
    "print(1 if store_local.claim_draft_for_send(1) else 0)\n"
)


def test_claim_is_exclusive_across_processes():
    _seed_draft(status="approved")
    procs = [subprocess.Popen([sys.executable, "-c", _WORKER,
                               str(store_local.DB_DIR)],
                              cwd=ROOT, stdout=subprocess.PIPE, text=True)
             for _ in range(4)]
    results = []
    for p in procs:
        out, _ = p.communicate(timeout=60)
        assert p.returncode == 0
        results.append(int(out.strip()))
    assert sum(results) == 1


def test_update_draft_if_status_mismatch_returns_none():
    _seed_draft()
    assert store_local.update_draft_if_status(1, {"error": "x"}, ["approved"]) is None
    assert store_local.get_draft(1)["error"] is None
    row = store_local.update_draft_if_status(1, {"error": "x"}, ["pending_review"])
    assert row["error"] == "x"


def test_approve_drafts_counts_only_pending():
    _seed_draft()
    co = store_local.get_company(1)
    ct = store_local.get_contact(1)
    store_local.insert_draft({"contact_id": ct["id"], "company_id": co["id"],
                              "subject": "s", "body": "b", "status": "sent"})
    assert store_local.approve_drafts([1, 2]) == 1
    d = store_local.get_draft(1)
    assert d["status"] == "approved" and d["reviewed_at"]
    assert store_local.get_draft(2)["status"] == "sent"


def test_sent_today_count():
    _seed_draft()
    co, ct = store_local.get_company(1), store_local.get_contact(1)
    now = datetime.now(timezone.utc)
    for status, when in [("sent", now), ("bounced", now),
                         ("sent", now - timedelta(days=1)), ("approved", now)]:
        store_local.insert_draft({"contact_id": ct["id"], "company_id": co["id"],
                                  "subject": "s", "body": "b", "status": status,
                                  "sent_at": when.isoformat()})
    assert store_local.sent_today_count() == 2


def test_contacts_without_drafts():
    co = store_local.upsert_company("Acme")
    cid = co["id"]
    a, b, c = store_local.insert_contacts([
        {"company_id": cid, "email": "a@x.io"},
        {"company_id": cid, "email": ""},
        {"company_id": cid, "email": "c@x.io"}])
    store_local.insert_draft({"contact_id": c["id"], "company_id": cid,
                              "subject": "s", "body": "b"})
    assert [x["id"] for x in store_local.contacts_without_drafts()] == [a["id"]]


def test_settings_defaults_and_merge():
    defaults = {"id": 1, "sender_name": "", "sender_headline": "",
                "resume_summary": "", "tone_instructions": "",
                **store_local.config.limit_defaults(), "auto_draft": True}
    assert store_local.get_settings() == defaults
    store_local.save_settings({"daily_send_cap": 9})
    assert store_local.get_settings() == {**defaults, "daily_send_cap": 9}


def test_runs_round_trip():
    r = store_local.start_run()
    assert r["status"] == "running" and r["jobs_fetched"] == 0
    assert r["finished_at"] is None
    store_local.finish_run(r["id"], status="done", jobs_fetched=5)
    store_local.start_run()
    runs = store_local.recent_runs()
    assert [x["id"] for x in runs] == [2, 1]
    assert runs[1]["status"] == "done" and runs[1]["jobs_fetched"] == 5
    assert runs[1]["finished_at"]
    assert len(store_local.recent_runs(limit=1)) == 1


def test_delete_contact_removes_its_drafts():
    _, ct, _, d = _seed_draft()
    store_local.delete_contact(ct["id"])
    assert store_local.get_contact(ct["id"]) is None
    assert store_local.get_draft(d["id"]) is None


def test_upsert_ats_companies_skips_duplicates():
    assert store_local.has_ats_companies() is False
    row = {"company_name": "Acme", "platform": "lever", "slug": "acme"}
    store_local.upsert_ats_companies([row])
    store_local.upsert_ats_companies([row, {**row, "platform": "greenhouse"}])
    assert store_local.get_ats_companies() == [("lever", "acme"),
                                               ("greenhouse", "acme")]
    assert store_local.has_ats_companies() is True


def test_corrupt_table_raises_clear_error():
    store_local.DB_DIR.mkdir(parents=True, exist_ok=True)
    (store_local.DB_DIR / "drafts.json").write_text("{not json")
    with pytest.raises(RuntimeError, match="drafts.json is not valid JSON"):
        store_local.get_draft(1)


def test_draft_queue_joins_and_filters():
    _seed_draft()
    row = store_local.draft_queue()[0]
    assert (row["contact_email"], row["company_name"], row["job_title"],
            row["role_category"]) == ("x@acme.io", "Acme", "ML Intern", "ai_ml")
    assert store_local.draft_queue(track="dev") == []
    assert store_local.draft_queue(status="sent") == []
    assert set(row) == set(store_local.DRAFT_QUEUE_COLUMNS)


def test_counts_by_status_and_track():
    _seed_draft()
    co, ct = store_local.get_company(1), store_local.get_contact(1)
    store_local.insert_draft({"contact_id": ct["id"], "company_id": co["id"],
                              "subject": "s", "body": "b", "status": "sent"})
    assert store_local.count_drafts_by_status() == {"pending_review": 1, "sent": 1}
    # second draft has no job -> falls back to "dev"
    assert store_local.count_drafts_by_track() == {"ai_ml": 1, "dev": 1}
    assert [d["id"] for d in store_local.all_drafts()] == [1, 2]
    assert len(store_local.all_contacts()) == 1


def test_writes_leave_no_temp_files():
    store_local.upsert_company("Acme")
    assert not list(store_local.DB_DIR.glob("*.tmp"))


def test_valid_last_line_without_newline_is_not_glued():
    co = store_local.upsert_company("Acme")
    store_local.insert_jobs([{"uid": "a", "company_id": co["id"]}])
    path = store_local.DB_DIR / "jobs.jsonl"
    path.write_bytes(path.read_bytes().rstrip(b"\n"))  # complete row, no "\n"
    new = store_local.insert_jobs([{"uid": "b", "company_id": co["id"]},
                                   {"uid": "c", "company_id": co["id"]}])
    assert [j["id"] for j in new] == [2, 3]
    assert store_local.existing_job_uids(["a", "b", "c"]) == {"a", "b", "c"}
    assert store_local.get_job(3)["uid"] == "c"


def test_single_insert_after_unterminated_line_loses_nothing():
    co = store_local.upsert_company("Acme")
    store_local.insert_jobs([{"uid": "a", "company_id": co["id"]}])
    path = store_local.DB_DIR / "jobs.jsonl"
    path.write_bytes(path.read_bytes().rstrip(b"\n"))
    store_local.insert_jobs([{"uid": "b", "company_id": co["id"]}])
    assert store_local.existing_job_uids(["a", "b"]) == {"a", "b"}
