"""Provider chain (Claude, OpenAI, DeepSeek in LLM_ORDER) with fallback, plus failover across
comma-separated Anthropic keys, against a fake SDK client (no network)."""

from types import SimpleNamespace

import anthropic
import httpx2 as httpx
import pytest
from pydantic import BaseModel

from app import config, llm


def keys(monkeypatch, anthropic="", openai="", deepseek="", order=None):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", anthropic)
    monkeypatch.setattr(config, "OPENAI_API_KEY", openai)
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", deepseek)
    monkeypatch.setattr(config, "LLM_ORDER", order or ["anthropic", "openai", "deepseek"])


def raises(exc):
    def fake(*a, **k):
        raise exc
    return fake


def must_not_be_called(*a, **k):
    raise AssertionError("provider must not be called")


class Out(BaseModel):
    x: int


def test_anthropic_first_when_key_set(monkeypatch):
    keys(monkeypatch, anthropic="sk-ant-test", openai="o")
    monkeypatch.setattr(config, "ANTHROPIC_MODEL", "claude-opus-5-5")
    assert llm.providers() == ["anthropic", "openai"]
    assert llm.active_model() == "claude-opus-5-5"


def test_deepseek_only_when_no_other_key(monkeypatch):
    keys(monkeypatch, deepseek="d")
    monkeypatch.setattr(config, "DEEPSEEK_MODEL", "deepseek-chat")
    assert llm.providers() == ["deepseek"]
    assert llm.active_model() == "deepseek-chat"


def test_order_follows_LLM_ORDER_and_skips_missing_keys(monkeypatch):
    keys(monkeypatch, anthropic="a", deepseek="d",
         order=["deepseek", "bogus", "openai", "anthropic"])
    assert llm.providers() == ["deepseek", "anthropic"]


def test_no_keys_message(monkeypatch):
    keys(monkeypatch)
    assert llm.active_model() == "no AI key set"
    with pytest.raises(RuntimeError, match="No AI key set: add ANTHROPIC_API_KEY, "
                                           "OPENAI_API_KEY or DEEPSEEK_API_KEY"):
        llm.complete_structured(system="s", messages=[], schema=Out)


def test_falls_back_to_next_provider(monkeypatch):
    keys(monkeypatch, anthropic="a", openai="o")
    monkeypatch.setattr(llm, "_anthropic_structured",
                        raises(llm._ProviderFailed("error 529: overloaded")))
    monkeypatch.setattr(llm, "_openai_compatible_structured", lambda p, *a, **k: Out(x=1))
    assert llm.complete_structured(system="s", messages=[], schema=Out).x == 1
    assert llm.last_model() == config.OPENAI_MODEL


def test_refusal_does_not_fall_through(monkeypatch):
    keys(monkeypatch, anthropic="a", openai="o")
    monkeypatch.setattr(llm, "_anthropic_structured", raises(llm.LLMRefusal("declined")))
    monkeypatch.setattr(llm, "_openai_compatible_structured", must_not_be_called)
    with pytest.raises(llm.LLMRefusal):
        llm.complete_structured(system="s", messages=[], schema=Out)


def test_bad_request_does_not_fall_through(monkeypatch):
    keys(monkeypatch, anthropic="a", openai="o")
    monkeypatch.setattr(llm, "_client", lambda key, retries: SimpleNamespace(
        messages=SimpleNamespace(parse=raises(
            _status_error(anthropic.BadRequestError, 400, "messages: bad")))))
    monkeypatch.setattr(llm, "_openai_compatible_structured", must_not_be_called)
    with pytest.raises(RuntimeError, match="Claude API error 400") as e:
        llm.complete_structured(system="s", messages=[], schema=Out)
    assert not isinstance(e.value, llm._ProviderFailed)


def test_all_failing_names_each_provider(monkeypatch):
    keys(monkeypatch, anthropic="a", openai="o", deepseek="d")
    monkeypatch.setattr(llm, "_anthropic_structured",
                        raises(llm._ProviderFailed("error 529: overloaded")))
    monkeypatch.setattr(llm, "_openai_compatible_structured",
                        raises(llm._ProviderFailed("error 429: slow down")))
    with pytest.raises(RuntimeError) as e:
        llm.complete_structured(system="s", messages=[], schema=Out)
    msg = str(e.value)
    assert msg.startswith("All AI providers failed -- anthropic: error 529")
    assert "openai: error 429" in msg and "deepseek: error 429" in msg


def _fake_openai(monkeypatch, content='{"x": 3}', finish="stop", choices=None):
    captured = {}

    class FakeOpenAI:
        def __init__(self, **kw):
            captured["client"] = kw
            create = lambda **k: (captured.update(k) or SimpleNamespace(
                choices=[SimpleNamespace(finish_reason=finish,
                                         message=SimpleNamespace(content=content))]
                if choices is None else choices))
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))

    monkeypatch.setattr("openai.OpenAI", FakeOpenAI)
    return captured


def test_openai_sends_max_completion_tokens_not_temperature(monkeypatch):
    keys(monkeypatch, openai="o")
    got = _fake_openai(monkeypatch)
    out = llm.complete_structured(system="s", messages=[], schema=Out,
                                  max_tokens=500, deepseek_temperature=0.4)
    assert out.x == 3 and llm.last_model() == config.OPENAI_MODEL
    assert got["max_completion_tokens"] == llm.OPENAI_MIN_COMPLETION_TOKENS
    assert "temperature" not in got and "max_tokens" not in got
    assert got["response_format"] == {"type": "json_object"}


def test_openai_floor_applies_to_small_caller_budget(monkeypatch):
    keys(monkeypatch, openai="o")
    got = _fake_openai(monkeypatch)
    llm.complete_structured(system="s", messages=[], schema=Out, max_tokens=400)
    assert got["max_completion_tokens"] >= 16000
    assert "reasoning_effort" not in got


@pytest.mark.parametrize("kw", [
    {"finish": "length"},
    {"choices": []},
    {"content": ""},
    {"content": None},
])
@pytest.mark.parametrize("first", ["openai", "deepseek"])
def test_unusable_openai_style_reply_falls_through(monkeypatch, kw, first):
    keys(monkeypatch, openai="o", deepseek="d", order=[first, "anthropic"],
         anthropic="a")
    _fake_openai(monkeypatch, **kw)
    monkeypatch.setattr(llm, "_anthropic_structured", lambda *a, **k: Out(x=7))
    out = llm.complete_structured(system="s", messages=[], schema=Out)
    assert out.x == 7


def test_deepseek_keeps_max_tokens_and_temperature(monkeypatch):
    keys(monkeypatch, deepseek="d")
    got = _fake_openai(monkeypatch)
    llm.complete_structured(system="s", messages=[], schema=Out,
                            max_tokens=500, deepseek_temperature=0.4)
    assert got["max_tokens"] == 500 and got["temperature"] == 0.4
    assert "max_completion_tokens" not in got


def test_openai_content_filter_is_a_refusal(monkeypatch):
    keys(monkeypatch, openai="o", deepseek="d")
    _fake_openai(monkeypatch, finish="content_filter")
    with pytest.raises(llm.LLMRefusal):
        llm.complete_structured(system="s", messages=[], schema=Out)


def test_openai_malformed_json_falls_through(monkeypatch):
    keys(monkeypatch, openai="o", deepseek="d")
    _fake_openai(monkeypatch, content="not json")
    with pytest.raises(RuntimeError, match="All AI providers failed"):
        llm.complete_structured(system="s", messages=[], schema=Out)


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
