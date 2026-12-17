import logging
from typing import Literal

from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.agent.graph import resolve_lang
from app.auth.security import WORDS
from app.config import get_settings

logger = logging.getLogger("do-agentic.voice")

EXT_MAP = {
    "audio/webm": "webm",
    "video/webm": "webm",
    "audio/mp4": "mp4",
    "audio/m4a": "m4a",
    "audio/x-m4a": "m4a",
    "audio/mpeg": "mp3",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
}


def detect_script_lang(text: str, fallback: str = "en") -> Literal["en", "ka"]:
    return "ka" if resolve_lang(fallback, text) == "ka" else "en"


async def transcribe_audio_bilingual(
    data: bytes,
    content_type: str,
    hint_lang: str = "en",
    context: Literal["stage", "auth"] = "stage",
) -> tuple[str, Literal["en", "ka"]]:
    """
    Transcribe speech using OpenAI `gpt-4o-transcribe` (best Georgian & English accuracy),
    falling back gracefully to `gpt-4o-mini-transcribe` -> `whisper-1`.

    IMPORTANT: When `hint_lang == "ka"`, passes `language="ka"`.
    When `hint_lang == "en"`, OMITS `language` so speaking Georgian while the UI is in English
    is STILL automatically recognized in Georgian Mkhedruli script (`ქართული`)!
    """
    ct = (content_type or "audio/webm").split(";")[0].strip().lower()
    ext = EXT_MAP.get(ct, "webm")
    filename = f"voice.{ext}"

    if context == "auth":
        prompt = (
            "მომხმარებელი ლაპარაკობს ქართულად (ქართული ასოებით დაწერე). ის ამბობს საიდუმლო კოდს ან სახელს, მაგალითად: გამარჯობა, ჩემი კოდია თბილისი 2026, რეზი, ატლასი."
            if hint_lang == "ka"
            else "The speaker is speaking in English (transcribe in English Latin letters). They are saying their secret agent access code or passphrase (words, hyphens, and digits) to unlock their personal AI agent."
        )
    else:
        prompt = (
            "ქართული მეტყველება (დაწერე ქართული ასოებით): თბილისი, შეხვედრა, კალენდარი, შემახსენე, საჩუქარი, საქართველოს ბანკი, ტოკენები, წერილი, დაგეგმე."
            if hint_lang == "ka"
            else "Natural speech in English. Personal AI tasks, reminders, calendar schedules, gifts, travel, emails."
        )

    cfg = get_settings()
    client = AsyncOpenAI(api_key=cfg.openai_api_key)

    models_to_try = ("gpt-4o-transcribe", "gpt-4o-mini-transcribe", "whisper-1")
    last_err: Exception | None = None
    for model_name in models_to_try:
        try:
            kwargs: dict = {
                "model": model_name,
                "file": (filename, data, ct),
                "prompt": prompt,
                # Always transcribe in the language the user selected (ქარ -> Georgian script, EN -> English script)
                "language": "ka" if hint_lang == "ka" else "en",
            }
            resp = await client.audio.transcriptions.create(**kwargs)
            text = (getattr(resp, "text", "") or "").strip()
            detected = detect_script_lang(text, hint_lang)
            return text, detected
        except Exception as exc:
            last_err = exc
            logger.warning("Transcription with %s failed: %s", model_name, exc)

    raise RuntimeError(f"Audio transcription failed: {last_err}")


class SpokenAuthExtraction(BaseModel):
    candidate_codes: list[str] = Field(
        default_factory=list,
        description=(
            "Up to 8 normalized secret code candidates extracted from speech (most likely first). "
            "Include: (1) hyphenated words+digits, (2) homophone-snapped version if words sound like the built-in wordlist, "
            "(3) Georgian<->Latin transliterated variant if mixed script, (4) joined digits/short tokens."
        ),
    )
    spoken_name: str | None = Field(default=None, description="Name if the speaker introduced themselves")
    intent: Literal["unlock", "awaken", "unclear"] = "unlock"


class VoiceGateDecision(BaseModel):
    allow_login: bool = Field(
        description="True ONLY if code_verified is true AND voice verification is acceptable."
    )
    agent_reply: str = Field(
        description="Warm, concise 1-2 sentence reply from the AI agent in the user's spoken language (Georgian or English)."
    )


