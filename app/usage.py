"""Count app-level provider requests in one pipeline run, excluding key data."""

from contextvars import ContextVar
from threading import Lock

_current = ContextVar("pipeline_usage", default=None)


class RunUsage:
    def __init__(self):
        self.lock = Lock()
        self.counts = {"provider_stats": {}, "contact_sources": {}, "ai_calls": 0,
                       "draft_retries": 0, "address_requests": 0}

    def __enter__(self):
        self.token = _current.set(self)
        return self.counts

    def __exit__(self, *exc):
        _current.reset(self.token)


def record(key):
    run = _current.get()
    if run:
        with run.lock:
            run.counts[key] += 1


def provider_result(name, error=""):
    """Count successful requests, including empty searches. Never store provider payloads."""
    run = _current.get()
    if run:
        with run.lock:
            row = run.counts["provider_stats"].setdefault(
                name, {"requests": 0, "successful": 0, "errors": {}})
            row["requests"] += 1
            if error:
                errors = row["errors"]
                errors[error] = errors.get(error, 0) + 1
            else:
                row["successful"] += 1


def contact_found(source):
    run = _current.get()
    if run:
        with run.lock:
            sources = run.counts["contact_sources"]
            sources[source] = sources.get(source, 0) + 1
