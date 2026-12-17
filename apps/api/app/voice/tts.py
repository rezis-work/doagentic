from __future__ import annotations

import base64
import hashlib
import logging
from typing import Literal

from openai import AsyncOpenAI

from app.auth.rate_limit_cache import guard_cache
from app.config import get_settings

logger = logging.getLogger("do-agentic.tts")

VoiceName = Literal["nova", "alloy", "echo", "fable", "onyx", "shimmer"]
_VALID_VOICES = {"nova", "alloy", "echo", "fable", "onyx", "shimmer"}


async def synthesize_speech_mp3(
    text: str,
    *,
    voice: str = "nova",
) -> bytes:
    """
    Synthesize natural speech (MP3) using OpenAI `tts-1`, cached in Redis/memory
    so replaying a briefing, note, or gate challenge costs zero extra API calls.
    """
    cleaned = (text or "").strip()[:2500]
    if not cleaned:
        raise ValueError("Nothing to speak.")

    v = voice if voice in _VALID_VOICES else "nova"
    cache_key = "tts:" + hashlib.sha3_256(f"{v}|{cleaned}".encode("utf-8")).hexdigest()[:32]

    cached = await guard_cache.get_json(cache_key)
    if cached and isinstance(cached.get("b64"), str):
        try:
            return base64.b64decode(cached["b64"])
        except Exception:
            pass

    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OpenAI API key is not configured for speech synthesis.")

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    resp = await client.audio.speech.create(
        model="tts-1",
        voice=v,  # type: ignore[arg-type]
        input=cleaned,
        response_format="mp3",
    )
    audio_bytes = resp.read()
    # Cache up to 6 hours for short/medium clips (< 400KB)
    if len(audio_bytes) < 400_000:
        try:
            await guard_cache.set_json(
                cache_key,
                {"b64": base64.b64encode(audio_bytes).decode("ascii")},
                ttl_seconds=21600,
            )
        except Exception:
            pass
    return audio_bytes