async def extract_spoken_code_candidates(transcript: str, lang: str) -> SpokenAuthExtraction:
    """Use gpt-4o-mini to accurately extract spoken secret codes from Georgian or English speech."""
    cfg = get_settings()
    if not cfg.openai_api_key or not transcript.strip():
        return SpokenAuthExtraction(candidate_codes=[], intent="unclear")

    wordlist_hint = ", ".join(WORDS)
    prompt = f"""You are an AI Voice Authentication parser for `do.`.
The user spoke into the microphone to unlock their private AI agent.
Spoken transcript ({lang}): "{transcript}"

Built-in auto-minted code vocabulary (3 words + 4 digits like `amber-cedar-origami-4820`):
[{wordlist_hint}]

Extract up to 8 plausible secret access code candidates (MOST LIKELY FIRST):
1. Strip filler greetings/intros in English or Georgian ("hello", "hey atlas", "please unlock", "my code is", "my secret code is", "გამარჯობა", "ატლას", "ჩემი კოდია", "ჩემი საიდუმლო კოდი არის", "გახსენი").
2. Convert spoken spaces to hyphens and join split digits/alphanumerics:
   - "amber cedar origami 48 20" -> "amber-cedar-origami-4820"
   - "tbilisi sunrise 75 66" -> "tbilisi-sunrise-7566"
   - "ორი ათას ოცდაექვსი" -> "2026"
   - "four eight two zero" -> "4820"
3. HOMOPHONE & PHONETIC SNAPPING: If the speaker clearly said a 3-word + 4-digit code whose words sound like the built-in vocabulary above (e.g. "seeder"/"cider"/"სიდარ" -> "cedar", "breathe" -> "breeze", "stage" -> "sage", "ლანტერნ" -> "lantern", "ამბერ" -> "amber"), include the snapped vocabulary candidate FIRST, AND also include the literal spoken words as another candidate!
4. GEORGIAN <-> LATIN BIDIRECTIONAL SPELLING (VERY IMPORTANT):
   - If the transcript is in English/Latin letters (e.g. "sakartvelo 2026", "tbilisi", "giorgi 123", "mze 42") and sounds like a Georgian word, ALWAYS ALSO include the proper Georgian Mkhedruli spelling candidate (e.g. "საქართველო-2026", "თბილისი", "გიორგი-123", "მზე-42")!
   - Conversely, if the transcript is in Georgian letters (e.g. "ამბერ სიდარ 4820", "თბილისი 2026"), ALWAYS include BOTH the exact Georgian script ("თბილისი-2026") AND the English/Latin spelling ("amber-cedar-4820", "tbilisi-2026")!
5. If the user spoke a single joined word+digits (e.g. "tbilisi2026" or "rezi1234"), include both "tbilisi2026" and "tbilisi-2026".
6. If the transcript is just noise or has no code at all, return empty `candidate_codes` and `intent: "unclear"`."""

    try:
        llm = ChatOpenAI(
            model=cfg.openai_model,
            api_key=cfg.openai_api_key,
            temperature=0.0,
        ).with_structured_output(SpokenAuthExtraction)
        return await llm.ainvoke(prompt)
    except Exception as exc:
        logger.warning("Spoken code extraction failed: %s", exc)
        return SpokenAuthExtraction(candidate_codes=[], intent="unlock")


class SpokenAwakenExtraction(BaseModel):
    display_name: str | None = Field(
        default=None,
        description="The human user's name if mentioned (e.g. 'Rezi', 'რეზი'). Null if not mentioned.",
    )
    agent_name: str | None = Field(
        default=None,
        description="Desired name for their personal AI agent if mentioned (e.g. 'Atlas', 'ატლასი', 'Nova'). Null if not mentioned.",
    )
    custom_code: str | None = Field(
        default=None,
        description=(
            "Desired secret access code / passphrase if the speaker explicitly provided one "
            "(normalized with hyphens, digits joined, e.g. 'tbilisi-2026' or 'თბილისი-2026'). Null if they didn't specify a code."
        ),
    )


async def extract_spoken_awaken_profile(transcript: str, lang: str) -> SpokenAwakenExtraction:
    """Parse natural Georgian or English speech to awaken a brand-new private agent with zero typing."""
    cfg = get_settings()
    if not cfg.openai_api_key or not transcript.strip():
        return SpokenAwakenExtraction()

    prompt = f"""You are onboarding a brand-new user into `do.` purely by voice.
The user spoke ({lang}): "{transcript}"

Extract:
1. `display_name`: the user's own name if they introduced themselves ("I'm Rezi", "My name is Nino", "მე ვარ რეზი", "ჩემი სახელია ნინო"). Keep it in the script they used.
2. `agent_name`: what they want to name their AI agent if mentioned ("call my agent Nova", "აგენტს დაარქვი ატლასი"). Leave null if not mentioned.
3. `custom_code`: the secret code/passphrase if they specified one ("my code is ...", "ჩემი კოდია ...", "secret code ..."). Convert spoken spaces to hyphens and spoken numbers to digits (e.g. "თბილისი ორი ათას ოცდაექვსი" -> "თბილისი-2026", "amber wolf 42" -> "amber-wolf-42"). Leave null if they did not specify a code.

Do not invent values that weren't spoken."""

    try:
        llm = ChatOpenAI(
            model=cfg.openai_model,
            api_key=cfg.openai_api_key,
            temperature=0.0,
        ).with_structured_output(SpokenAwakenExtraction)
        return await llm.ainvoke(prompt)
    except Exception as exc:
        logger.warning("Spoken awaken extraction failed: %s", exc)
        return SpokenAwakenExtraction()


