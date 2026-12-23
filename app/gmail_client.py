"""Sends approved drafts through Gmail SMTP or the Gmail API.

OAuth mode: a one-time local OAuth consent (scripts/gmail_auth.py) produces a
refresh token. The server exchanges that for short-lived access tokens on
demand, so no browser flow is ever needed in production.

OAuth scope is gmail.send only -- this app can send mail and nothing else. It
cannot read your inbox.
"""

import base64
import email.utils
import mimetypes
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app import config

SCOPES = ["https://www.googleapis.com/auth/gmail.send"]
TOKEN_URI = "https://oauth2.googleapis.com/token"
SMTP_HOST, SMTP_PORT = "smtp.gmail.com", 587

AUTH_HELP = (
    "Gmail rejected the App Password. Check that 2-Step Verification is on "
    "for the account, then create the App Password again at "
    "https://myaccount.google.com/apppasswords and re-run ./setup.sh. If it "
    "won't let you create one, your Workspace admin may have turned app "
    "passwords off; the advanced Google Cloud route (GOOGLE_* values) is "
    "then needed."
)


class DeliveryRejected(RuntimeError):
    """The message was rejected or could not be submitted."""


class DailyLimitReached(RuntimeError):
    """Gmail refused the send because the daily sending limit is used up."""


def sender_email():
    return config.SENDER_EMAIL


def method():
    """Use local OAuth credentials when complete, otherwise SMTP."""
    if (config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET
            and config.GOOGLE_REFRESH_TOKEN):
        return "oauth"
    if config.GMAIL_APP_PASSWORD and config.SENDER_EMAIL:
        return "app_password"
    return None


def _credentials():
    missing = [n for n, v in [
        ("GOOGLE_CLIENT_ID", config.GOOGLE_CLIENT_ID),
        ("GOOGLE_CLIENT_SECRET", config.GOOGLE_CLIENT_SECRET),
        ("GOOGLE_REFRESH_TOKEN", config.GOOGLE_REFRESH_TOKEN),
    ] if not v]
    if missing:
        raise RuntimeError(
            f"Gmail is not configured: {', '.join(missing)} missing. "
            f"Run ./setup.sh -- see SETUP.md step 6."
        )
    return Credentials(
        token=None,
        refresh_token=config.GOOGLE_REFRESH_TOKEN,
        token_uri=TOKEN_URI,
        client_id=config.GOOGLE_CLIENT_ID,
        client_secret=config.GOOGLE_CLIENT_SECRET,
        scopes=SCOPES,
    )


def service():
    return build("gmail", "v1", credentials=_credentials(), cache_discovery=False)


def _smtp_session(timeout=30):
    """Context manager-ish: returns a logged-in SMTP connection."""
    address, password = config.SENDER_EMAIL, config.GMAIL_APP_PASSWORD
    smtp = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=timeout)
    try:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(address, password)
    except BaseException:
        _quit(smtp)
        raise
    return smtp


def _quit(smtp):
    try:
        smtp.quit()
    except Exception:
        pass


def _translate(e):
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return DeliveryRejected(AUTH_HELP)
    if isinstance(e, smtplib.SMTPResponseException) and e.smtp_code == 550:
        text = e.smtp_error
        text = text.decode("utf-8", "replace") if isinstance(text, bytes) else str(text)
        if "5.4.5" in text or "daily" in text.lower():
            return DailyLimitReached(text)
    if isinstance(e, (smtplib.SMTPResponseException, smtplib.SMTPRecipientsRefused)):
        return DeliveryRejected(f"Gmail SMTP error: {e}")
    return RuntimeError(f"Gmail SMTP error: {e}")


def _send_smtp(msg):
    address = sender_email()
    domain = address.split("@", 1)[1] if "@" in address else ""
    msg["Message-ID"] = email.utils.make_msgid(domain=domain or "localhost")
    try:
        smtp = _smtp_session()
    except (smtplib.SMTPException, OSError) as e:
        # Connection and login failures happen before any message is submitted.
        raise DeliveryRejected(str(_translate(e))) from e
    try:
        smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        raise _translate(e) from e
    finally:
        _quit(smtp)
    return msg["Message-ID"]


def send_email(*, to, subject, body, sender=None, attachments=None):
    """Sends one plain-text email, optionally with file attachments.
    attachments: list of (file_path_or_bytes, display_filename) tuples -- the
    recipient sees display_filename, not the local file name. Returns the Gmail message
    id. Raises RuntimeError with a readable message on API failure."""
    if not to or "@" not in to:
        raise DeliveryRejected(f"Invalid recipient address: {to!r}")
    if method() is None:
        raise DeliveryRejected("Gmail is not set up: run ./setup.sh")

    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg["From"] = sender or sender_email() or "me"
    msg.set_content(body)

    for path, display_name in (attachments or []):
        data = path if isinstance(path, bytes) else Path(path).read_bytes()
        ctype = mimetypes.guess_type(display_name)[0] or "application/octet-stream"
        maintype, subtype = ctype.split("/", 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype,
                           filename=display_name)

    if method() == "app_password":
        return _send_smtp(msg)

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    try:
        sent = (service().users().messages()
                .send(userId="me", body={"raw": raw}).execute())
        return sent.get("id", "")
    except HttpError as e:
        error = DeliveryRejected if 400 <= e.status_code < 500 else RuntimeError
        raise error(f"Gmail API error {e.status_code}: {e.reason}") from e


CHECK_TIMEOUT = 8        # seconds; the dashboard check must not hang a page load
CHECK_CACHE_SECONDS = 300
_check_cache = {}        # (method, sender email) -> (expires_at, result)
_check_lock = threading.Lock()


def recent_check():
    """Display the last explicit check for five minutes without contacting Gmail."""
    key = (method(), sender_email())
    with _check_lock:
        hit = _check_cache.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    return None


def check_connection():
    """Run a fresh check when requested from the dashboard or setup."""
    key = (method(), sender_email())
    result = _check_connection()
    with _check_lock:
        _check_cache[key] = (time.monotonic() + CHECK_CACHE_SECONDS, result)
    return result


def _check_connection():
    """Cheap health check for the dashboard. Returns (ok, detail).

    Deliberately does NOT call users.getProfile() -- that method needs a
    read-type scope (gmail.readonly/metadata/modify), and this app only
    ever requests gmail.send (send-only, can't read your inbox, by
    design). Calling it would 403 with 'insufficient authentication
    scopes' even when everything is configured correctly -- that's not a
    bug, it's the scope doing exactly what it's supposed to.

    Instead this just refreshes the OAuth token, which validates the
    client id/secret and refresh token against Google's own token
    endpoint -- confirms the credentials are real and not revoked,
    without touching Gmail-specific permissions at all."""
    chosen = method()
    if chosen is None:
        return False, "not set up"
    try:
        if chosen == "app_password":
            _quit(_smtp_session(timeout=CHECK_TIMEOUT))
            return True, f"{sender_email()} (app password)"
        creds = _credentials()
        creds.refresh(Request())
        return True, f"{sender_email()} (Google Cloud)"
    except (smtplib.SMTPException, OSError) as e:
        return False, str(_translate(e))
    except Exception as e:
        return False, str(e)
