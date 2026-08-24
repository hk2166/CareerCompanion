import threading
import requests

DEFAULT_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; gtm-job-scraper/1.0)"}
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
