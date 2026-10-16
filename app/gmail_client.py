"""Sends approved drafts through the Gmail API as you.

Auth model: a one-time local OAuth consent (scripts/gmail_auth.py) produces a
refresh token. The server exchanges that for short-lived access tokens on
demand, so no browser flow is ever needed in production.

Scope is gmail.send only -- this app can send mail and nothing else. It
cannot read your inbox.
"""

import base64
import mimetypes
from email.message import EmailMessage
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app import config

SCOPES = ["https://www.googleapis.com/auth/gmail.send"]
TOKEN_URI = "https://oauth2.googleapis.com/token"


def _credentials():
    missing = [n for n, v in [
        ("GOOGLE_CLIENT_ID", config.GOOGLE_CLIENT_ID),
        ("GOOGLE_CLIENT_SECRET", config.GOOGLE_CLIENT_SECRET),
        ("GOOGLE_REFRESH_TOKEN", config.GOOGLE_REFRESH_TOKEN),
    ] if not v]
    if missing:
        raise RuntimeError(
            f"Gmail is not configured: {', '.join(missing)} missing. "
            f"Run scripts/gmail_auth.py -- see SETUP.md step 5."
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


def send_email(*, to, subject, body, sender=None, attachments=None):
    """Sends one plain-text email, optionally with file attachments.
    attachments: list of (file_path_or_bytes, display_filename) tuples -- the
    recipient sees display_filename, not the local file name. Returns the Gmail message
    id. Raises RuntimeError with a readable message on API failure."""
    if not to or "@" not in to:
        raise RuntimeError(f"Invalid recipient address: {to!r}")

    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg["From"] = sender or config.SENDER_EMAIL or "me"
    msg.set_content(body)

    for path, display_name in (attachments or []):
        data = path if isinstance(path, bytes) else Path(path).read_bytes()
        ctype = mimetypes.guess_type(display_name)[0] or "application/octet-stream"
        maintype, subtype = ctype.split("/", 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype,
                           filename=display_name)

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    try:
        sent = (service().users().messages()
                .send(userId="me", body={"raw": raw}).execute())
        return sent.get("id", "")
    except HttpError as e:
        raise RuntimeError(f"Gmail API error {e.status_code}: {e.reason}") from e


def check_connection():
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
    try:
        creds = _credentials()
        creds.refresh(Request())
        return True, config.SENDER_EMAIL or "credentials valid"
    except Exception as e:
        return False, str(e)
