"""Orchestration: fetch jobs -> new companies -> find CEO/CTO/HR -> draft.

Nothing here sends email. Drafts land in the review queue at
status='pending_review' and stop there until you approve them in the
dashboard. Sending lives in app/sender.py.
"""

import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from app import config, store, enrich, drafter, profiles, starter
from scraper.fetch import fetch_all, filter_postings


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
        try:
            starter.seed_ats_companies_if_empty(log=_log)
        except Exception as e:  # a bad starter file must not fail the run
            _log(f"Could not load starter job boards: {e}")
        _log("Fetching from all sources...")
        ats = store.get_ats_companies()
        raw = fetch_all(ats, log=_log)
        summary["jobs_fetched"] = len(raw)
        _log(f"Total postings fetched: {len(raw)}")

        matched = filter_postings(raw, location_mode=config.LOCATION_MODE)
        summary["jobs_matched"] = len(matched)
        by_track = {}
        for m in matched:
            by_track[m["role_category"]] = by_track.get(m["role_category"], 0) + 1
        track_breakdown = ", ".join(f"{k}:{v}" for k, v in sorted(by_track.items()))
        _log(f"Matched the early-career engineering filter: {len(matched)}"
             f"{f' ({track_breakdown})' if track_breakdown else ''}")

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
                    "role_category": posting["role_category"],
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
                _log(f"Enriching {len(pending)} companies (CEO / CTO / HR)...")
                found = _enrich_companies(pending, _log)
                summary["contacts_found"] = found
            else:
                _log("No companies awaiting enrichment.")

        # ── 4. Draft ─────────────────────────────────────────────────────
        # Each posting is drafted from the resume track that fits it (see
        # app/profiles.py), so drafting works even before anything is filled
        # into Settings. Dashboard Settings, if present, layer on top.
        if do_draft:
            settings = store.get_settings()
            if not profiles.has_profile(settings):
                _log("Skipping drafting: set up your profile first "
                     "(Settings -> upload your CV).")
                todo = []
            else:
                todo = store.contacts_without_drafts(limit=company_limit * 3)
            if todo:
                from app import llm
                _log(f"Drafting {len(todo)} emails with {llm.active_model()} "
                     f"(per-role resume profiles + candidate memory)...")
                summary["drafts_created"] = _draft_for_contacts(todo, settings, _log)
            elif profiles.has_profile(settings):
                _log("No contacts awaiting a draft.")

        store.finish_run(run["id"], status="done", log="\n".join(lines)[-8000:], **{
            k: v for k, v in summary.items() if k != "run_id"
        })
        _log("Run complete.")
        return summary

    except Exception as e:
        _log(f"FAILED: {e}")
        _log(traceback.format_exc()[-2000:])
        store.finish_run(run["id"], status="failed", log="\n".join(lines)[-8000:])
        raise


def _enrich_companies(companies, log):
    """Domain + contact discovery, parallelized across companies."""
    total_contacts = 0

    def work(company):
        job = store.latest_job_for_company(company["id"])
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

            if not domain:
                store.upsert_company(company["name"], domain_method=method)
                store.set_company_state(company["id"], "no_contact",
                                        notes="no domain found")
                log(f"  [{i}] -- {company['name']}: no domain")
                continue

            store.upsert_company(company["name"], domain=domain, domain_method=method)

            rows = [{**c, "company_id": company["id"]} for c in contacts]
            store.insert_contacts(rows)
            total_contacts += len(rows)
            store.set_company_state(
                company["id"], "enriched" if rows else "no_contact",
                notes=None if rows else "no address there takes mail")

            named = sum(1 for c in contacts if c["full_name"])
            log(f"  [{i}] OK {company['name']} -> {domain} "
                f"({len(rows)} contacts, {named} named)")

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
            subject, body, model, guard_note = drafter.draft_email(
                contact=contact, company=company, job=job, settings=settings)

            store.insert_draft({
                "contact_id": contact["id"],
                "company_id": company["id"],
                "job_id": (job or {}).get("id"),
                "subject": subject,
                "body": body,
                "model": model,
                "status": "pending_review",
                # Guard violations that survived the retry land in `error` so
                # the review queue shows them as a banner on the draft.
                "error": guard_note or None,
            })
            store.set_company_state(company["id"], "drafted")
            created += 1
            track = (job or {}).get("role_category") or "dev"
            flag = " (guard-flagged)" if guard_note else ""
            log(f"  [{i}/{len(contacts)}] drafted [{track}]{flag} -> {contact.get('email')}")
        except Exception as e:
            log(f"  [{i}/{len(contacts)}] ! draft failed for "
                f"{contact.get('email')}: {e}")
    return created
