#!/usr/bin/env python3
"""Check every stored contact's address; fix or retire the ones that bounce.

    python3 scripts/check_emails.py           # report what would change
    python3 scripts/check_emails.py --apply   # make the changes

New contacts are checked as they're found and every send is re-checked
(app/mailcheck.py); this is for contacts stored before that existed. Costs
about 1 enrich.so credit per address (nothing for a 'risky' answer), plus a
few more per replacement search.

For each address that won't take mail:
  * already sent to  -> if the mailbox doesn't exist, those drafts become
                        'bounced', and a working replacement (if found) is
                        added as a new contact for the next run to draft.
                        Unconfirmed guesses that were sent are left alone.
  * draft in review  -> the address is swapped for a working replacement (an
                        approved draft goes back to review so you see the new
                        recipient), or the draft becomes 'undeliverable'
  * not drafted yet  -> swapped for a replacement, or the contact is deleted
                        (nothing is attached to it) with the reason in the
                        company's notes
Replacements: another role inbox (jobs@, hiring@, ...) for a guessed
careers@ address; Prospeo's verified address for a named person.
"""

import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import enrich, mailcheck, store, tenant  # noqa: E402

OPEN = ("pending_review", "approved")
# Companies in other states (new, replied, skipped) are left as they are.
SETTLED_STATES = ("enriched", "drafted", "contacted", "no_contact")


def _replacement(contact, email, chk, company_name):
    """(email, source, verified) for a working address to use instead, or None."""
    domain = email.split("@")[-1]
    if contact.get("email_source") == "guessed":
        if mailcheck.dead_domain(chk):
            return None
        found, found_chk = enrich.find_role_inbox(domain, skip={email})
        if not found or found_chk["result"] == "unknown":
            return None
        return found, "guessed", found_chk["result"] == "valid"
    name = (contact.get("full_name") or "").split()
    if not name:
        return None
    found = enrich.prospeo_email(name[0], " ".join(name[1:]), company_name, domain)
    if not found or found.lower() == email.lower():
        return None
    return enrich.checked(found, "prospeo")


def _assess(contact, statuses, company_name):
    """Network only (checks + replacement search); changes nothing."""
    email = contact["email"].strip()
    chk = mailcheck.check(email)
    out = {"contact": contact, "email": email, "chk": chk,
           "problem": None, "replacement": None}
    if chk["result"] == "unknown":
        return out
    out["problem"] = mailcheck.problem(
        chk, guessed=contact.get("email_source") == "guessed")
    # A sent, unconfirmed guess may well have arrived: don't email it twice.
    sent_unconfirmed = "sent" in statuses and chk["result"] != "invalid"
    if out["problem"] and not sent_unconfirmed:
        out["replacement"] = _replacement(contact, email, chk, company_name)
    return out


def _for_draft(fn, draft):
    """Draft writes only reach the current user's drafts (app/tenant.py), and
    this script covers everyone's, so each write runs as the draft's user."""
    def call(*args):
        uid = draft.get("user_id") or tenant.OWNER_ID
        with tenant.acting_as({"id": uid, "role": "user"}):
            return fn(*args)
    return call


