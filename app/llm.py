"""One place that talks to an LLM for drafting/extraction.

Provider chain: Claude (official `anthropic` SDK), OpenAI and DeepSeek (both
via the `openai` SDK), tried in config.LLM_ORDER; a provider without a key is
skipped. When one fails in a way another provider could fix (bad key, no
credit, rate limit, outage, malformed output) the next one is tried; a refusal
or a malformed request (the request's own fault) is raised at once instead.

All providers return a validated Pydantic instance:
  * Claude: `client.messages.parse(..., output_format=Model)` -- the SDK
    constrains and validates the response server-side (structured outputs).
  * OpenAI / DeepSeek: JSON mode + json.loads + Pydantic validation, as before.

Notes on the Claude path (per current API):
  * Model default is claude-opus-5-5. Thinking is adaptive by default -- the
    `thinking` param is omitted on purpose.
  * Sampling params (temperature/top_p) are removed on Opus 5 -- never sent.
  * Thinking tokens count against max_tokens, so the Claude path enforces a
    floor (CLAUDE_MIN_MAX_TOKENS); the callers' small caps are sized for the
    visible JSON only and would otherwise truncate before any output.
  * A `refusal` stop_reason is surfaced as LLMRefusal (a RuntimeError) so the
    pipeline records it against the draft instead of storing garbage.
  * ANTHROPIC_API_KEY may hold several comma-separated keys. When a call
    fails in a way another key could fix (bad key, billing, rate limit,
    overload, network), the next key is tried; see _anthropic_structured.
"""

import functools
import json
import logging
import threading

from pydantic import ValidationError

from app import config, usage

log = logging.getLogger(__name__)

# Headroom for adaptive thinking on top of the visible output.
CLAUDE_MIN_MAX_TOKENS = 16000
# OpenAI reasoning models spend completion tokens on reasoning before any
# visible output, so a small caller cap can come back empty.
OPENAI_MIN_COMPLETION_TOKENS = 16000

# Statuses that say something about the key or its org -- invalid, billing,
# no permission, model not available to that org, rate-limited -- so another
# key may succeed. 5xx/529 and network errors are transient: trying the next
# key doubles as a retry. Any other 4xx is the request's own fault and would
# fail the same way on every key.
_KEY_STATUSES = {401, 402, 403, 404, 429}

# Index of the key that last worked; calls start there, so a key that is out
# of credit costs one failed request, not one per email.
_preferred_key = 0


def _anthropic_keys():
    return [k.strip() for k in config.ANTHROPIC_API_KEY.split(",") if k.strip()]


class LLMRefusal(RuntimeError):
    """The model declined the request. Never retried on another provider."""


class _ProviderFailed(RuntimeError):
    """This provider failed in a way another provider may not."""


_local = threading.local()

_KNOWN = ("anthropic", "openai", "deepseek")


def _has_key(provider):
    if provider == "anthropic":
        return bool(_anthropic_keys())
    return bool(getattr(config, f"{provider.upper()}_API_KEY"))


def _model_of(provider):
    return getattr(config, f"{provider.upper()}_MODEL")


def providers():
    """Providers to try, in LLM_ORDER order: known names that have a key."""
    seen = []
    for p in config.LLM_ORDER:
        if p in _KNOWN and p not in seen and _has_key(p):
            seen.append(p)
    return seen


def active_model():
    """The model the dashboard shows: the first provider that will be tried."""
    chain = providers()
    return _model_of(chain[0]) if chain else "no AI key set"


def last_model():
    """The model that produced this thread's last successful call."""
    return getattr(_local, "model", None) or active_model()


def complete_structured(*, system, messages, schema, max_tokens=1000,
                        deepseek_temperature=0.7):
    """system: str. messages: [{'role': 'user'|'assistant', 'content': str}].
    schema: a Pydantic model class. Returns a validated instance of it.
    Raises RuntimeError on refusal/malformed output (LLMRefusal for a refusal),
    so callers can record the error against the row being processed."""
    chain = providers()
    if not chain:
        raise RuntimeError(
            "No AI key set: add ANTHROPIC_API_KEY, OPENAI_API_KEY or "
            "DEEPSEEK_API_KEY to .env (run ./setup.sh).")
    failures = []
    for provider in chain:
        try:
            if provider == "anthropic":
                result = _anthropic_structured(system, messages, schema, max_tokens)
            else:
                result = _openai_compatible_structured(
                    provider, system, messages, schema, max_tokens,
                    deepseek_temperature)
        except _ProviderFailed as e:
            failures.append(f"{provider}: {e}")
            log.warning("AI provider %s failed (%s); trying the next one", provider, e)
            continue
        _local.model = _model_of(provider)
        return result
    raise RuntimeError("All AI providers failed -- " + "; ".join(failures))


# ── Claude ────────────────────────────────────────────────────────────────

