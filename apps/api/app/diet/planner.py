from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from ddgs import DDGS
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.agent.tools import web_search
from app.config import get_settings
from app.db.postgres import db
from app.events.bus import event_bus
from app.llm import openai_parse_kwargs
from app.schemas.models import (
    DietDay,
    DietGoalType,
    DietGroceryItem,
    DietMeal,
    DietMealSlot,
    DietPlan,
)

logger = logging.getLogger("do-agentic.diet")

_GEORGIAN_RE = re.compile(r"[\u10A0-\u10FF]")
_YT_WATCH_RE = re.compile(
    r"https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?v=|shorts/)[A-Za-z0-9_-]{11}|youtu\.be/[A-Za-z0-9_-]{11})",
    re.I,
)

SLOT_EMOJI: dict[str, str] = {
    "breakfast": "🍳",
    "morning_snack": "🍎",
    "lunch": "🥗",
    "afternoon_snack": "🥜",
    "dinner": "🍽️",
    "evening_snack": "🍵",
}


class _DietMealDraft(BaseModel):
    slot: DietMealSlot = "lunch"
    time_local: str = Field(description="24-hour local meal time HH:MM, e.g. 08:30, 13:00, 19:30")
    name: str = Field(description="Appetizing, specific dish name in the user's language")
    calories: int = Field(ge=50, le=2500)
    protein_g: int = Field(ge=0, le=200)
    carbs_g: int = Field(ge=0, le=300)
    fat_g: int = Field(ge=0, le=150)
    prep_mins: int = Field(ge=2, le=180)
    ingredients: list[str] = Field(
        description="4-10 concrete ingredients with exact measurements (grams, cups, tbsp, pieces)"
    )
    recipe_steps: list[str] = Field(
        description="3-6 clear, actionable step-by-step cooking instructions"
    )
    chef_tip: str = Field(default="", description="1 crisp practical prep/flavor/macro tip")
    youtube_search_query: str = Field(
        description=(
            "Short clean English YouTube recipe search query (3-6 words, e.g. 'high protein chicken quinoa bowl recipe') "
            "for finding a real step-by-step cooking tutorial video"
        )
    )


class _DietDayDraft(BaseModel):
    day_number: int = Field(ge=1, le=7)
    theme: str = Field(description="Short inspiring day theme (e.g. 'Light & High-Protein Start')")
    meals: list[_DietMealDraft] = Field(
        description="3 to 5 meals scheduled across the day in chronological order"
    )


class _DietGroceryDraft(BaseModel):
    name: str
    amount: str
    category: str = Field(description="Aisle category e.g. Produce, Protein, Dairy, Pantry, Spices")


class _DietPlanDraft(BaseModel):
    title: str = Field(description="Crisp, motivating diet plan title (4-8 words)")
    summary: str = Field(description="2-sentence overview of the plan's nutrition strategy")
    goal_type: DietGoalType = "balanced"
    daily_calories_target: int = Field(ge=900, le=6000)
    daily_protein_g: int = Field(ge=30, le=350)
    daily_carbs_g: int = Field(ge=15, le=600)
    daily_fat_g: int = Field(ge=20, le=250)
    hydration_tip: str = Field(description="1 practical daily hydration & timing tip")
    days: list[_DietDayDraft]
    grocery_list: list[_DietGroceryDraft] = Field(
        description="Consolidated shopping list for the entire plan (10-28 items)"
    )


def _safe_tz(tz_name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or "Asia/Tbilisi")
    except Exception:
        return ZoneInfo("Asia/Tbilisi")


def _infer_days_count(prompt: str, explicit_days: int | None) -> int:
    if explicit_days is not None:
        return max(1, min(7, int(explicit_days)))
    low = prompt.lower()
    if any(k in low for k in ("7 day", "7-day", "week", "კვირ", "7 დღ")):
        return 7
    if any(k in low for k in ("5 day", "5-day", "5 დღ")):
        return 5
    if any(k in low for k in ("4 day", "4-day", "4 დღ")):
        return 4
    if any(k in low for k in ("2 day", "2-day", "2 დღ")):
        return 2
    if any(k in low for k in ("1 day", "1-day", "today", "tomorrow", "1 დღ", "დღეს", "ხვალ")):
        return 1
    return 3


