import threading
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

DEFAULT_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; job-scraper/1.0)"}
TIMEOUT = 10

_local = threading.local()


def _session():
    """One pooled, keep-alive session per thread -- avoids paying a fresh
    TCP+TLS handshake on every single request, which matters a lot when
    checking tens of thousands of candidate slugs."""
    if not hasattr(_local, "session"):
        s = requests.Session()
        adapter = requests.adapters.HTTPAdapter(pool_connections=20, pool_maxsize=20)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        _local.session = s
    return _local.session


def safe_get(url, **kwargs):
    """GET with a timeout and a friendly UA. Returns a Response or raises
    requests.RequestException, which callers should catch so one bad
    request doesn't take down the whole run."""
    headers = {**DEFAULT_HEADERS, **kwargs.pop("headers", {})}
    return _session().get(url, headers=headers, timeout=TIMEOUT, **kwargs)


def normalize_date(value):
    """Sources report posted dates as ISO strings, RFC-822 strings (RSS), or
    epoch seconds/milliseconds. Returns a UTC ISO-8601 string, the original
    text if it can't be parsed, or '' when empty -- so stored dates sort and
    display consistently."""
    if value is None or value == "":
        return ""
    text = str(value).strip()
    try:
        if text.replace(".", "", 1).isdigit():
            n = float(text)
            if n > 1e11:  # milliseconds
                n /= 1000
            return datetime.fromtimestamp(n, timezone.utc).isoformat()
        if text[:1].isdigit():
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        else:
            dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError, OSError):
        return text


def valid_uid(uid):
    """False for uids built from a missing id ('lever:None', 'wwr:'), which
    would make unrelated postings collide on one dedup key."""
    if not uid:
        return False
    _, _, key = str(uid).partition(":")
    return key.strip() not in ("", "None")
