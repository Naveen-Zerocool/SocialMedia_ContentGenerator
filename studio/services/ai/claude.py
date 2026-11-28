"""Thin wrapper around the Anthropic SDK used by metadata and caption generation.

- Model and effort come from settings (CLAUDE_MODEL, CLAUDE_EFFORT).
- Structured output: responses are parsed straight into pydantic models.
- Server-side refusal fallback is enabled ("default" fallback configuration).
- The (large, static) system prompt is marked for prompt caching, so the many
  calls of a 30-day campaign reuse it cheaply.
- Errors are mapped to two exception types: ``ClaudeRetryable`` (rate limits,
  overload, network) and ``ClaudeError`` (everything else).
"""

from __future__ import annotations

import functools
import logging
from typing import TypeVar

import anthropic
from django.conf import settings
from pydantic import BaseModel

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
WEB_SEARCH_TOOL = {"type": "web_search_20260209", "name": "web_search", "max_uses": 3}
MAX_CONTINUATIONS = 4  # for server-tool "pause_turn" responses


class ClaudeError(RuntimeError):
    """A request failed and retrying the same request will not help."""


class ClaudeRetryable(ClaudeError):
    """A temporary failure (rate limit, overload, network); try again later."""


class ClaudeNotConfigured(ClaudeError):
    """No API key is set."""


def is_configured() -> bool:
    return bool(getattr(settings, "ANTHROPIC_API_KEY", ""))


@functools.lru_cache(maxsize=1)
def get_client() -> anthropic.Anthropic:
    if not is_configured():
        raise ClaudeNotConfigured("ANTHROPIC_API_KEY is not set")
    return anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY, max_retries=3, timeout=300)


def parse(
    system: str,
    content: str | list,
    output_model: type[T],
    *,
    use_web_search: bool = False,
    max_tokens: int = 8000,
) -> T:
    """Send one request and return the response parsed into ``output_model``."""
    client = get_client()
    messages: list[dict] = [{"role": "user", "content": content}]
    kwargs = dict(
        model=settings.CLAUDE_MODEL,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        output_config={"effort": settings.CLAUDE_EFFORT},
        output_format=output_model,
        betas=[FALLBACK_BETA],
        fallbacks="default",
    )
    if use_web_search:
        kwargs["tools"] = [WEB_SEARCH_TOOL]

    try:
        for _ in range(MAX_CONTINUATIONS + 1):
            response = client.beta.messages.parse(messages=messages, **kwargs)
            if response.stop_reason != "pause_turn":
                break
            # A server tool (web search) paused a long turn: send it back to continue.
            messages = [*messages, {"role": "assistant", "content": response.content}]
    except anthropic.AuthenticationError as exc:
        raise ClaudeError("The Anthropic API key was rejected. Check ANTHROPIC_API_KEY.") from exc
    except anthropic.PermissionDeniedError as exc:
        raise ClaudeError(f"Permission denied by the Anthropic API: {exc.message}") from exc
    except anthropic.NotFoundError as exc:
        raise ClaudeError(f"Model not found: {settings.CLAUDE_MODEL}. Check CLAUDE_MODEL.") from exc
    except anthropic.BadRequestError as exc:
        raise ClaudeError(f"The request was rejected: {exc.message}") from exc
    except anthropic.RateLimitError as exc:
        raise ClaudeRetryable("Rate limited by the Anthropic API") from exc
    except anthropic.APIStatusError as exc:
        if exc.status_code >= 500:
            raise ClaudeRetryable(f"Anthropic API error {exc.status_code}") from exc
        raise ClaudeError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise ClaudeRetryable("Could not reach the Anthropic API") from exc

    if response.stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        reason = getattr(details, "explanation", None) or "no reason given"
        raise ClaudeError(f"Claude declined this request ({reason}).")
    if response.stop_reason == "max_tokens":
        raise ClaudeError("The response was cut off (max_tokens reached).")
    if response.parsed_output is None:
        raise ClaudeError("Claude's response could not be parsed.")

    usage = response.usage
    log.info(
        "Claude %s: in=%s out=%s cache_read=%s",
        response.model,
        usage.input_tokens,
        usage.output_tokens,
        getattr(usage, "cache_read_input_tokens", None),
    )
    return response.parsed_output
