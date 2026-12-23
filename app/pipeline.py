"""Orchestration: fetch jobs -> new companies -> find CEO/CTO/HR -> draft.

Nothing here sends email. Drafts land in the review queue at
status='pending_review' and stop there until you approve them in the
dashboard. Sending lives in app/sender.py.
"""

import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context

from app import config, store, enrich, drafter, profiles, starter, usage
from scraper.fetch import fetch_all, filter_postings


def run_pipeline(*, do_enrich=True, do_draft=True, company_limit=None, log=None):
    """One full pass. Returns a summary dict.

    company_limit bounds contact discovery. Drafting and address checks also
    make provider requests.
    """
    if company_limit is not None and company_limit < 0:
        raise ValueError("Company limit cannot be negative.")
    with usage.RunUsage() as counts:
        return _run(do_enrich, do_draft, company_limit, log, counts)


def _run(do_enrich, do_draft, company_limit, log, counts):
    settings = {**config.limit_defaults(), **store.get_settings()}
    if company_limit is None:
        company_limit = settings["company_limit"]
    contacts_limit = settings["max_contacts_per_company"]
    draft_limit = settings["max_drafts_per_run"]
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
        source_limits = {name: settings[f"{name}_limit"] for name in
                         ("themuse", "arbeitnow", "himalayas", "jobicy", "hackernews")}
        raw = fetch_all(ats, log=_log, source_limits=source_limits)
        summary["jobs_fetched"] = len(raw)
        _log(f"Total postings fetched: {len(raw)}")

        matched = filter_postings(raw, location_mode=config.LOCATION_MODE,
                                  max_years=settings["max_years_experience"])
        summary["jobs_matched"] = len(matched)
        by_track = {}
        for m in matched:
            by_track[m["role_category"]] = by_track.get(m["role_category"], 0) + 1
        track_breakdown = ", ".join(f"{k}:{v}" for k, v in sorted(by_track.items()))
        _log(f"Matched the early-career engineering filter: {len(matched)}"
             f"{f' ({track_breakdown})' if track_breakdown else ''}")

        # ── 2. Store new jobs + companies ────────────────────────────────
        if matched:
            known = store.existing_job_uids(m["uid"] for m in matched if m["uid"])
            fresh = []
            for posting in matched:
                uid = posting["uid"]
                if not uid or uid in known:
                    continue
                if not posting["company_name"] and posting["source"] != "newsletter":
                    continue
                known.add(uid)
                fresh.append(posting)
            ids, added = store.ensure_companies(p["company_name"] for p in fresh)
            rows = []
            for posting in fresh:
                row = {k: v for k, v in posting.items() if k not in ("company_name", "location_signal")}
                row["company_id"] = ids.get(posting["company_name"])
                rows.append(row)
            inserted = store.insert_jobs(rows)
            summary["companies_new"] = added
            _log(f"New postings stored: {len(inserted)}. Brand-new companies: {added}")
            manual = sum(r["company_id"] is None for r in inserted)
            if manual:
                _log(f"Newsletter leads for manual review on the dashboard: {manual}")

        # ── 3. Enrich ────────────────────
        if do_enrich and not (company_limit and contacts_limit):
            _log("Contact lookup paused by company or contact limit in Settings.")
        elif do_enrich:
            pending = store.companies_by_state("new", limit=company_limit)
            if pending:
                _log(f"Enriching {len(pending)} companies (CEO / CTO / HR)...")
                found = _enrich_companies(pending, _log, contacts_limit)
                summary["contacts_found"] = found
            else:
                _log("No companies awaiting enrichment.")

        # ── 4. Draft ─────────────────────────────────────────────────────
        # Each posting is drafted from the resume track that fits it (see
        # app/profiles.py), so drafting works even before anything is filled
        # into Settings. Dashboard Settings, if present, layer on top.
        if do_draft and not draft_limit:
            _log("Drafting paused in Settings.")
        elif do_draft:
            if not profiles.has_profile(settings):
                _log("Skipping drafting: set up your profile first "
                     "(Settings -> upload your CV).")
                todo = []
            else:
                todo = store.contacts_without_drafts(limit=draft_limit)
            if todo:
                from app import llm
                _log(f"Drafting {len(todo)} emails with {llm.active_model()} "
                     f"(per-role resume profiles + candidate memory)...")
                summary["drafts_created"] = _draft_for_contacts(todo, settings, _log)
            elif profiles.has_profile(settings):
                _log("No contacts awaiting a draft.")

        summary.update(counts)
        _log(f"AI calls: {counts['ai_calls']} including {counts['draft_retries']} draft retries. "
             f"Address validation requests: {counts['address_requests']}.")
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


def _enrich_companies(companies, log, contacts_limit):
    """Domain + contact discovery, parallelized across companies."""
    total_contacts = 0
    jobs = store.latest_jobs(c["id"] for c in companies)

    def work(company):
        job = jobs.get(company["id"])
        posting_email = (job or {}).get("posting_email") or ""
        domain, method = enrich.find_domain(company["name"], posting_email)
        if not domain:
            return company, None, method, []
        contacts = enrich.find_contacts(company["name"], domain, limit=contacts_limit)
        return company, domain, method, contacts

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(copy_context().run, work, c): c for c in companies}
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
            inserted = store.insert_contacts(rows)
            total_contacts += len(inserted)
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
    jobs = store.latest_jobs(c["company_id"] for c in contacts)
    for i, contact in enumerate(contacts, 1):
        try:
            company = store.get_company(contact["company_id"])
            if not company:
                continue

            job = jobs.get(company["id"])
            subject, body, model, guard_note = drafter.draft_email(
                contact=contact, company=company, job=job, settings=settings)

            draft = store.insert_pending_draft({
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
            if not draft:
                continue
            if company.get("outreach_state") != "contacted":
                store.set_company_state(company["id"], "drafted")
            created += 1
            track = (job or {}).get("role_category") or "dev"
            flag = " (guard-flagged)" if guard_note else ""
            log(f"  [{i}/{len(contacts)}] drafted [{track}]{flag} -> {contact.get('email')}")
        except Exception as e:
            log(f"  [{i}/{len(contacts)}] ! draft failed for "
                f"{contact.get('email')}: {e}")
    return created
