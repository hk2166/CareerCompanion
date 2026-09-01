"""Orchestration: fetch jobs -> new companies -> find HR/CEO/Growth/CTO -> draft.

Nothing here sends email. Drafts land in the review queue at
status='pending_review' and stop there until you approve them in the
dashboard. Sending lives in app/sender.py.
"""

import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from app import config, store, enrich, drafter
from scraper.fetch import fetch_all, filter_postings


def _retry_once(fn, *args, **kwargs):
    """One retry with a short pause for transient Supabase connection drops
    -- an HTTP/2 ConnectionTerminated on the shared client under 8-thread
    load killed run 10 mid-enrichment. Only used on idempotent calls (reads,
    and upserts keyed on unique constraints), so a double-execution is
    harmless."""
    try:
        return fn(*args, **kwargs)
    except Exception:
        time.sleep(1.5)
        return fn(*args, **kwargs)


def run_pipeline(*, do_enrich=True, do_draft=True, company_limit=25, log=None):
    """One full pass. Returns a summary dict.

    company_limit caps how many brand-new companies get enriched in a single
    run -- enrichment is the only step that spends API credits, so this is
    the throttle that keeps a run from burning your quota in one go.
    """
    lines = []

    def _log(msg):
        lines.append(str(msg))
        if log:
            log(msg)
        else:
            print(msg)

    run = store.start_run()
    summary = {
        "run_id": run["id"], "jobs_fetched": 0, "jobs_matched": 0,
        "companies_new": 0, "contacts_found": 0, "drafts_created": 0,
    }

    try:
        # ── 1. Fetch ──────────────────────────────────────────────────────
        _log("Fetching from all sources...")
        ats = store.get_ats_companies()
        raw = fetch_all(ats, log=_log)
        summary["jobs_fetched"] = len(raw)
        _log(f"Total postings fetched: {len(raw)}")

        matched = filter_postings(raw)
        summary["jobs_matched"] = len(matched)
        _log(f"Matched the GTM filter: {len(matched)}")

        # ── 2. Store new jobs + companies ────────────────────────────────
        if matched:
            uids = [m["uid"] for m in matched if m["uid"]]
            known = store.existing_job_uids(uids)
            fresh = [m for m in matched if m["uid"] and m["uid"] not in known]
            _log(f"New postings not seen before: {len(fresh)}")

            new_company_ids = []
            for posting in fresh:
                name = posting["company_name"]
                if not name:
                    continue
                existing = store.get_company_by_name(name)
                company = existing or store.upsert_company(name)
                if not existing:
                    new_company_ids.append(company["id"])
                store.insert_jobs([{
                    "uid": posting["uid"],
                    "company_id": company["id"],
                    "source": posting["source"],
                    "title": posting["title"],
                    "location": posting["location"],
                    "url": posting["url"],
                    "posted_at": posting["posted_at"],
                    "seniority_signal": posting["seniority_signal"],
                    "posting_email": posting["posting_email"],
                    "description": posting["description"],
                }])
            summary["companies_new"] = len(new_company_ids)
            _log(f"Brand-new companies: {len(new_company_ids)}")

        # ── 3. Enrich (the only credit-spending step) ────────────────────
        if do_enrich:
            pending = store.companies_by_state("new", limit=company_limit)
            if pending:
                _log(f"Enriching {len(pending)} companies (HR / CEO / Growth / CTO)...")
                found = _enrich_companies(pending, _log)
                summary["contacts_found"] = found
            else:
                _log("No companies awaiting enrichment.")

        # ── 4. Draft ─────────────────────────────────────────────────────
        if do_draft:
            settings = store.get_settings()
            if not (settings.get("resume_summary") or "").strip():
                _log("! Skipping drafting: no candidate profile saved yet. "
                     "Fill in Settings on the dashboard first.")
            else:
                todo = store.contacts_without_drafts(limit=company_limit * 4)
                if todo:
                    _log(f"Drafting {len(todo)} emails with {config.DEEPSEEK_MODEL}...")
                    summary["drafts_created"] = _draft_for_contacts(todo, settings, _log)
                else:
                    _log("No contacts awaiting a draft.")

        store.finish_run(run["id"], status="done", log="\n".join(lines)[-8000:], **{
            k: v for k, v in summary.items() if k != "run_id"
        })
        _log("Run complete.")
        return summary

    except Exception as e:
        _log(f"FAILED: {e}")
        _log(traceback.format_exc()[-2000:])
        try:
            _retry_once(store.finish_run, run["id"], status="failed",
                        log="\n".join(lines)[-8000:])
        except Exception:
            pass  # keep the original error; startup cleanup catches the row
        raise


def _enrich_companies(companies, log):
    """Domain + contact discovery, parallelized across companies."""
    total_contacts = 0

    def work(company):
        job = _retry_once(store.latest_job_for_company, company["id"])
        posting_email = (job or {}).get("posting_email") or ""
        domain, method = enrich.find_domain(company["name"], posting_email)
        if not domain:
            return company, None, method, []
        contacts = enrich.find_contacts(company["name"], domain)
        return company, domain, method, contacts

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(work, c): c for c in companies}
        for i, fut in enumerate(as_completed(futures), 1):
            company = futures[fut]
            try:
                company, domain, method, contacts = fut.result()
            except Exception as e:
                log(f"  [{i}] ! {company['name']}: {e}")
                continue

            try:
                if not domain:
                    _retry_once(store.upsert_company, company["name"],
                                domain_method=method)
                    _retry_once(store.set_company_state, company["id"],
                                "no_contact", notes="no domain found")
                    log(f"  [{i}] -- {company['name']}: no domain")
                    continue

                _retry_once(store.upsert_company, company["name"],
                            domain=domain, domain_method=method)

                rows = [{**c, "company_id": company["id"]} for c in contacts]
                _retry_once(store.insert_contacts, rows)
                total_contacts += len(rows)
                _retry_once(store.set_company_state, company["id"],
                            "enriched" if rows else "no_contact")

                named = sum(1 for c in contacts if c["full_name"])
                log(f"  [{i}] OK {company['name']} -> {domain} "
                    f"({len(rows)} contacts, {named} named)")
            except Exception as e:
                log(f"  [{i}] ! {company['name']}: failed to save: {e}")
                continue

    return total_contacts


def _draft_for_contacts(contacts, settings, log):
    """Drafts sequentially -- DeepSeek's API throttles hard under concurrent
    load (observed elsewhere in this project: 50 parallel workers trips its
    edge rate limiter, 10 is fine), and this is a background job either way
    so there's no latency pressure to parallelize."""
    created = 0
    for i, contact in enumerate(contacts, 1):
        try:
            company = store.get_company(contact["company_id"])
            if not company:
                continue

            job = store.latest_job_for_company(company["id"])
            subject, body, model = drafter.draft_email(
                contact=contact, company=company, job=job, settings=settings)

            store.insert_draft({
                "contact_id": contact["id"],
                "company_id": company["id"],
                "job_id": (job or {}).get("id"),
                "subject": subject,
                "body": body,
                "model": model,
                "status": "pending_review",
            })
            store.set_company_state(company["id"], "drafted")
            created += 1
            log(f"  [{i}/{len(contacts)}] drafted -> {contact.get('email')}")
        except Exception as e:
            log(f"  [{i}/{len(contacts)}] ! draft failed for "
                f"{contact.get('email')}: {e}")
    return created
