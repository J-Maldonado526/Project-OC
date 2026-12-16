"""Thin wrapper around the Claude API for structured (Pydantic) outputs."""
from __future__ import annotations

import logging
from typing import Optional, Type, TypeVar

from pydantic import BaseModel

from .config import settings

log = logging.getLogger("jobbot")
T = TypeVar("T", bound=BaseModel)

_client = None


class LLMError(Exception):
    pass


def client():
    global _client
    if _client is None:
        import anthropic
        # Credentials: ANTHROPIC_API_KEY, or a profile from `ant auth login`.
        _client = anthropic.Anthropic(max_retries=3)
    return _client


def structured(system: str, user: str, schema: Type[T], effort: str = "medium",
               max_tokens: int = 16000, model: Optional[str] = None) -> T:
    """One Claude call that returns a validated `schema` instance.

    The system prompt is marked cacheable: it holds the instructions plus your
    master resume, which are the same on every call, so repeat calls are
    cheaper and faster."""
    import anthropic

    model = model or settings()["model"]
    try:
        resp = client().beta.messages.parse(
            model=model,
            max_tokens=max_tokens,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            thinking={"type": "adaptive"},
            output_config={"effort": effort},
            output_format=schema,
            # If a safety classifier declines (rare for resumes), retry on a
            # fallback model inside the same call instead of failing.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError as e:
        raise LLMError("Claude API authentication failed. Run `ant auth login` or set ANTHROPIC_API_KEY.") from e
    except anthropic.RateLimitError as e:
        raise LLMError(f"Rate limited by the Claude API: {e}") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"Claude API error {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise LLMError(f"Could not reach the Claude API: {e}") from e

    if resp.stop_reason == "refusal":
        raise LLMError("The model declined this request.")
    if resp.stop_reason == "max_tokens":
        raise LLMError("Output was cut off (max_tokens). Try again or raise max_tokens.")
    parsed = resp.parsed_output
    if parsed is None:
        raise LLMError("Model returned no structured output.")
    u = resp.usage
    log.debug("claude usage: in=%s out=%s cache_read=%s", u.input_tokens, u.output_tokens,
              getattr(u, "cache_read_input_tokens", 0))
    return parsed