def _ddgs_youtube_sync(query: str) -> tuple[str, str] | None:
    try:
        vids = DDGS().videos(query, max_results=6)
        for item in vids or []:
            href = str(item.get("content") or item.get("embed_url") or "")
            m = _YT_WATCH_RE.search(href)
            if m:
                title = str(item.get("title") or "").strip()
                return m.group(0), title[:110]
    except Exception:
        pass
    return None


async def _find_youtube_video(
    meal_name: str,
    youtube_query: str,
    sem: asyncio.Semaphore,
    *,
    default_suffix: str | None = "recipe",
) -> tuple[str, str]:
    """
    Search live video index (DDGS videos -> web_search) for a real direct YouTube
    watch link (`youtube.com/watch?v=...`).
    NEVER fabricates a video ID — falls back to a clean YouTube search URL if none found.
    """
    q_clean = (youtube_query or meal_name).strip()
    if default_suffix and default_suffix.lower() not in q_clean.lower():
        q_clean = f"{q_clean} {default_suffix}"
    fallback_url = f"https://www.youtube.com/results?search_query={quote_plus(q_clean)}"
    fallback_title = f"YouTube: {q_clean}"

    async with sem:
        try:
            direct = await asyncio.to_thread(_ddgs_youtube_sync, q_clean)
            if direct:
                return direct[0], (direct[1] or fallback_title)
        except Exception:
            pass

        try:
            results, _provider = await web_search(
                f"{q_clean} youtube",
                max_results=5,
            )
            for item in results:
                url = str(item.get("url") or "")
                m = _YT_WATCH_RE.search(url)
                if m:
                    clean_yt = m.group(0)
                    title = str(item.get("title") or "").replace(" - YouTube", "").strip()
                    return clean_yt, (title[:110] or fallback_title)
        except Exception:
            logger.debug("YouTube search failed for %s; using search fallback", q_clean)

    return fallback_url, fallback_title


def _format_meal_calendar_notes(meal: DietMeal, day_theme: str, lang: str) -> str:
    is_ka = lang == "ka"
    macros = (
        f"🔥 {meal.calories} კკალ · ცილა {meal.protein_g}გ · ნახშირწყლები {meal.carbs_g}გ · ცხიმი {meal.fat_g}გ · ⏱ {meal.prep_mins} წთ"
        if is_ka
        else f"🔥 {meal.calories} kcal · {meal.protein_g}g P · {meal.carbs_g}g C · {meal.fat_g}g F · ⏱ {meal.prep_mins} min"
    )
    parts: list[str] = [macros]
    if day_theme:
        parts.append(f"✨ {day_theme}")

    if meal.ingredients:
        hdr = "🛒 ინგრედიენტები:" if is_ka else "🛒 Ingredients:"
        parts.append(hdr + "\n" + "\n".join(f"• {ing}" for ing in meal.ingredients))

    if meal.recipe_steps:
        hdr = "👨‍🍳 მომზადება:" if is_ka else "👨‍🍳 Recipe:"
        parts.append(
            hdr + "\n" + "\n".join(f"{idx + 1}. {st}" for idx, st in enumerate(meal.recipe_steps))
        )

    if meal.chef_tip:
        hdr = "💡 რჩევა:" if is_ka else "💡 Tip:"
        parts.append(f"{hdr} {meal.chef_tip}")

    if meal.youtube_url:
        hdr = "▶️ YouTube რეცეპტი:" if is_ka else "▶️ YouTube Recipe:"
        parts.append(f"{hdr} {meal.youtube_url}")

    return "\n\n".join(parts)


