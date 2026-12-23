"""Count app-level provider requests in one pipeline run, excluding key data."""

from contextvars import ContextVar
from threading import Lock

_current = ContextVar("pipeline_usage", default=None)


class RunUsage:
    def __init__(self):
        self.lock = Lock()
        self.counts = {"ai_calls": 0, "draft_retries": 0, "address_requests": 0}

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
