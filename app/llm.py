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
"""

import json

from pydantic import ValidationError

from app import config

# Headroom for adaptive thinking on top of the visible output.
CLAUDE_MIN_MAX_TOKENS = 16000


def anthropic_active():
    return bool(config.ANTHROPIC_API_KEY)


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

def _anthropic_structured(system, messages, schema, max_tokens):
    import anthropic

    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    try:
        response = client.messages.parse(
            model=config.ANTHROPIC_MODEL,
            max_tokens=max(max_tokens, CLAUDE_MIN_MAX_TOKENS),
            system=system,
            messages=messages,
            output_format=schema,
        )
    except anthropic.APIStatusError as e:
        raise RuntimeError(f"Claude API error {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise RuntimeError(f"Claude API connection error: {e}") from e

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