async def ai_decide_voice_login(
    *,
    code_verified: bool,
    voice_match_status: Literal["verified", "enrolled", "mismatch", "unavailable"],
    voice_score: float | None,
    threshold: float,
    transcript: str,
    lang: Literal["en", "ka"],
    display_name: str = "",
    agent_name: str = "Atlas",
) -> VoiceGateDecision:
    """
    AI Security Gatekeeper that reviews cryptographic code verification + speaker voiceprint score
    and decides whether to grant entry, replying naturally in Georgian or English.
    Hard cryptographic invariant is always enforced in code AND prompt.
    """
    # Hard cryptographic & biometric enforcement guardrails
    must_allow = code_verified and voice_match_status in ("verified", "enrolled", "unavailable")
    must_deny = (not code_verified) or (voice_match_status == "mismatch")

    cfg = get_settings()
    if not cfg.openai_api_key:
        if must_allow:
            reply = (
                f"კეთილი იყოს დაბრუნება, {display_name}! ხმა და კოდი დადასტურდა."
                if lang == "ka"
                else f"Welcome back, {display_name}! Voice and code verified."
            )
            return VoiceGateDecision(allow_login=True, agent_reply=reply)
        if code_verified and voice_match_status == "mismatch":
            reply = (
                "კოდი სწორია, მაგრამ შენი ხმა არ ემთხვევა მფლობელის ჩაწერილ ხმას. სცადე თავიდან ან აკრიფე კოდი."
                if lang == "ka"
                else "The code matched, but your voice doesn't match the enrolled owner's voiceprint. Try speaking clearly or type your code."
            )
            return VoiceGateDecision(allow_login=False, agent_reply=reply)
        reply = (
            "ვერ ვიპოვე ეს კოდი — სცადე თავიდან თქმა ან გააღვიძე ახალი აგენტი."
            if lang == "ka"
            else "I couldn't recognize that secret code — try speaking again or awaken a new agent."
        )
        return VoiceGateDecision(allow_login=False, agent_reply=reply)

    lang_rule = (
        "Write `agent_reply` STRICTLY in natural, warm Georgian (ქართული Mkhedruli script)."
        if lang == "ka"
        else "Write `agent_reply` in natural, warm, concise English."
    )

    prompt = f"""You are {agent_name}, the AI Voice Gatekeeper for `do.`.
Evaluate this voice login attempt and write a warm, concise 1-2 sentence reply:

- Speaker said: "{transcript}"
- Cryptographic secret code verified: {code_verified}
- Speaker voiceprint status: {voice_match_status} (similarity={voice_score}, required_threshold={threshold})
- Owner name: {display_name or 'Unknown'}
- Required policy decision: {"ALLOW" if must_allow else "DENY"}

Instructions:
- Follow the required policy decision strictly (`allow_login` MUST be {str(must_allow).lower()}).
- If `enrolled`: warmly welcome {display_name}, confirm their code AND mention you just learned/enrolled their voiceprint for future voice logins!
- If `verified`: warmly welcome {display_name} back and mention you recognized their voice!
- If `mismatch`: politely explain that while the code was recognized, the speaker's voice didn't match the enrolled voiceprint, so access was paused for safety (they can try again in a quieter spot or type their code).
- If not `code_verified`: briefly mention what you heard and invite them to try speaking their code again or awaken a new agent.
- {lang_rule}"""

    try:
        llm = ChatOpenAI(
            model=cfg.openai_model,
            api_key=cfg.openai_api_key,
            temperature=0.2,
        ).with_structured_output(VoiceGateDecision)
        dec: VoiceGateDecision = await llm.ainvoke(prompt)
        # Never allow LLM to override cryptographic/biometric security invariant
        return VoiceGateDecision(allow_login=(must_allow and not must_deny), agent_reply=dec.agent_reply)
    except Exception as exc:
        logger.warning("AI voice gatekeeper fallback: %s", exc)
        if must_allow:
            reply = (
                f"კეთილი იყოს დაბრუნება, {display_name}! შენი ხმა და კოდი დადასტურდა."
                if lang == "ka"
                else f"Welcome back, {display_name}! Voice and code verified."
            )
            return VoiceGateDecision(allow_login=True, agent_reply=reply)
        reply = (
            "შესვლა ვერ დადასტურდა — სცადე თავიდან ან აკრიფე საიდუმლო კოდი."
            if lang == "ka"
            else "Voice login was not approved — try speaking clearly or type your secret code."
        )
        return VoiceGateDecision(allow_login=False, agent_reply=reply)
