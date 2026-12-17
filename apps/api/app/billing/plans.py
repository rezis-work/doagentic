import re
from dataclasses import dataclass

FREE_TOKENS_ALLOWANCE = 50_000


@dataclass(frozen=True)
class TokenPack:
    id: str
    name: str
    name_ka: str
    plan_tier: str
    tokens: int
    amount_gel: float
    tagline: str
    tagline_ka: str
    highlights: tuple[str, ...]
    highlights_ka: tuple[str, ...]
    recommended: bool = False


TOKEN_PACKS: dict[str, TokenPack] = {
    "spark": TokenPack(
        id="spark",
        name="Spark Refill",
        name_ka="სპარკ შევსება",
        plan_tier="spark",
        tokens=250_000,
        amount_gel=15.0,
        tagline="Quick top-up for ~80 researched goals & drafts",
        tagline_ka="სწრაფი შევსება ~80 მიზნისა და მონახაზისთვის",
        highlights=(
            "+250,000 agent tokens added instantly",
            "Live web search & multi-step Living Missions",
            "Pay via Bank of Georgia (Card / Apple Pay)",
        ),
        highlights_ka=(
            "+250,000 აგენტის ტოკენი მომენტალურად",
            "ცოცხალი ძიება და მრავალეტაპიანი მისიები",
            "გადახდა საქართველოს ბანკით (ბარათი / Apple Pay)",
        ),
        recommended=False,
    ),
    "pro": TokenPack(
        id="pro",
        name="Pro Operator",
        name_ka="პრო ოპერატორი",
        plan_tier="pro",
        tokens=1_000_000,
        amount_gel=45.0,
        tagline="Best value — ~350 deep missions & daily delegation",
        tagline_ka="საუკეთესო არჩევანი — ~350 ღრმა მისია და ყოველდღიური დელეგირება",
        highlights=(
            "+1,000,000 agent tokens (25% better rate)",
            "Unlocks Pro Operator badge & full dossier chaining",
            "Pay via Bank of Georgia (Card / Apple Pay)",
        ),
        highlights_ka=(
            "+1,000,000 აგენტის ტოკენი (25%-ით უკეთესი ფასი)",
            "პრო ოპერატორის სტატუსი და სრული დოსიეები",
            "გადახდა საქართველოს ბანკით (ბარათი / Apple Pay)",
        ),
        recommended=True,
    ),
    "studio": TokenPack(
        id="studio",
        name="Studio Reserve",
        name_ka="სტუდიო რეზერვი",
        plan_tier="studio",
        tokens=3_000_000,
        amount_gel=110.0,
        tagline="Heavyweight reserve for nonstop autonomous work",
        tagline_ka="დიდი მარაგი უწყვეტი ავტონომიური მუშაობისთვის",
        highlights=(
            "+3,000,000 agent tokens (lowest cost per 1k)",
            "Built for power operators & heavy mission chains",
            "Pay via Bank of Georgia (Card / Apple Pay)",
        ),
        highlights_ka=(
            "+3,000,000 აგენტის ტოკენი (ყველაზე დაბალი ფასი)",
            "ინტენსიური მისიებისა და ყოველდღიური საქმისთვის",
            "გადახდა საქართველოს ბანკით (ბარათი / Apple Pay)",
        ),
        recommended=False,
    ),
}

BILLING_INTENT_PATTERNS = (
    re.compile(r"\b(buy|purchase|add|get|top\s*up|refill|need|want)\b.*\b(tokens?|credits?|fuel|quota|plan)\b", re.I),
    re.compile(r"\b(upgrade|billing|subscription|pay\s+with\s+bog|bog\s+pay)\b", re.I),
    re.compile(r"\b(out\s+of\s+tokens?|more\s+tokens?)\b", re.I),
    re.compile(r"(ტოკენ|ბალანს|შევსებ|შეიძინ|ყიდვ|გადახდ|პაკეტ|ტარიფ|საწვავ|საქართველოს\s*ბანკ|ბოგ)", re.I),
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
        "tagline": pack.tagline_ka if is_ka else pack.tagline,
        "highlights": list(pack.highlights_ka if is_ka else pack.highlights),
        "recommended": pack.recommended,
    }