@functools.lru_cache(maxsize=None)
def _client(key, max_retries):
    import anthropic
    return anthropic.Anthropic(api_key=key, max_retries=max_retries)


def _describe(exc):
    import anthropic
    if isinstance(exc, anthropic.APIStatusError):
        return f"error {exc.status_code}: {exc.message}"
    return f"connection error: {exc}"


def _next_key_may_help(exc):
    if not hasattr(exc, "status_code"):  # connection error / timeout
        return True
    if exc.status_code in _KEY_STATUSES or exc.status_code >= 500:
        return True
    # Out of credit used to come back as a plain 400, not a 402.
    return exc.status_code == 400 and "credit balance" in str(exc.message).lower()


def _anthropic_structured(system, messages, schema, max_tokens):
    global _preferred_key
    import anthropic

    keys = _anthropic_keys()
    start = _preferred_key % len(keys)
    order = list(range(start, len(keys))) + list(range(start))
    failures = []
    for n, i in enumerate(order):
        last = n == len(order) - 1
        # Every key but the last fails fast (no SDK retry/backoff), so a
        # rate-limited or dead key hands over at once instead of waiting out
        # retry-after; the last key keeps the SDK's default retries.
        client = _client(keys[i], 2 if last else 0)
        try:
            usage.record("ai_calls")
            response = client.messages.parse(
                model=config.ANTHROPIC_MODEL,
                max_tokens=max(max_tokens, CLAUDE_MIN_MAX_TOKENS),
                system=system,
                messages=messages,
                output_format=schema,
            )
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as e:
            failures.append(f"key {i + 1}: {_describe(e)}")
            if not last and _next_key_may_help(e):
                log.warning("Anthropic key %d of %d failed (%s); trying the next one",
                            i + 1, len(keys), _describe(e))
                continue
            if len(failures) == 1:
                msg = f"Claude API {_describe(e)}"
            else:
                msg = (f"All {len(failures)} Anthropic keys tried failed -- "
                       + "; ".join(failures))
            # A key/billing/outage problem may not affect the next provider;
            # anything else is the request's own fault and would fail anywhere.
            raise (_ProviderFailed if _next_key_may_help(e) else RuntimeError)(msg) from e
        _preferred_key = i
        break

    if response.stop_reason == "refusal":
        detail = ""
        if getattr(response, "stop_details", None):
            detail = f" ({response.stop_details.explanation or response.stop_details.category})"
        raise LLMRefusal(f"Claude declined this request{detail}.")

    if response.stop_reason == "max_tokens":
        raise _ProviderFailed("Claude hit max_tokens before finishing the output.")

    parsed = response.parsed_output
    if parsed is None:
        raise _ProviderFailed("Claude returned no parseable structured output.")
    return parsed


# ── OpenAI / DeepSeek (OpenAI-compatible SDK) ─────────────────────────────

def _openai_compatible_structured(provider, system, messages, schema, max_tokens,
                                  temperature):
    import openai

    label = "OpenAI" if provider == "openai" else "DeepSeek"
    kwargs = {"api_key": getattr(config, f"{provider.upper()}_API_KEY")}
    if provider == "deepseek":
        kwargs["base_url"] = config.DEEPSEEK_BASE_URL
    # OpenAI's newer models take max_completion_tokens and reject a custom
    # temperature; DeepSeek keeps the classic parameters.
    if provider == "openai":
        limits = {"max_completion_tokens": max(max_tokens, OPENAI_MIN_COMPLETION_TOKENS)}
    else:
        limits = {"max_tokens": max_tokens, "temperature": temperature}
    try:
        client = openai.OpenAI(**kwargs)
        usage.record("ai_calls")
        response = client.chat.completions.create(
            model=_model_of(provider),
            messages=[{"role": "system", "content": system}] + messages,
            response_format={"type": "json_object"},
            **limits,
        )
    except openai.APIStatusError as e:
        desc = f"error {e.status_code}: {e.message}"
        if e.status_code in _KEY_STATUSES or e.status_code >= 500:
            raise _ProviderFailed(desc) from e
        raise RuntimeError(f"{label} API {desc}") from e
    except openai.APIConnectionError as e:  # includes timeouts
        raise _ProviderFailed(f"connection error: {e}") from e
    if not response.choices:
        raise _ProviderFailed(f"{label} returned no choices.")
    choice = response.choices[0]
    if choice.finish_reason == "content_filter":
        raise LLMRefusal(f"{label} declined this request (content filter).")
    if choice.finish_reason == "length":
        raise _ProviderFailed(f"{label} ran out of tokens before finishing the output.")
    raw = (choice.message.content or "").strip()
    if not raw:
        raise _ProviderFailed(f"{label} returned empty output.")
    try:
        return schema(**json.loads(raw))
    except (json.JSONDecodeError, ValidationError, TypeError) as e:
        raise _ProviderFailed(
            f"{label} returned malformed output: {e}. Raw: {raw[:300]}") from e
