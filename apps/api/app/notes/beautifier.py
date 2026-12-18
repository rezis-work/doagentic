from __future__ import annotations

import logging
import re
from typing import Literal

from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.config import get_settings
from app.llm import openai_parse_kwargs
from app.schemas.models import NoteAccent, NoteCategory, NoteChecklistItem

logger = logging.getLogger("do-agentic.notes")

_GEORGIAN_RE = re.compile(r"[\u10A0-\u10FF]")


def _detect_note_lang(text: str, preferred: str = "en") -> Literal["en", "ka"]:
    if _GEORGIAN_RE.search(text or ""):
        return "ka"
    return "ka" if preferred == "ka" else "en"


class _BeautifiedChecklistDraft(BaseModel):
    text: str = Field(description="Concise actionable checklist item text (max 140 chars)")
    done: bool = False


class _BeautifiedNoteSchema(BaseModel):
    title: str = Field(description="Crisp, editorial note title (3-8 words, same language as input)")
    summary: str = Field(description="Single-sentence takeaway (max 140 chars, same language as input)")
    rendered_markdown: str = Field(
        description=(
            "Nicely formatted, clean Markdown rendering of the user's note. "
            "Use ## section headings only when helpful, concise bullet points, **bold** key facts/names/numbers, "
            "`inline code` for technical terms/commands, > callout quote for key insight or reminder, "
            "and preserve all URLs/emails/dates verbatim. Do NOT repeat the main title as an H1 at the top. "
            "Do NOT invent facts the user did not write or say."
        )
    )
    category: NoteCategory = "note"
    accent_color: NoteAccent = "amber"
    tags: list[str] = Field(
        default_factory=list,
        description="1 to 3 short lowercase tags (without #), in the same language as the note",
    )
    checklist: list[_BeautifiedChecklistDraft] = Field(
        default_factory=list,
        description=(
            "Only include if the note mentions concrete action items, to-dos, shopping items, or follow-ups. "
            "Leave empty for pure reflections/ideas/references."
        ),
    )


class BeautifiedNoteResult(BaseModel):
    title: str
    summary: str
    rendered_markdown: str
    category: NoteCategory
    accent_color: NoteAccent
    tags: list[str]
    checklist: list[NoteChecklistItem]
    ai_polished: bool
    prompt_tokens: int = 0
    completion_tokens: int = 0


def _fallback_format_note(
    raw_content: str,
    title_hint: str | None = None,
    accent_hint: NoteAccent | None = None,
) -> BeautifiedNoteResult:
    cleaned = raw_content.strip()
    lines = [ln.rstrip() for ln in cleaned.splitlines()]
    non_empty = [ln.strip() for ln in lines if ln.strip()]

    # Derive title
    if title_hint and title_hint.strip():
        title = title_hint.strip()[:120]
    elif non_empty:
        first = re.sub(r"^[#*\-\[\]\s]+", "", non_empty[0]).strip()
        title = (first[:68] + "…") if len(first) > 68 else (first or "Quick Note")
    else:
        title = "Quick Note"

    # Extract explicit markdown checkboxes or bullet items if present
    checklist: list[NoteChecklistItem] = []
    checkbox_re = re.compile(r"^\s*[-*]\s*\[( |x|X)\]\s+(.+)$")
    body_lines: list[str] = []
    for idx, ln in enumerate(lines):
        m = checkbox_re.match(ln)
        if m:
            checklist.append(
                NoteChecklistItem(
                    id=f"chk_{idx + 1}",
                    text=m.group(2).strip()[:160],
                    done=m.group(1).lower() == "x",
                )
            )
        else:
            body_lines.append(ln)

    rendered = "\n".join(body_lines).strip() or cleaned
    summary_src = non_empty[1] if len(non_empty) > 1 else (non_empty[0] if non_empty else "")
    summary = re.sub(r"^[#*\-\s]+", "", summary_src).strip()[:140]
    category: NoteCategory = "checklist" if checklist else "note"

    return BeautifiedNoteResult(
        title=title,
        summary=summary,
        rendered_markdown=rendered,
        category=category,
        accent_color=accent_hint or ("emerald" if checklist else "amber"),
        tags=[],
        checklist=checklist,
        ai_polished=False,
    )


