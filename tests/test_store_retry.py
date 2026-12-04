"""The Supabase transient-connection retry: 'Server disconnected' mid-pipeline
must recover on a fresh client instead of failing the whole run."""

import httpx
import pytest

from app import store_supabase as store


@pytest.fixture(autouse=True)
def fast_retries(monkeypatch):
    monkeypatch.setattr(store, "_RETRY_BACKOFF", 0)


def test_retry_recovers_after_disconnects():
    calls = {"n": 0}

    @store._retryable
    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise httpx.RemoteProtocolError("Server disconnected")
        return "ok"

    assert flaky() == "ok"
    assert calls["n"] == 3


def test_retry_gives_up_and_raises():
    @store._retryable
    def dead():
        raise httpx.RemoteProtocolError("Server disconnected")

    with pytest.raises(httpx.RemoteProtocolError):
        dead()


def test_non_transient_errors_not_retried():
    calls = {"n": 0}

    @store._retryable
    def bad_query():
        calls["n"] += 1
        raise ValueError("not a connection problem")

    with pytest.raises(ValueError):
        bad_query()
    assert calls["n"] == 1  # no retries on non-transport errors


def test_public_store_functions_are_wrapped():
    # Spot-check that the module-bottom auto-wrap actually applied.
    for fn in (store.get_settings, store.insert_jobs, store.upsert_company,
               store.claim_draft_for_send, store.get_ats_companies):
        assert hasattr(fn, "__wrapped__"), fn


def test_db_itself_not_wrapped():
    assert not hasattr(store.db, "__wrapped__")