async def generate_diet_plan(
    user_id: str,
    *,
    prompt: str,
    days_count: int | None = None,
    daily_calories: int | None = None,
    start_date_str: str | None = None,
    attach_to_calendar: bool = True,
    timezone_name: str | None = None,
    lang: str = "en",
) -> tuple[DietPlan, int]:
    """
    Generate a full structured multi-day diet plan with recipes, macros, grocery list,
    real YouTube cooking links, and optional automatic Calendar event attachment.
    Powered by `gpt-6-luna`!
    """
    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OpenAI API key is not configured.")

    cal_prefs = await db.get_or_create_calendar_prefs(user_id)
    tz_str = timezone_name or cal_prefs.timezone or "Asia/Tbilisi"
    tz = _safe_tz(tz_str)
    now_local = datetime.now(tz)

    if start_date_str:
        try:
            start_d = date.fromisoformat(start_date_str)
        except Exception:
            start_d = now_local.date()
    else:
        # If it's already late evening (after 19:00), default start_date to tomorrow
        start_d = (now_local + timedelta(days=1)).date() if now_local.hour >= 19 else now_local.date()

    n_days = _infer_days_count(prompt, days_count)
    effective_lang: Literal["en", "ka"] = (
        "ka" if (_GEORGIAN_RE.search(prompt) or lang == "ka") else "en"
    )
    lang_directive = (
        "Write ALL titles, dish names, ingredients, recipe steps, chef tips, hydration tip, and grocery items in natural, delicious Georgian (ქართული). "
        "Keep ONLY `youtube_search_query` in clean English (e.g. 'chicken avocado salad healthy recipe') so YouTube video search finds great tutorials."
        if effective_lang == "ka"
        else "Write everything in crisp, appetizing, natural English."
    )

    cal_hint = f"Target daily calories: ~{daily_calories} kcal." if daily_calories else "Pick a healthy, realistic calorie target matching the user's goal."

    system_prompt = (
        "You are `do.`'s Master Clinical Nutritionist & Culinary Agent.\n"
        f"Design a deeply practical, delicious, realistic {n_days}-day diet plan tailored strictly to the user's request.\n"
        f"{cal_hint}\n"
        "Requirements:\n"
        f"- Generate EXACTLY {n_days} day(s) (`day_number` 1 through {n_days}).\n"
        "- Each day must include 3 to 5 well-timed meals (`time_local` in HH:MM, e.g. 08:30, 12:30, 16:00, 19:30).\n"
        "- Every meal MUST have realistic macros (calories, protein_g, carbs_g, fat_g), exact measured ingredients, "
        "clear step-by-step cooking instructions that a real person can follow immediately, a practical chef tip, "
        "and a clean English `youtube_search_query` for finding a cooking tutorial.\n"
        "- Vary meals across days so the user doesn't get bored, while keeping prep realistic and grocery shopping smart.\n"
        "- Respect all allergies, dietary restrictions, budget, and cooking time constraints mentioned.\n"
        f"- {lang_directive}"
    )

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    resp = await client.beta.chat.completions.parse(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"USER DIET REQUEST:\n{prompt.strip()}"},
        ],
        response_format=_DietPlanDraft,
        **openai_parse_kwargs(
            max_tokens=max(3500, n_days * 1600),
            temperature=0.35,
            reasoning_effort="low",
        ),
    )
    parsed = resp.choices[0].message.parsed
    usage = resp.usage
    if usage and (usage.prompt_tokens or usage.completion_tokens):
        next_wallet = await db.record_token_usage(
            user_id,
            None,
            "diet_plan_generate",
            int(usage.prompt_tokens or 0),
            int(usage.completion_tokens or 0),
        )
        await event_bus.publish(user_id, "tokens.updated", next_wallet.model_dump(mode="json"))

    if not parsed or not parsed.days:
        raise RuntimeError("Could not generate diet plan structure.")

    # Parallel live YouTube recipe search for every unique meal
    sem = asyncio.Semaphore(5)
    unique_queries: dict[str, tuple[str, str]] = {}
    for d in parsed.days:
        for m in d.meals:
            key = (m.youtube_search_query or m.name).strip().lower()
            if key not in unique_queries:
                unique_queries[key] = (m.name, m.youtube_search_query or m.name)

    keys = list(unique_queries.keys())
    yt_tasks = [
        _find_youtube_video(unique_queries[k][0], unique_queries[k][1], sem)
        for k in keys
    ]
    yt_results = await asyncio.gather(*yt_tasks, return_exceptions=True)
    yt_map: dict[str, tuple[str, str]] = {}
    for k, r in zip(keys, yt_results):
        if isinstance(r, tuple):
            yt_map[k] = r
        else:
            q = unique_queries[k][1]
            yt_map[k] = (
                f"https://www.youtube.com/results?search_query={quote_plus(q + ' recipe')}",
                f"YouTube: {q}",
            )

    days_models: list[DietDay] = []
    for d_idx, d_draft in enumerate(parsed.days[:7]):
        day_date = (start_d + timedelta(days=d_idx)).isoformat()
        meals_models: list[DietMeal] = []
        total_cals = 0
        for m_idx, m_draft in enumerate(d_draft.meals):
            q_key = (m_draft.youtube_search_query or m_draft.name).strip().lower()
            yt_url, yt_title = yt_map.get(q_key, ("", ""))
            # Sanitize HH:MM
            tm = m_draft.time_local.strip()
            if not re.match(r"^\d{2}:\d{2}$", tm):
                tm = ["08:30", "11:30", "13:30", "16:30", "19:30"][min(m_idx, 4)]
            total_cals += int(m_draft.calories)
            meals_models.append(
                DietMeal(
                    id=f"d{d_idx + 1}_m{m_idx + 1}",
                    slot=m_draft.slot,
                    time_local=tm,
                    name=m_draft.name.strip()[:140],
                    calories=int(m_draft.calories),
                    protein_g=int(m_draft.protein_g),
                    carbs_g=int(m_draft.carbs_g),
                    fat_g=int(m_draft.fat_g),
                    prep_mins=int(m_draft.prep_mins),
                    ingredients=[i.strip() for i in m_draft.ingredients if i and i.strip()][:14],
                    recipe_steps=[s.strip() for s in m_draft.recipe_steps if s and s.strip()][:10],
                    chef_tip=(m_draft.chef_tip or "").strip()[:240],
                    youtube_url=yt_url,
                    youtube_title=yt_title,
                    calendar_event_id=None,
                )
            )
        days_models.append(
            DietDay(
                day_number=d_idx + 1,
                date_iso=day_date,
                theme=d_draft.theme.strip()[:120],
                total_calories=total_cals,
                meals=meals_models,
            )
        )

    grocery_models = [
        DietGroceryItem(
            id=f"gro_{i + 1}",
            name=g.name.strip()[:100],
            amount=g.amount.strip()[:60],
            category=g.category.strip()[:40] or "General",
            checked=False,
        )
        for i, g in enumerate(parsed.grocery_list[:40])
        if g.name and g.name.strip()
    ]

    plan = await db.create_diet_plan(
        user_id=user_id,
        title=parsed.title.strip()[:120] or "Personal Diet Plan",
        summary=parsed.summary.strip()[:320],
        raw_prompt=prompt.strip(),
        goal_type=parsed.goal_type,
        days_count=len(days_models),
        start_date=start_d.isoformat(),
        daily_calories_target=int(parsed.daily_calories_target),
        daily_protein_g=int(parsed.daily_protein_g),
        daily_carbs_g=int(parsed.daily_carbs_g),
        daily_fat_g=int(parsed.daily_fat_g),
        hydration_tip=parsed.hydration_tip.strip()[:260],
        days=days_models,
        grocery_list=grocery_models,
        calendar_attached=False,
        calendar_events_count=0,
        lang=effective_lang,
    )

    created_events_count = 0
    if attach_to_calendar:
        plan, created_events_count = await attach_diet_plan_to_calendar(
            user_id,
            plan,
            start_date_str=start_d.isoformat(),
            timezone_name=tz_str,
        )
    else:
        all_plans = await db.list_diet_plans(user_id)
        await event_bus.publish(
            user_id,
            "diet.updated",
            {"plans": [p.model_dump(mode="json") for p in all_plans]},
        )

    return plan, created_events_count


