"""Does an address actually take mail? Asked before anything is sent to it.

Bounces were eating sends: most guessed careers@ inboxes don't exist, some
provider-found addresses are stale, and slug-guessed domains sometimes have
no mail server at all. Every bounce also counts against the Gmail account's
sender reputation. So an address is checked when a contact is found
(app/enrich.py), again right before Gmail (app/sender.py), and existing data
can be swept with scripts/check_emails.py.

The selected verifier is used for the entire check. An unavailable verifier
returns unknown and blocks delivery without disclosing the address elsewhere.
"""

import time

import requests

from app import providers, store, usage

VALIDATE_URL = "https://dev.enrich.so/api/v3/email-validation"


def _unknown(why):
    return {"result": "unknown", "message": why, "catch_all": False}


def _verdict(name, body):
    if not isinstance(body, dict):
        return None
    data = body if name == "bouncer" else body.get("data")
    if not isinstance(data, dict) or body.get("success") is False:
        return None
    if name == "enrich":
        result = data.get("result")
        if result in ("valid", "invalid", "risky"):
            return {"result": result, "message": str(data.get("message") or result),
                    "catch_all": bool(data.get("isCatchAll"))}
        return None
    status = data.get("status")
    if not isinstance(status, str):
        return None
    if name == "hunter":
        result = {"valid": "valid", "invalid": "invalid", "accept_all": "risky",
                  "disposable": "invalid", "unknown": "unknown"}.get(status)
        catch_all = status == "accept_all" or data.get("accept_all") is True
    else:
        result = {"deliverable": "valid", "undeliverable": "invalid",
                  "risky": "risky", "unknown": "unknown"}.get(status)
        domain = data.get("domain")
        catch_all = isinstance(domain, dict) and domain.get("acceptAll") == "yes"
    if result:
        return {"result": "risky" if catch_all and result == "valid" else result,
                "message": f"{providers.CATALOG[name][0]} {status}", "catch_all": catch_all}


def check(email):
    settings = store.get_settings()
    name = providers.verifier(settings)
    key = providers.key(name, settings) if name else ""
    if not key:
        return _unknown("Select an available verifier in Settings and unlock the keyring")
    label = providers.CATALOG[name][0] + " verification"
    retries = settings["max_address_retries"]
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(2 * attempt)
        try:
            usage.record("address_requests")
            options = dict(timeout=60, allow_redirects=False,
                           headers={"x-api-key": key, "Accept": "application/json"})
            if name == "enrich":
                resp = requests.post(VALIDATE_URL, json={"email": email}, **options)
            else:
                url = ("https://api.hunter.io/v2/email-verifier" if name == "hunter"
                       else "https://api.usebouncer.com/v1.1/email/verify")
                resp = requests.get(url, params={"email": email}, **options)
            if resp.status_code == 200:
                verdict = _verdict(name, resp.json())
                if verdict:
                    usage.provider_result(label, "Unknown result" if verdict["result"] == "unknown" else "")
                    return verdict
                why = "unexpected address validation response"
                usage.provider_result(label, why)
                continue
        except (requests.RequestException, ValueError):
            why = "verification request or response failed"
            usage.provider_result(label, why)
            continue
        if name == "hunter" and resp.status_code == 202:
            why = "Hunter verification still pending"
            usage.provider_result(label, why)
            continue
        why = f"address validation error {resp.status_code}"
        usage.provider_result(label, f"HTTP {resp.status_code}")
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
