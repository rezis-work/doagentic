from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from langchain_openai import ChatOpenAI

from app.config import get_settings

ModelTask = Literal["primary", "bulk", "fast"]


@dataclass(frozen=True)
class TierModelSpec:
    tier: str
    primary_model: str
    bulk_model: str
    fast_model: str
    label: str
    badge_emoji: str


# Smart Hybrid Per-Tier Model Routing (maximizes quality AND keeps 75-91% gross profit margins):
# - Free (50k):          gpt-6-luna everywhere (~0.03 GEL cost per user)
# - Spark (15 GEL/200k): gpt-6.1-terra primary & bulk + gpt-6-luna fast ops (~91% margin)
# - Pro (29 GEL/500k):   gpt-6.2-sol flagship primary + gpt-6.1-terra bulk Diet/Gym + gpt-6-luna fast (~81% margin)
# - Studio (69 GEL/800k):gpt-6.3-astra #1 flagship primary + gpt-6.1-terra bulk Diet/Gym + gpt-6-luna fast (~75-80% margin)
TIER_MODEL_SPECS: dict[str, TierModelSpec] = {
    "free": TierModelSpec(
        tier="free",
        primary_model="gpt-6-luna",
        bulk_model="gpt-6-luna",
        fast_model="gpt-6-luna",
        label="GPT-6 Luna",
        badge_emoji="⚡",
    ),
    "spark": TierModelSpec(
        tier="spark",
        primary_model="gpt-6.1-terra",
        bulk_model="gpt-6.1-terra",
        fast_model="gpt-6-luna",
        label="GPT-6.1 Terra",
        badge_emoji="🌍",
    ),
    "pro_monthly": TierModelSpec(
        tier="pro_monthly",
        primary_model="gpt-6.2-sol",
        bulk_model="gpt-6.1-terra",
        fast_model="gpt-6-luna",
        label="GPT-6.2 Sol",
        badge_emoji="☀️",
    ),
    "studio_monthly": TierModelSpec(
        tier="studio_monthly",
        primary_model="gpt-6.3-astra",
        bulk_model="gpt-6.1-terra",
        fast_model="gpt-6-luna",
        label="GPT-6.3 Astra",
        badge_emoji="✨",
    ),
}

_LEGACY_TIER_ALIASES: dict[str, str] = {
    "pro": "pro_monthly",
    "studio": "studio_monthly",
}


def resolve_tier_spec(plan_tier: str | None, subscription_status: str = "none") -> TierModelSpec:
    canonical = _LEGACY_TIER_ALIASES.get((plan_tier or "free").strip().lower(), (plan_tier or "free").strip().lower())
    # If a monthly subscription expired, gracefully fall back to Luna until renewed
    if canonical in ("pro_monthly", "studio_monthly") and subscription_status == "expired":
        return TIER_MODEL_SPECS["free"]
    return TIER_MODEL_SPECS.get(canonical, TIER_MODEL_SPECS["free"])


def resolve_model_for_tier(
    plan_tier: str | None,
    subscription_status: str = "none",
    *,
    task: ModelTask = "primary",
) -> str:
    spec = resolve_tier_spec(plan_tier, subscription_status)
    if task == "bulk":
        return spec.bulk_model
    if task == "fast":
        return spec.fast_model
    return spec.primary_model


def is_reasoning_model(model: str | None) -> bool:
    """
    OpenAI GPT-5/GPT-6 (including `gpt-6-luna`, `gpt-6.1-terra`, `gpt-6.2-sol`, `gpt-6.3-astra`)
    and o-series reasoning models require:
    - default temperature only (omit custom `temperature`)
    - `max_completion_tokens` instead of `max_tokens`
    - optional `reasoning_effort`
    """
    m = (model or "").strip().lower()
    return (
        m.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))
        or any(tag in m for tag in ("luna", "astra", "sol", "terra"))
    )


def supports_reasoning_none(model: str | None) -> bool:
    """Only Luna & Terra support `reasoning_effort='none'`; Sol, Astra, and o-series require `'low'`+."""
    m = (model or "").strip().lower()
    return ("luna" in m) or ("terra" in m)


def _safe_reasoning_effort(model: str, requested: str) -> str:
    if requested == "none" and not supports_reasoning_none(model):
        return "low"
    return requested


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
        kwargs["reasoning_effort"] = _safe_reasoning_effort(target_model, reasoning_effort)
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
            "reasoning_effort": _safe_reasoning_effort(target_model, reasoning_effort),
            "max_completion_tokens": max(max_tokens, 2000),
        }
    kw: dict[str, Any] = {
        "model": target_model,
        "max_tokens": max_tokens,
    }
    if temperature is not None:
        kw["temperature"] = temperature
    return kw
