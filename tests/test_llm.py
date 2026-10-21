"""Provider routing: Claude when ANTHROPIC_API_KEY is set, DeepSeek fallback
otherwise, clear error when neither is configured. Plus failover across
comma-separated Anthropic keys, against a fake SDK client (no network)."""

from types import SimpleNamespace

import anthropic
import httpx2 as httpx
import pytest

from app import config, llm


def test_anthropic_preferred_when_key_set(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(config, "ANTHROPIC_MODEL", "claude-opus-5")
    assert llm.anthropic_active()
    assert llm.active_model() == "claude-opus-5"


def test_deepseek_fallback_when_no_anthropic_key(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(config, "DEEPSEEK_MODEL", "deepseek-chat")
    assert not llm.anthropic_active()
    assert llm.active_model() == "deepseek-chat"


def test_clear_error_when_nothing_configured(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "")

    class Dummy:
        pass

    with pytest.raises(RuntimeError, match="No LLM configured"):
        llm.complete_structured(system="s", messages=[], schema=Dummy)


# ── Key failover ───────────────────────────────────────────────────────────

def _status_error(cls, status, message="nope"):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls(message, response=httpx.Response(status, request=request), body=None)


OK = SimpleNamespace(stop_reason="end_turn", parsed_output="parsed")


def _fake_keys(monkeypatch, outcomes):
    """outcomes: {key: exception or None (success)}. Returns the call log of
    (key, max_retries) in the order keys were tried."""
    calls = []

    def fake_client(key, max_retries):
        def parse(**kwargs):
            calls.append((key, max_retries))
            if outcomes[key]:
                raise outcomes[key]
            return OK
        return SimpleNamespace(messages=SimpleNamespace(parse=parse))

    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", ", ".join(outcomes))
    monkeypatch.setattr(llm, "_client", fake_client)
    monkeypatch.setattr(llm, "_preferred_key", 0)
    return calls


def _call():
    return llm.complete_structured(system="s", messages=[], schema=object)


@pytest.mark.parametrize("error", [
    _status_error(anthropic.AuthenticationError, 401),
    _status_error(anthropic.RateLimitError, 429),
    _status_error(anthropic.APIStatusError, 402),
    _status_error(anthropic.BadRequestError, 400, "Your credit balance is too low"),
    _status_error(anthropic.InternalServerError, 529),
    anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")),
])
def test_failing_key_hands_over_to_the_next(monkeypatch, error):
    calls = _fake_keys(monkeypatch, {"k1": error, "k2": None})
    assert _call() == "parsed"
    # The first key fails fast (no SDK retries); the last keeps them.
    assert calls == [("k1", 0), ("k2", 2)]


def test_bad_request_is_not_retried_on_other_keys(monkeypatch):
    calls = _fake_keys(monkeypatch, {
        "k1": _status_error(anthropic.BadRequestError, 400, "messages: bad"),
        "k2": None})
    with pytest.raises(RuntimeError, match="Claude API error 400"):
        _call()
    assert [k for k, _ in calls] == ["k1"]


def test_all_keys_failing_names_each_failure(monkeypatch):
    _fake_keys(monkeypatch, {
        "k1": _status_error(anthropic.RateLimitError, 429),
        "k2": _status_error(anthropic.AuthenticationError, 401),
        "k3": _status_error(anthropic.RateLimitError, 429)})
    with pytest.raises(RuntimeError) as e:
        _call()
    msg = str(e.value)
    assert "All 3" in msg and "key 1: error 429" in msg and "key 2: error 401" in msg
    assert "k1" not in msg.replace("key 1", "")  # the keys themselves never leak


def test_next_call_starts_from_the_key_that_worked(monkeypatch):
    calls = _fake_keys(monkeypatch, {
        "k1": _status_error(anthropic.AuthenticationError, 401),
        "k2": None, "k3": None})
    _call()
    calls.clear()
    _call()
    assert calls == [("k2", 0)]  # no wasted request on the dead first key


def test_single_key_keeps_sdk_retries_and_old_message(monkeypatch):
    calls = _fake_keys(monkeypatch, {"k1": _status_error(anthropic.RateLimitError, 429)})
    with pytest.raises(RuntimeError, match="Claude API error 429"):
        _call()
    assert calls == [("k1", 2)]
