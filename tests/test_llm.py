"""Provider routing: Claude when ANTHROPIC_API_KEY is set, DeepSeek fallback
otherwise, clear error when neither is configured."""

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
