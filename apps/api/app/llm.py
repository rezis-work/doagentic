from __future__ import annotations

from typing import Any

from langchain_openai import ChatOpenAI

from app.config import get_settings


def is_reasoning_model(model: str | None) -> bool:
    """
    OpenAI GPT-5/GPT-6 (including `gpt-6-luna`, `gpt-5.6-luna`, `astra`, `sol`, `terra`)
    and o-series reasoning models require:
    - default temperature only (omit custom `temperature`)
    - `max_completion_tokens` instead of `max_tokens`
    - optional `reasoning_effort` (`low` | `medium` | `high`)
    """
    m = (model or "").strip().lower()
    return (
        m.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))
        or any(tag in m for tag in ("luna", "astra", "sol", "terra"))
    )


def make_chat_llm(
    *,
    model: str | None = None,
    temperature: float | None = None,
    reasoning_effort: str = "low",
    max_tokens: int | None = None,
) -> ChatOpenAI:
    settings = get_settings()
    target_model = (model or settings.openai_model or "gpt-6-luna").strip()
    kwargs: dict[str, Any] = {
        "api_key": settings.openai_api_key,
        "model": target_model,
    }
    if is_reasoning_model(target_model):
        kwargs["reasoning_effort"] = reasoning_effort
        if max_tokens is not None:
            kwargs["max_completion_tokens"] = max(max_tokens, 1500)
    else:
        if temperature is not None:
            kwargs["temperature"] = temperature
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
    return ChatOpenAI(**kwargs)


def openai_parse_kwargs(
    *,
    model: str | None = None,
    max_tokens: int = 1200,
    temperature: float | None = None,
    reasoning_effort: str = "low",
) -> dict[str, Any]:
    """Build model-safe kwargs for `AsyncOpenAI.beta.chat.completions.parse(...)`."""
    settings = get_settings()
    target_model = (model or settings.openai_model or "gpt-6-luna").strip()
    if is_reasoning_model(target_model):
        return {
            "model": target_model,
            "reasoning_effort": reasoning_effort,
            "max_completion_tokens": max(max_tokens, 2000),
        }
    kw: dict[str, Any] = {
        "model": target_model,
        "max_tokens": max_tokens,
    }
    if temperature is not None:
        kw["temperature"] = temperature
    return kw
