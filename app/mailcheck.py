"""Does an address actually take mail? Asked before anything is sent to it.

Bounces were eating sends: most guessed careers@ inboxes don't exist, some
provider-found addresses are stale, and slug-guessed domains sometimes have
no mail server at all. Every bounce also counts against the Gmail account's
sender reputation. So an address is checked when a contact is found
(app/enrich.py), again right before Gmail (app/sender.py), and existing data
can be swept with scripts/check_emails.py.

The check is enrich.so's email validation, on the same ENRICH_API_KEY as
discovery: 1 credit per address, nothing for a 'risky' answer. Results:
  valid   -- the mail server confirmed the mailbox exists
  invalid -- it doesn't, or the domain takes no mail: sending would bounce
  risky   -- couldn't tell (catch-all domain, Google/Microsoft not saying)
  unknown -- ours, not enrich.so's: the check itself failed (no key, network,
             out of credits). Says nothing about the address.
"""

import time

import requests

from app import config, store, usage

VALIDATE_URL = "https://dev.enrich.so/api/v3/email-validation"


def _unknown(why):
    return {"result": "unknown", "message": why, "catch_all": False}


def check(email):
    """{'result': 'valid'|'invalid'|'risky'|'unknown', 'message': str,
    'catch_all': bool}. Never raises."""
    if not config.ENRICH_API_KEY:
        return _unknown("ENRICH_API_KEY not set")
    why = ""
    retries = store.get_settings()["max_address_retries"]
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(2 * attempt)
        try:
            usage.record("address_requests")
            resp = requests.post(VALIDATE_URL, json={"email": email}, timeout=60,
                                 headers={"x-api-key": config.ENRICH_API_KEY,
                                          "Content-Type": "application/json",
                                          "Accept": "application/json"})
        except requests.RequestException as e:
            why = f"network error: {e}"
            continue
        if resp.status_code == 200:
            try:
                payload = resp.json()
                data = payload.get("data") if isinstance(payload, dict) else None
                if not isinstance(data, dict):
                    data = {}
            except ValueError:
                data = {}
            if data.get("result") in ("valid", "invalid", "risky"):
                return {"result": data["result"],
                        "message": str(data.get("message") or data["result"]),
                        "catch_all": bool(data.get("isCatchAll"))}
            why = "unexpected address validation response"
            continue
        why = f"address validation error {resp.status_code}"
        # Bad key / out of credits / bad request won't fix themselves.
        if resp.status_code != 429 and resp.status_code < 500:
            break
    return _unknown(why)


def problem(chk, *, guessed):
    """Why not to email this address, or None. An 'unknown' check gets None:
    it says nothing about the address, so each caller decides what to do.

    guessed: we made the address up (careers@domain) rather than a provider
    finding it for a named person. An unconfirmed guess is more likely wrong
    than right, so it needs a definite answer -- unless the domain is
    catch-all, which accepts mail for any address and so never bounces it."""
    if chk["result"] == "invalid":
        return f"address doesn't exist ({chk['message']})"
    if chk["result"] == "risky" and guessed and not chk["catch_all"]:
        return f"guessed address that couldn't be confirmed ({chk['message']})"
    return None


def dead_domain(chk):
    """The whole domain takes no mail ('Invalid domain or no MX records',
    'Invalid TLD'), so no other address there will work either."""
    msg = chk["message"].lower()
    return chk["result"] == "invalid" and any(w in msg for w in ("domain", "mx", "tld"))
