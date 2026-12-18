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
        tokens=200_000,
        amount_gel=15.0,
        billing_cycle="one_time",
        tagline="One-time pay-as-you-go refill — tokens never expire",
        tagline_ka="ერთჯერადი შევსება — ტოკენებს ვადა არ გასდის",
        highlights=(
            "+200,000 gpt-6-luna tokens added instantly",
            "Diet, Gym, Quick Notes & live web research",
            "Pay via Bank of Georgia (Card / Apple Pay)",
        ),
        highlights_ka=(
            "+200,000 gpt-6-luna ტოკენი მომენტალურად",
            "დიეტა, დარბაზი, ჩანაწერები და ცოცხალი ძიება",
            "გადახდა საქართველოს ბანკით (ბარათი / Apple Pay)",
        ),
        recommended=False,
    ),
    "pro_monthly": TokenPack(
        id="pro_monthly",
        name="do. Pro Monthly",
        name_ka="do. პრო თვიური",
        plan_tier="pro_monthly",
        tokens=700_000,
        amount_gel=29.0,
        billing_cycle="monthly",
        tagline="Best value — monthly agent membership for daily life",
        tagline_ka="საუკეთესო არჩევანი — ყოველთვიური აგენტის წევრობა",
        highlights=(
            "+700,000 gpt-6-luna tokens / month",
            "Morning Audio Briefings, Diet ↔ Gym Sync & Watchers",
            "Voice Coach, Vision Snap & Calendar Push Alerts",
        ),
        highlights_ka=(
            "+700,000 gpt-6-luna ტოკენი / თვეში",
            "დილის აუდიო ბრიფინგი, დიეტა ↔ დარბაზი და რადარი",
            "ხმოვანი მწვრთნელი, Vision ფოტო და კალენდრის push-ები",
        ),
        recommended=True,
    ),
    "studio_monthly": TokenPack(
        id="studio_monthly",
        name="do. Studio Monthly",
        name_ka="do. სტუდიო თვიური",
        plan_tier="studio_monthly",
        tokens=2_200_000,
        amount_gel=69.0,
        billing_cycle="monthly",
        tagline="Heavyweight monthly reserve for nonstop power operators",
        tagline_ka="დიდი ყოველთვიური მარაგი ინტენსიური მუშაობისთვის",
        highlights=(
            "+2,200,000 gpt-6-luna tokens / month (lowest rate)",
            "Unlimited Living Missions, Vision Snaps & Voice",
            "Priority proactive Watchers & full BOG billing",
        ),
        highlights_ka=(
            "+2,200,000 gpt-6-luna ტოკენი / თვეში (საუკეთესო ფასი)",
            "ულიმიტო მისიები, Vision ანალიზი და ხმოვანი რეჟიმი",
            "პრიორიტეტული ფონური რადარი და BOG გადახდა",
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
        "tokens": pack.tokens,
        "amount_gel": pack.amount_gel,
        "currency": "GEL",
        "billing_cycle": pack.billing_cycle,
        "tagline": pack.tagline_ka if is_ka else pack.tagline,
        "highlights": list(pack.highlights_ka if is_ka else pack.highlights),
        "recommended": pack.recommended,
    }
