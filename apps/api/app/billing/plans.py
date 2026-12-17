import re
from dataclasses import dataclass

FREE_TOKENS_ALLOWANCE = 50_000


@dataclass(frozen=True)
class TokenPack:
    id: str
    name: str
    plan_tier: str
    tokens: int
    amount_gel: float
    tagline: str
    highlights: tuple[str, ...]
    recommended: bool = False


TOKEN_PACKS: dict[str, TokenPack] = {
    "spark": TokenPack(
        id="spark",
        name="Spark Refill",
        plan_tier="spark",
        tokens=250_000,
        amount_gel=15.0,
        tagline="Quick top-up for ~80 researched goals & drafts",
        highlights=(
            "+250,000 agent tokens added instantly",
            "Live web search & multi-step Living Missions",
            "Pay via Bank of Georgia (Card / Apple Pay)",
        ),
        recommended=False,
    ),
    "pro": TokenPack(
        id="pro",
        name="Pro Operator",
        plan_tier="pro",
        tokens=1_000_000,
        amount_gel=45.0,
        tagline="Best value — ~350 deep missions & daily delegation",
        highlights=(
            "+1,000,000 agent tokens (25% better rate)",
            "Unlocks Pro Operator badge & full dossier chaining",
            "Pay via Bank of Georgia (Card / Apple Pay)",
        ),
        recommended=True,
    ),
    "studio": TokenPack(
        id="studio",
        name="Studio Reserve",
        plan_tier="studio",
        tokens=3_000_000,
        amount_gel=110.0,
        tagline="Heavyweight reserve for nonstop autonomous work",
        highlights=(
            "+3,000,000 agent tokens (lowest cost per 1k)",
            "Built for power operators & heavy mission chains",
            "Pay via Bank of Georgia (Card / Apple Pay)",
        ),
        recommended=False,
    ),
}

BILLING_INTENT_PATTERNS = (
    re.compile(r"\b(buy|purchase|add|get|top\s*up|refill|need|want)\b.*\b(tokens?|credits?|fuel|quota|plan)\b", re.I),
    re.compile(r"\b(upgrade|billing|subscription|pay\s+with\s+bog|bog\s+pay)\b", re.I),
    re.compile(r"\b(out\s+of\s+tokens?|more\s+tokens?)\b", re.I),
)


def is_billing_intent(raw_intent: str) -> bool:
    text = raw_intent.strip()
    return any(p.search(text) for p in BILLING_INTENT_PATTERNS)


def pack_to_dict(pack: TokenPack) -> dict:
    return {
        "id": pack.id,
        "name": pack.name,
        "plan_tier": pack.plan_tier,
        "tokens": pack.tokens,
        "amount_gel": pack.amount_gel,
        "currency": "GEL",
        "tagline": pack.tagline,
        "highlights": list(pack.highlights),
        "recommended": pack.recommended,
    }