async def beautify_quick_note(
    raw_content: str,
    *,
    title_hint: str | None = None,
    accent_hint: NoteAccent | None = None,
    enhance_with_ai: bool = True,
    lang: str = "en",
) -> BeautifiedNoteResult:
    """Turn a quick raw note (typed or spoken) into a clean, nicely rendered structured note."""
    cleaned = (raw_content or "").strip()
    if not cleaned:
        return _fallback_format_note("Untitled note", title_hint=title_hint, accent_hint=accent_hint)

    settings = get_settings()
    if not enhance_with_ai or not settings.openai_api_key:
        return _fallback_format_note(cleaned, title_hint=title_hint, accent_hint=accent_hint)

    note_lang = _detect_note_lang(cleaned, lang)
    lang_directive = (
        "Respond ENTIRELY in natural, crisp Georgian (ქართული). Keep proper nouns/URLs/technical identifiers intact."
        if note_lang == "ka"
        else "Respond ENTIRELY in natural, crisp English."
    )

    system_prompt = (
        "You are an editorial note designer inside `do.`, an agentic workspace.\n"
        "The user just captured a quick note (possibly messy, unstructured, or dictated by voice).\n"
        "Your job is to render it NICELY so it is a joy to read later:\n"
        "- Preserve 100% of the user's real facts, names, numbers, dates, and URLs.\n"
        "- NEVER invent information, steps, or details the user did not mention.\n"
        "- Fix punctuation/typos/spoken filler words gently while keeping the user's authentic voice.\n"
        "- Format `rendered_markdown` cleanly: use short paragraphs, crisp bullet lists (`- ...`), "
        "`##` subheadings only when there are 2+ distinct topics, `**bold**` for key points, "
        "and `> ...` for a standout insight or quote.\n"
        "- Do NOT start `rendered_markdown` with an `# H1` title (the UI displays `title` separately).\n"
        "- If the user mentions tasks, follow-ups, or items to buy/do, also extract them into `checklist`.\n"
        "- Pick the best matching `category` (`note`, `idea`, `meeting`, `checklist`, `plan`, `reference`, `journal`) "
        "and a fitting `accent_color` (`amber` for ideas/general, `emerald` for checklists/plans, "
        "`violet` for reflections/meetings, `sky` for references/tech, `rose` for urgent/personal).\n"
        f"- {lang_directive}"
    )

    user_msg = f"RAW QUICK NOTE:\n{cleaned}"
    if title_hint and title_hint.strip():
        user_msg = f"PREFERRED TITLE: {title_hint.strip()}\n\n{user_msg}"

    try:
        client = AsyncOpenAI(api_key=settings.openai_api_key)
        resp = await client.beta.chat.completions.parse(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_msg},
            ],
            response_format=_BeautifiedNoteSchema,
            **openai_parse_kwargs(max_tokens=1600, temperature=0.25, reasoning_effort="low"),
        )
        parsed = resp.choices[0].message.parsed
        usage = resp.usage
        p_tok = int(usage.prompt_tokens) if usage and usage.prompt_tokens else 0
        c_tok = int(usage.completion_tokens) if usage and usage.completion_tokens else 0

        if not parsed:
            return _fallback_format_note(cleaned, title_hint=title_hint, accent_hint=accent_hint)

        tags_clean: list[str] = []
        seen: set[str] = set()
        for t in parsed.tags[:4]:
            tag = re.sub(r"^#+", "", (t or "").strip()).lower()[:28]
            if tag and tag not in seen:
                seen.add(tag)
                tags_clean.append(tag)

        checklist_items = [
            NoteChecklistItem(
                id=f"chk_{i + 1}",
                text=item.text.strip()[:160],
                done=bool(item.done),
            )
            for i, item in enumerate(parsed.checklist[:15])
            if item.text and item.text.strip()
        ]

        final_title = (
            title_hint.strip()[:120]
            if (title_hint and title_hint.strip())
            else parsed.title.strip()[:120]
        ) or "Quick Note"

        return BeautifiedNoteResult(
            title=final_title,
            summary=parsed.summary.strip()[:220],
            rendered_markdown=parsed.rendered_markdown.strip() or cleaned,
            category=parsed.category,
            accent_color=accent_hint or parsed.accent_color,
            tags=tags_clean,
            checklist=checklist_items,
            ai_polished=True,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
        )
    except Exception:
        logger.exception("Quick note AI beautifier failed; falling back to clean formatter")
        return _fallback_format_note(cleaned, title_hint=title_hint, accent_hint=accent_hint)