async def attach_diet_plan_to_calendar(
    user_id: str,
    plan: DietPlan,
    *,
    start_date_str: str | None = None,
    timezone_name: str | None = None,
) -> tuple[DietPlan, int]:
    """Attach every meal across every day to the user's Agentic Calendar with full recipe + YouTube link."""
    cal_prefs = await db.get_or_create_calendar_prefs(user_id)
    tz_str = timezone_name or cal_prefs.timezone or "Asia/Tbilisi"
    tz = _safe_tz(tz_str)
    reminders = cal_prefs.default_reminders or [60, 0]

    # Clean up any previously attached events for this plan before creating fresh ones
    old_ids = [
        m.calendar_event_id
        for d in plan.days
        for m in d.meals
        if m.calendar_event_id
    ]
    if old_ids:
        await db.delete_calendar_events_by_ids(user_id, old_ids)

    base_date_str = start_date_str or plan.start_date
    try:
        base_d = date.fromisoformat(base_date_str)
    except Exception:
        base_d = datetime.now(tz).date()

    created_count = 0
    updated_days: list[DietDay] = []
    for d_idx, day in enumerate(plan.days):
        cur_date = base_d + timedelta(days=d_idx)
        updated_meals: list[DietMeal] = []
        for meal in day.meals:
            try:
                hh, mm = [int(x) for x in meal.time_local.split(":")]
            except Exception:
                hh, mm = 13, 0
            local_start = datetime(
                cur_date.year, cur_date.month, cur_date.day, hh, mm, tzinfo=tz
            )
            starts_utc = local_start.astimezone(timezone.utc)
            ends_utc = starts_utc + timedelta(minutes=max(30, min(90, meal.prep_mins + 25)))
            emoji = SLOT_EMOJI.get(meal.slot, "🍽️")
            ev_title = f"{emoji} {meal.name} ({meal.calories} kcal)"[:140]
            ev_notes = _format_meal_calendar_notes(meal, day.theme, plan.lang)

            ev = await db.create_calendar_event(
                user_id=user_id,
                title=ev_title,
                starts_at=starts_utc,
                ends_at=ends_utc,
                notes=ev_notes,
                location=plan.title[:100],
                source="agent",
                remind_before_mins=reminders,
            )
            created_count += 1
            updated_meals.append(meal.model_copy(update={"calendar_event_id": ev.id}))

        updated_days.append(
            day.model_copy(update={"date_iso": cur_date.isoformat(), "meals": updated_meals})
        )

    updated_plan = await db.update_diet_plan(
        plan.id,
        user_id,
        start_date=base_d.isoformat(),
        days=updated_days,
        calendar_attached=True,
        calendar_events_count=created_count,
    )
    assert updated_plan is not None

    all_events = await db.list_calendar_events(user_id)
    await event_bus.publish(
        user_id,
        "calendar.updated",
        {
            "events": [e.model_dump(mode="json") for e in all_events],
            "prefs": cal_prefs.model_dump(mode="json"),
        },
    )
    all_plans = await db.list_diet_plans(user_id)
    await event_bus.publish(
        user_id,
        "diet.updated",
        {"plans": [p.model_dump(mode="json") for p in all_plans]},
    )
    return updated_plan, created_count


async def detach_diet_plan_from_calendar(user_id: str, plan: DietPlan) -> DietPlan:
    old_ids = [
        m.calendar_event_id
        for d in plan.days
        for m in d.meals
        if m.calendar_event_id
    ]
    if old_ids:
        await db.delete_calendar_events_by_ids(user_id, old_ids)

    cleared_days = [
        d.model_copy(
            update={"meals": [m.model_copy(update={"calendar_event_id": None}) for m in d.meals]}
        )
        for d in plan.days
    ]
    updated_plan = await db.update_diet_plan(
        plan.id,
        user_id,
        days=cleared_days,
        calendar_attached=False,
        calendar_events_count=0,
    )
    assert updated_plan is not None

    cal_prefs = await db.get_or_create_calendar_prefs(user_id)
    all_events = await db.list_calendar_events(user_id)
    await event_bus.publish(
        user_id,
        "calendar.updated",
        {
            "events": [e.model_dump(mode="json") for e in all_events],
            "prefs": cal_prefs.model_dump(mode="json"),
        },
    )
    all_plans = await db.list_diet_plans(user_id)
    await event_bus.publish(
        user_id,
        "diet.updated",
        {"plans": [p.model_dump(mode="json") for p in all_plans]},
    )
    return updated_plan
