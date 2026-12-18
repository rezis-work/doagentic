from __future__ import annotations

import base64
import logging
from typing import Literal

from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.config import get_settings
from app.llm import openai_parse_kwargs
from app.schemas.models import NoteAccent, NoteCategory, NoteChecklistItem

logger = logging.getLogger("do-agentic.vision")


class _SnapChecklistDraft(BaseModel):
    text: str
    done: bool = False


class _SnapCalendarDraft(BaseModel):
    title: str
    starts_at_iso: str = Field(
        description="ISO-8601 datetime with timezone offset, e.g. 2026-12-20T19:00:00+04:00"
    )
    ends_at_iso: str | None = None
    location: str = ""
    notes: str = ""


class _SnapVisionSchema(BaseModel):
    detected_kind: Literal["note", "calendar", "mission"] = Field(
        description=(
            "Best primary destination for this photo: "
            "'calendar' for flyers/tickets/invites/appointments with dates & times; "
            "'mission' for bills/invoices/shopping lists/tasks requiring action or research; "
            "'note' for whiteboards/handwritten notes/menus/business cards/recipes/books/screenshots."
        )
    )
    agent_reply: str = Field(
        description="Friendly 1-sentence confirmation of what the agent extracted and did."
    )
    title: str = Field(description="Crisp title (3-8 words)")
    summary: str = Field(description="1-sentence summary (max 150 chars)")
    rendered_markdown: str = Field(
        description=(
            "Clean, structured Markdown transcription & key takeaways from the image. "
            "Use ## subheadings if useful, bullet lists, **bold** key values/prices/dates/contacts, "
            "and preserve all URLs, emails, phone numbers, and prices verbatim."
        )
    )
    category: NoteCategory = "note"
    accent_color: NoteAccent = "sky"
    tags: list[str] = Field(default_factory=list)
    checklist: list[_SnapChecklistDraft] = Field(default_factory=list)
    calendar_event: _SnapCalendarDraft | None = None
    mission_intent: str = Field(
        default="",
        description="Actionable intent prompt for the agent if detected_kind == 'mission'",
    )


class SnapAnalysis(BaseModel):
    detected_kind: Literal["note", "calendar", "mission"]
    agent_reply: str
    title: str
    summary: str
    rendered_markdown: str
    category: NoteCategory
    accent_color: NoteAccent
    tags: list[str]
    checklist: list[NoteChecklistItem]
    calendar_event: _SnapCalendarDraft | None = None
    mission_intent: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


async def analyze_snap_image(
    image_bytes: bytes,
    *,
    mime_type: str = "image/jpeg",
    mode: Literal["auto", "note", "calendar", "mission"] = "auto",
    instruction: str = "",
    lang: str = "en",
    now_iso: str = "",
    tz_name: str = "Asia/Tbilisi",
    model: str | None = None,
) -> SnapAnalysis:
    """Use Vision (tier-routed GPT-6 Luna/Terra/Sol/Astra) to turn any photo into a Note, Calendar Event, or Living Mission."""
    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OpenAI API key not configured.")

    safe_mime = mime_type if mime_type.startswith("image/") else "image/jpeg"
    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{safe_mime};base64,{b64}"

    lang_rule = (
        "Respond ENTIRELY in natural Georgian (ქართული) unless the user explicitly writes in English. Keep exact numbers, URLs, emails, and proper nouns verbatim."
        if lang == "ka"
        else "Respond in natural English (or Georgian if the photo text/instruction is clearly in Georgian). Keep exact numbers, URLs, emails, and proper nouns verbatim."
    )

    mode_rule = (
        f"The user explicitly chose mode='{mode}', so set detected_kind='{mode}'."
        if mode != "auto"
        else "Auto-detect whether this image best fits 'calendar' (event/ticket/flyer/appointment), 'mission' (task/bill/product to research/act on), or 'note' (whiteboard/handwritten note/business card/receipt/menu/screenshot)."
    )

    system_prompt = (
        "You are `do.`'s multi-modal Vision Agent (Snap-to-Agent).\n"
        f"Current local time: {now_iso} (timezone: {tz_name}).\n"
        f"{mode_rule}\n"
        f"{lang_rule}\n"
        "- Extract ALL readable text, numbers, dates, contact info, prices, and action items accurately.\n"
        "- Never hallucinate unreadable text; be crisp and editorial.\n"
        "- Always populate `title`, `summary`, and `rendered_markdown` cleanly.\n"
        "- If an event date/time is visible (or mode=='calendar'), populate `calendar_event` with valid ISO-8601 datetime.\n"
        "- If mode=='mission' or detected_kind=='mission', write a rich, actionable `mission_intent`."
    )

    user_text = (
        f"Analyze this snapped photo and turn it into structured agent output."
        + (f"\nUser instruction: {instruction.strip()}" if instruction.strip() else "")
    )

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    resp = await client.beta.chat.completions.parse(
        messages=[
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {"type": "image_url", "image_url": {"url": data_url, "detail": "auto"}},
                ],
            },
        ],
        response_format=_SnapVisionSchema,
        **openai_parse_kwargs(model=model, max_tokens=1800, temperature=0.2, reasoning_effort="low"),
    )
    parsed = resp.choices[0].message.parsed
    usage = resp.usage
    p_tok = int(usage.prompt_tokens) if usage and usage.prompt_tokens else 0
    c_tok = int(usage.completion_tokens) if usage and usage.completion_tokens else 0

    if not parsed:
        raise RuntimeError("Could not parse photo content.")

    kind: Literal["note", "calendar", "mission"] = (
        mode if mode != "auto" else parsed.detected_kind
    )
    checklist = [
        NoteChecklistItem(id=f"chk_{i + 1}", text=c.text.strip()[:160], done=bool(c.done))
        for i, c in enumerate(parsed.checklist[:15])
        if c.text and c.text.strip()
    ]
    tags = [t.strip().lstrip("#").lower()[:28] for t in parsed.tags[:4] if t and t.strip()]

    return SnapAnalysis(
        detected_kind=kind,
        agent_reply=parsed.agent_reply.strip(),
        title=parsed.title.strip()[:120] or "Snapped Note",
        summary=parsed.summary.strip()[:220],
        rendered_markdown=parsed.rendered_markdown.strip() or parsed.summary.strip(),
        category=parsed.category,
        accent_color=parsed.accent_color,
        tags=tags,
        checklist=checklist,
        calendar_event=parsed.calendar_event,
        mission_intent=parsed.mission_intent.strip(),
        prompt_tokens=p_tok,
        completion_tokens=c_tok,
    )
