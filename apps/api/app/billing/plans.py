import re
from dataclasses import dataclass
from typing import Literal

FREE_TOKENS_ALLOWANCE = 50_000


@dataclass(frozen=True)
class TokenPack:
    id: str
    name: str
    name_ka: str
    plan_tier: str
    model_id: str
    model_label: str
    tokens: int
    amount_gel: float
    billing_cycle: Literal["monthly", "one_time"]
    tagline: str
    tagline_ka: str
    highlights: tuple[str, ...]
    highlights_ka: tuple[str, ...]
    recommended: bool = False


TOKEN_PACKS: dict[str, TokenPack] = {
    "spark": TokenPack(
        id="spark",
        name="Spark Top-Up",
        name_ka="სპარკ შევსება",
        plan_tier="spark",
        model_id="gpt-6.1-terra",
        model_label="🌍 GPT-6.1 Terra",
        tokens=200_000,
        amount_gel=15.0,
        billing_cycle="one_time",
        tagline="Unlocks GPT-6.1 Terra — one-time refill, tokens never expire",
        tagline_ka="ხსნის GPT-6.1 Terra-ს — ერთჯერადი შევსება, ტოკენებს ვადა არ გასდის",
        highlights=(
            "Upgrades AI brain from Luna → GPT-6.1 Terra",
            "+200,000 tokens added instantly (never expire)",
            "Smarter Diet, Gym, Missions & live web research",
        ),
        highlights_ka=(
            "AI ტვინის განახლება: Luna → GPT-6.1 Terra",
            "+200,000 ტოკენი მომენტალურად (უვადო)",
            "უფრო ჭკვიანი დიეტა, დარბაზი, მისიები და ძიება",
        ),
        recommended=False,
    ),
    "pro_monthly": TokenPack(
        id="pro_monthly",
        name="do. Pro Monthly",
        name_ka="do. პრო თვიური",
        plan_tier="pro_monthly",
        model_id="gpt-6.2-sol",
        model_label="☀️ GPT-6.2 Sol",
        tokens=500_000,
        amount_gel=29.0,
        billing_cycle="monthly",
        tagline="Flagship GPT-6.2 Sol membership with BOG auto-renewal",
        tagline_ka="ფლაგმანი GPT-6.2 Sol წევრობა BOG ავტო-განახლებით",
        highlights=(
            "Powered by GPT-6.2 Sol (+ GPT-6.1 Terra turbo Diet/Gym)",
            "+500,000 tokens / month + 1-click BOG renewal",
            "Morning Audio Briefings, Voice Coach, Vision & Watchers",
        ),
        highlights_ka=(
            "მუშაობს GPT-6.2 Sol-ზე (+ GPT-6.1 Terra დიეტა/დარბაზი)",
            "+500,000 ტოკენი / თვეში + BOG ავტო-განახლება",
            "დილის აუდიო ბრიფინგი, ხმოვანი მწვრთნელი, Vision და რადარი",
        ),
        recommended=True,
    ),
    "studio_monthly": TokenPack(
        id="studio_monthly",
        name="do. Studio Monthly",
        name_ka="do. სტუდიო თვიური",
        plan_tier="studio_monthly",
        model_id="gpt-6.3-astra",
        model_label="✨ GPT-6.3 Astra",
        tokens=800_000,
        amount_gel=69.0,
        billing_cycle="monthly",
        tagline="OpenAI's #1 flagship GPT-6.3 Astra for maximum intelligence",
        tagline_ka="OpenAI-ის #1 ფლაგმანი GPT-6.3 Astra მაქსიმალური ინტელექტისთვის",
        highlights=(
            "Powered by GPT-6.3 Astra — OpenAI's strongest flagship model",
            "+800,000 tokens / month (+ Terra turbo Diet/Gym)",
            "Deepest Missions, Vision Snap, Voice Coach & priority Watchers",
        ),
        highlights_ka=(
            "მუშაობს GPT-6.3 Astra-ზე — OpenAI-ის უძლიერესი მოდელი",
            "+800,000 ტოკენი / თვეში (+ Terra ტურბო დიეტა/დარბაზი)",
            "უღრმესი მისიები, Vision ანალიზი, ხმოვანი მწვრთნელი და რადარი",
        ),
        recommended=False,
    ),
}

# Backward-compatible aliases if any legacy client/order references 'pro' or 'studio'
LEGACY_PACK_ALIASES: dict[str, str] = {
    "pro": "pro_monthly",
    "studio": "studio_monthly",
}


def resolve_pack(plan_id: str) -> TokenPack | None:
    canonical = LEGACY_PACK_ALIASES.get(plan_id, plan_id)
    return TOKEN_PACKS.get(canonical)


BILLING_INTENT_PATTERNS = (
    re.compile(r"\b(buy|purchase|add|get|top\s*up|refill|need|want|subscribe|membership)\b.*\b(tokens?|credits?|fuel|quota|plan|pro|monthly|subscription)\b", re.I),
    re.compile(r"\b(upgrade|billing|subscription|monthly\s+plan|pay\s+with\s+bog|bog\s+pay)\b", re.I),
    re.compile(r"\b(out\s+of\s+tokens?|more\s+tokens?)\b", re.I),
    re.compile(r"(ტოკენ|ბალანს|შევსებ|შეიძინ|ყიდვ|გადახდ|პაკეტ|ტარიფ|საწვავ|გამოწერ|თვიურ|საქართველოს\s*ბანკ|ბოგ)", re.I),
)


def is_billing_intent(raw_intent: str) -> bool:
    text = raw_intent.strip()
    return any(p.search(text) for p in BILLING_INTENT_PATTERNS)


def pack_to_dict(pack: TokenPack, lang: str = "en") -> dict:
    is_ka = lang == "ka"
    return {
        "id": pack.id,
        "name": pack.name_ka if is_ka else pack.name,
        "plan_tier": pack.plan_tier,
        "model_id": pack.model_id,
        "model_label": pack.model_label,
        "tokens": pack.tokens,
        "amount_gel": pack.amount_gel,
        "currency": "GEL",
        "billing_cycle": pack.billing_cycle,
        "tagline": pack.tagline_ka if is_ka else pack.tagline,
        "highlights": list(pack.highlights_ka if is_ka else pack.highlights),
        "recommended": pack.recommended,
    }
