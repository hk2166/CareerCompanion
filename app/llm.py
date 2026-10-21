"""One place that talks to an LLM for drafting/extraction.

Provider routing: if ANTHROPIC_API_KEY is set, Claude (via the official
`anthropic` SDK) drafts everything; otherwise the existing DeepSeek path
(OpenAI-compatible SDK) is the fallback, so the app keeps working before the
Anthropic key is added.

Both providers return a validated Pydantic instance:
  * Claude: `client.messages.parse(..., output_format=Model)` -- the SDK
    constrains and validates the response server-side (structured outputs).
  * DeepSeek: JSON mode + json.loads + Pydantic validation, as before.

Notes on the Claude path (per current API):
  * Model default is claude-opus-5. Thinking is adaptive by default -- the
    `thinking` param is omitted on purpose.
  * Sampling params (temperature/top_p) are removed on Opus 5 -- never sent.
  * Thinking tokens count against max_tokens, so the Claude path enforces a
    floor (CLAUDE_MIN_MAX_TOKENS); the callers' small caps are sized for the
    visible JSON only and would otherwise truncate before any output.
  * A `refusal` stop_reason is surfaced as a RuntimeError so the pipeline
    records it against the draft instead of storing garbage.
  * ANTHROPIC_API_KEY may hold several comma-separated keys. When a call
    fails in a way another key could fix (bad key, billing, rate limit,
    overload, network), the next key is tried; see _anthropic_structured.
"""

import functools
import json
import logging

from pydantic import ValidationError

from app import config

log = logging.getLogger(__name__)

# Headroom for adaptive thinking on top of the visible output.
CLAUDE_MIN_MAX_TOKENS = 16000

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


def anthropic_active():
    return bool(_anthropic_keys())


def active_model():
    """The model name shown on the dashboard and stored on drafts."""
    return config.ANTHROPIC_MODEL if anthropic_active() else config.DEEPSEEK_MODEL


def complete_structured(*, system, messages, schema, max_tokens=1000,
                        deepseek_temperature=0.7):
    """system: str. messages: [{'role': 'user'|'assistant', 'content': str}].
    schema: a Pydantic model class. Returns a validated instance of it.
    Raises RuntimeError on refusal/malformed output, so callers can record
    the error against the row being processed."""
    if anthropic_active():
        return _anthropic_structured(system, messages, schema, max_tokens)
    return _deepseek_structured(system, messages, schema, max_tokens,
                                deepseek_temperature)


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
    import anthropic
    if isinstance(exc, anthropic.APIConnectionError):  # includes timeouts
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
                raise RuntimeError(f"Claude API {_describe(e)}") from e
            raise RuntimeError(f"All {len(failures)} Anthropic keys tried failed -- "
                               + "; ".join(failures)) from e
        _preferred_key = i
        break

    if response.stop_reason == "refusal":
        detail = ""
        if getattr(response, "stop_details", None):
            detail = f" ({response.stop_details.explanation or response.stop_details.category})"
        raise RuntimeError(f"Claude declined this request{detail}.")

    if response.stop_reason == "max_tokens":
        raise RuntimeError("Claude hit max_tokens before finishing the output.")

    parsed = response.parsed_output
    if parsed is None:
        raise RuntimeError("Claude returned no parseable structured output.")
    return parsed


# ── DeepSeek (fallback) ───────────────────────────────────────────────────

def _deepseek_structured(system, messages, schema, max_tokens, temperature):
    from openai import OpenAI

    if not config.DEEPSEEK_API_KEY:
        raise RuntimeError(
            "No LLM configured: set ANTHROPIC_API_KEY (preferred) or "
            "DEEPSEEK_API_KEY. See SETUP.md step 4.")

    client = OpenAI(api_key=config.DEEPSEEK_API_KEY,
                    base_url=config.DEEPSEEK_BASE_URL)
    response = client.chat.completions.create(
        model=config.DEEPSEEK_MODEL,
        messages=[{"role": "system", "content": system}] + messages,
        response_format={"type": "json_object"},
        temperature=temperature,
        max_tokens=max_tokens,
    )
    choice = response.choices[0]
    if choice.finish_reason == "content_filter":
        raise RuntimeError("DeepSeek declined this request (content filter).")
    raw = (choice.message.content or "").strip()
    try:
        return schema(**json.loads(raw))
    except (json.JSONDecodeError, ValidationError, TypeError) as e:
        raise RuntimeError(
            f"DeepSeek returned malformed output: {e}. Raw: {raw[:300]}") from e