def main():
    apply = "--apply" in sys.argv[1:]
    contacts = [c for c in store.all_contacts() if (c.get("email") or "").strip()]
    companies = {c["id"]: c for c in store.all_companies()}
    drafts_by_contact = defaultdict(list)
    for d in store.all_drafts():
        drafts_by_contact[d["contact_id"]].append(d)
    taken = {(c["company_id"], c["email"].strip().lower()) for c in contacts}

    print(f"Checking {len(contacts)} addresses"
          f"{'' if apply else ' (dry run: nothing is changed, pass --apply)'}...")
    tally = Counter()
    notes = defaultdict(list)       # company_id -> reasons, for its notes
    touched = set()                 # company ids whose state may change

    def act(what, line, fn=None, *args):
        tally[what] += 1
        print(f"  {what:<22} {line}")
        if apply and fn:
            fn(*args)

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(
            _assess, c, {d["status"] for d in drafts_by_contact[c["id"]]},
            (companies.get(c["company_id"]) or {}).get("name", ""))
            for c in contacts]
        for fut in as_completed(futures):
            a = fut.result()
            c, email, chk, problem = a["contact"], a["email"], a["chk"], a["problem"]
            cid = c["company_id"]
            company = (companies.get(cid) or {}).get("name", "?")
            tally[chk["result"]] += 1
            if chk["result"] == "unknown":
                act("couldn't check", f"{email}: {chk['message']}")
                continue

            verified = chk["result"] == "valid"
            if not problem:
                if bool(c.get("verified")) != verified:
                    tally["verified flag fixed"] += 1
                    if apply:
                        store.update_contact(c["id"], {"verified": verified})
                continue

            drafts = drafts_by_contact[c["id"]]
            sent = [d for d in drafts if d["status"] == "sent"]
            open_ = [d for d in drafts if d["status"] in OPEN]
            repl = a["replacement"]
            if repl and (cid, repl[0].lower()) in taken:
                repl = None  # that address is already a contact there
            if repl:
                taken.add((cid, repl[0].lower()))
            new = f" -> {repl[0]}" if repl else ""

            if sent and chk["result"] != "invalid":
                act("sent, unconfirmed", f"{company}: {email} ({problem}); left as sent")
                continue

            touched.add(cid)
            if sent:
                for d in sent:
                    act("marked bounced", f"{company}: {email} ({problem})",
                        _for_draft(store.update_draft, d), d["id"],
                        {"status": "bounced", "error": f"[bounced] {email}: {problem}"[:500]})
                for d in open_:
                    act("undeliverable", f"{company}: {email} ({problem})",
                        _for_draft(store.update_draft, d), d["id"],
                        {"status": "undeliverable", "error": f"[not sent] {email}: {problem}"[:500]})
                if repl:
                    row = {k: c.get(k) or "" for k in (
                        "full_name", "title", "persona", "linkedin_url", "city", "country")}
                    act("replacement added", f"{company}: {email}{new}",
                        store.insert_contacts, [{**row, "company_id": cid, "email": repl[0],
                                                 "email_source": repl[1], "verified": repl[2]}])
                else:
                    notes[cid].append(f"{email} bounced, no working replacement found")
                continue

            if repl:
                act("address replaced", f"{company}: {email}{new}",
                    store.update_contact, c["id"],
                    {"email": repl[0], "email_source": repl[1], "verified": repl[2]})
                for d in open_:
                    # Back to review either way, so the new recipient is seen
                    # before anything goes out.
                    act("back to review", f"{company}: draft {d['id']} now to {repl[0]}",
                        _for_draft(store.update_draft_if_status, d), d["id"], {
                            "status": "pending_review",
                            "error": f"Recipient changed: {email} won't work "
                                     f"({problem}); now addressed to {repl[0]}."[:500]},
                        list(OPEN))
            elif open_:
                for d in open_:
                    act("undeliverable", f"{company}: {email} ({problem})",
                        _for_draft(store.update_draft, d), d["id"],
                        {"status": "undeliverable", "error": f"[not sent] {email}: {problem}"[:500]})
            elif not drafts:
                act("contact deleted", f"{company}: {email} ({problem})",
                    store.delete_contact, c["id"])
                notes[cid].append(f"{email} dropped: {problem}")

    if apply:
        drafts_now = defaultdict(list)
        for d in store.all_drafts():
            drafts_now[d["company_id"]].append(d)
        for cid in touched:
            _settle(cid, companies.get(cid) or {}, drafts_now[cid], notes.get(cid, []))

    print("\nSummary: " + ", ".join(f"{k}: {v}" for k, v in sorted(tally.items())))
    if not apply:
        print("Dry run. Re-run with --apply to make these changes.")


def _settle(company_id, company, drafts, reasons):
    """Re-derive a touched company's outreach_state from what it now has."""
    if company.get("outreach_state") not in SETTLED_STATES:
        return
    contacts = store.contacts_for_company(company_id)
    statuses = [d["status"] for d in drafts]
    drafted = {d["contact_id"] for d in drafts}
    if "sent" in statuses:
        state = "contacted"
    elif any(s in OPEN for s in statuses):
        state = "drafted"
    elif any(c["id"] not in drafted for c in contacts):
        state = "enriched"
    else:
        state = "no_contact"
    notes = None
    if reasons:
        notes = " | ".join(filter(None, [company.get("notes"), *reasons]))[:1000]
    if state != company.get("outreach_state") or notes:
        store.set_company_state(company_id, state, notes=notes)


if __name__ == "__main__":
    main()
