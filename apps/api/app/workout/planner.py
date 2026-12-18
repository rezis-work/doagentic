from __future__ import annotations

import asyncio
import base64
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.config import get_settings
from app.db.postgres import db
from app.diet.planner import _find_youtube_video, generate_diet_plan, resolve_youtube_batch
from app.events.bus import event_bus
from app.llm import openai_parse_kwargs
from app.schemas.models import (
    DietPlan,
    SnapEquipmentResponse,
    WorkoutDay,
    WorkoutExercise,
    WorkoutGoalType,
    WorkoutPlan,
    WorkoutSetLog,
)

logger = logging.getLogger("do-agentic.workout")

_GEORGIAN_RE = re.compile(r"[\u10A0-\u10FF]")


class _ExerciseDraft(BaseModel):
    name: str = Field(description="Clear exercise name in the user's language")
    muscle_group: str = Field(description="Primary muscle group e.g. Chest, Back, Quads, Shoulders")
    sets: int = Field(ge=1, le=12)
    reps_target: str = Field(description="Rep target e.g. '8-10', '12-15', '30s hold'")
    rest_secs: int = Field(ge=0, le=600, description="Rest timer seconds between sets e.g. 60, 90, 120")
    target_weight_hint: str = Field(
        default="",
        description="Practical starting or progressive-overload weight hint e.g. 'RPE 8 · ~75kg' or 'Bodyweight'",
    )
    form_cues: list[str] = Field(
        description="2-3 concise, biomechanically accurate form cues to stay injury-free"
    )
    equipment: str = Field(default="Gym", description="Equipment needed e.g. Dumbbells, Cable, Barbell, Bodyweight")
    youtube_search_query: str = Field(
        description=(
            "Clean English YouTube exercise form tutorial query (3-6 words, "
            "e.g. 'incline dumbbell press proper form')"
        )
    )


class _WorkoutDayDraft(BaseModel):
    day_number: int = Field(ge=1, le=7)
    is_rest_day: bool = False
    focus: str = Field(description="Session focus e.g. 'Push — Chest, Shoulders & Triceps' or 'Active Recovery'")
    duration_mins: int = Field(ge=0, le=240)
    warmup: list[str] = Field(default_factory=list, description="2-4 quick dynamic warmup items (empty on rest days)")
    exercises: list[_ExerciseDraft] = Field(
        default_factory=list,
        description="4-7 well-ordered exercises on training days (0-2 light mobility drills on rest days)",
    )
    cooldown: list[str] = Field(default_factory=list, description="2-3 quick cooldown/stretch items")


class _WorkoutPlanDraft(BaseModel):
    title: str = Field(description="Motivating workout split title (4-8 words)")
    summary: str = Field(description="2-sentence overview of the training program")
    goal_type: WorkoutGoalType = "hypertrophy"
    experience_level: str = Field(default="intermediate", description="beginner | intermediate | advanced")
    equipment_notes: str = Field(default="", description="Short summary of equipment used")
    progression_rule: str = Field(
        description="1 clear progressive overload rule (e.g. 'Add +2.5kg once you hit top reps on all sets')"
    )
    days: list[_WorkoutDayDraft]


class _CoachSwapDraft(BaseModel):
    action: Literal["swap_exercise", "log_set", "advice_only"]
    target_exercise_id: str | None = Field(
        default=None,
        description="Exact id of the exercise in today's session being swapped or logged",
    )
    replacement_exercise: _ExerciseDraft | None = Field(
        default=None,
        description="Required when action == 'swap_exercise'",
    )
    logged_weight_kg: float | None = Field(default=None, description="Weight in kg if action == 'log_set'")
    logged_reps: int | None = Field(default=None, description="Reps completed if action == 'log_set'")
    agent_reply: str = Field(
        description="Crisp, energizing 1-2 sentence Coach reply suitable for AirPods TTS (no markdown)"
    )


class _EquipmentVisionDraft(BaseModel):
    equipment_detected: list[str] = Field(
        description="Specific gym machines or home equipment identified in the photo"
    )
    agent_reply: str = Field(description="Crisp 1-2 sentence summary of what the Vision Coach sees")
    machine_guide_markdown: str = Field(
        description=(
            "Clean Markdown guide explaining how to set up and safely use the photographed machine/equipment: "
            "## Setup & Adjustments, ## Target Muscles, ## Step-by-Step Form, ## Common Mistakes."
        )
    )
    workout_prompt: str = Field(
        description="Detailed workout generation prompt using ONLY the equipment detected in this photo"
    )


def _safe_tz(tz_name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or "Asia/Tbilisi")
    except Exception:
        return ZoneInfo("Asia/Tbilisi")


def _infer_workout_days(prompt: str, explicit_days: int | None) -> int:
    if explicit_days is not None:
        return max(1, min(7, int(explicit_days)))
    low = prompt.lower()
    for n, pats in [
        (7, ("7 day", "7-day", "7 დღ", "every day")),
        (6, ("6 day", "6-day", "6 დღ")),
        (5, ("5 day", "5-day", "5 დღ")),
        (4, ("4 day", "4-day", "4 დღ", "upper/lower", "upper lower")),
        (3, ("3 day", "3-day", "3 დღ", "full body")),
        (2, ("2 day", "2-day", "2 დღ")),
        (1, ("1 day", "1-day", "single", "today", "1 დღ", "დღეს")),
    ]:
        if any(p in low for p in pats):
            return n
    return 4


def _build_prior_pr_context(existing_plans: list[WorkoutPlan]) -> str:
    """Summarize recent logged weights/reps across prior plans so gpt-6-luna applies Progressive Overload."""
    records: dict[str, str] = {}
    for p in existing_plans[:4]:
        for d in p.days:
            for ex in d.exercises:
                completed_logs = [s for s in ex.set_logs if s.completed and (s.weight_kg or s.reps)]
                if completed_logs:
                    best = max(
                        completed_logs,
                        key=lambda s: ((s.weight_kg or 0.0), (s.reps or 0)),
                    )
                    key = ex.name.strip().lower()
                    if key not in records:
                        w_txt = f"{best.weight_kg:g}kg" if best.weight_kg is not None else "BW"
                        r_txt = f"x{best.reps}" if best.reps is not None else ""
                        records[key] = f"{ex.name}: {w_txt} {r_txt}".strip()
    if not records:
        return ""
    return "USER'S RECENT LOGGED WEIGHTS (apply smart Progressive Overload +2.5% to +5% where appropriate):\n" + "\n".join(
        f"- {v}" for v in list(records.values())[:15]
    )


def _format_workout_calendar_notes(day: WorkoutDay, plan: WorkoutPlan) -> str:
    is_ka = plan.lang == "ka"
    parts: list[str] = [
        f"🏋️ {day.focus} · ⏱ {day.duration_mins} {'წთ' if is_ka else 'min'}"
    ]
    if day.warmup:
        hdr = "🔥 გახურება:" if is_ka else "🔥 Warm-up:"
        parts.append(hdr + "\n" + "\n".join(f"• {w}" for w in day.warmup))

    if day.exercises:
        hdr = "💪 ვარჯიშები:" if is_ka else "💪 Working Sets:"
        ex_lines: list[str] = []
        for idx, ex in enumerate(day.exercises):
            weight_bit = f" · {ex.target_weight_hint}" if ex.target_weight_hint else ""
            line = f"{idx + 1}. {ex.name} — {ex.sets}×{ex.reps_target} (rest {ex.rest_secs}s{weight_bit})"
            if ex.youtube_url:
                line += f"\n   ▶ {ex.youtube_url}"
            ex_lines.append(line)
        parts.append(hdr + "\n" + "\n".join(ex_lines))

    if day.cooldown:
        hdr = "🧘 გაწელვა:" if is_ka else "🧘 Cool-down:"
        parts.append(hdr + "\n" + "\n".join(f"• {c}" for c in day.cooldown))

    if plan.progression_rule:
        parts.append(f"📈 {plan.progression_rule}")

    return "\n\n".join(parts)


async def _find_exercise_youtube(name: str, query: str, sem: asyncio.Semaphore) -> tuple[str, str]:
    q = (query or name).strip()
    if not any(k in q.lower() for k in ("form", "tutorial", "how to", "exercise")):
        q = f"{q} proper form tutorial"
    return await _find_youtube_video(name, q, sem, default_suffix=None)


async def generate_workout_plan(
    user_id: str,
    *,
    prompt: str,
    days_count: int | None = None,
    preferred_time: str = "18:30",
    start_date_str: str | None = None,
    attach_to_calendar: bool = True,
    linked_diet_plan_id: str | None = None,
    timezone_name: str | None = None,
    lang: str = "en",
) -> tuple[WorkoutPlan, int]:
    """Build a complete gym/home workout split with gpt-6-luna, YouTube form demos & Calendar sync."""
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
        start_d = now_local.date()

    n_training_days = _infer_workout_days(prompt, days_count)
    # Build a full week (or exact n days if user asked for 1-3 quick days)
    total_schedule_days = n_training_days if n_training_days <= 3 else 7

    effective_lang: Literal["en", "ka"] = (
        "ka" if (_GEORGIAN_RE.search(prompt) or lang == "ka") else "en"
    )
    lang_directive = (
        "Write ALL titles, summaries, session focuses, exercise names, form cues, warm-ups, cool-downs, "
        "and progression rules in natural Georgian (ქართული). Keep ONLY `youtube_search_query` in clean English "
        "(e.g. 'incline dumbbell press proper form') so YouTube form search finds the best tutorials."
        if effective_lang == "ka"
        else "Write everything in crisp, expert, motivating English."
    )

    existing_plans = await db.list_workout_plans(user_id, limit=5)
    pr_context = _build_prior_pr_context(existing_plans)

    linked_diet_context = ""
    linked_diet: DietPlan | None = None
    if linked_diet_plan_id:
        linked_diet = await db.get_diet_plan(linked_diet_plan_id, user_id)
        if linked_diet:
            linked_diet_context = (
                f"\nLINKED DIET PLAN TO SYNC WITH:\n"
                f"- Title: {linked_diet.title} (goal={linked_diet.goal_type})\n"
                f"- Daily targets: {linked_diet.daily_calories_target} kcal, "
                f"{linked_diet.daily_protein_g}g protein, {linked_diet.daily_carbs_g}g carbs, {linked_diet.daily_fat_g}g fat.\n"
                f"- Align training intensity and volume cleanly with this nutrition plan."
            )

    system_prompt = (
        "You are `do.`'s Elite Strength & Conditioning Coach.\n"
        f"Design a smart, structured workout split spanning {total_schedule_days} calendar day(s) "
        f"containing {n_training_days} focused training day(s) and {max(0, total_schedule_days - n_training_days)} rest/active-recovery day(s).\n"
        "Requirements:\n"
        f"- Generate EXACTLY {total_schedule_days} day(s) (`day_number` 1..{total_schedule_days}).\n"
        "- On training days (`is_rest_day=false`): include a brief dynamic warm-up, 4 to 6 well-sequenced exercises "
        "(compound movements first, isolation last), exact sets, rep ranges, rest seconds, realistic target weight/RPE hints, "
        "2-3 sharp form cues, and a clean English `youtube_search_query`.\n"
        "- On rest days (`is_rest_day=true`): set `exercises=[]`, give a short active recovery tip.\n"
        f"- {lang_directive}\n"
        + (f"\n{pr_context}\n" if pr_context else "")
        + linked_diet_context
    )

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    target_model = await db.get_user_model_for_task(user_id, "bulk")
    per_day_budget = 2400 if effective_lang == "ka" else 1600
    base_max_tokens = min(22000, max(6000, total_schedule_days * per_day_budget))

    parsed: _WorkoutPlanDraft | None = None
    total_prompt_tok = 0
    total_comp_tok = 0
    last_err: Exception | None = None

    for attempt in range(2):
        extra_concise = (
            "\nKeep form cues concise (1 short phrase each) so the complete JSON fits cleanly."
            if attempt == 1
            else ""
        )
        try:
            resp = await client.beta.chat.completions.parse(
                messages=[
                    {"role": "system", "content": system_prompt + extra_concise},
                    {"role": "user", "content": f"USER WORKOUT REQUEST:\n{prompt.strip()}"},
                ],
                response_format=_WorkoutPlanDraft,
                **openai_parse_kwargs(
                    model=target_model,
                    max_tokens=min(26000, base_max_tokens + attempt * 5000),
                    temperature=0.3,
                    reasoning_effort="none",
                ),
            )
            usage = resp.usage
            if usage:
                total_prompt_tok += int(usage.prompt_tokens or 0)
                total_comp_tok += int(usage.completion_tokens or 0)
            parsed = resp.choices[0].message.parsed
            if parsed and parsed.days:
                break
        except Exception as exc:
            last_err = exc
            logger.warning("Workout plan parse attempt %d failed (%s): %s", attempt + 1, type(exc).__name__, exc)

    if total_prompt_tok or total_comp_tok:
        next_wallet = await db.record_token_usage(
            user_id,
            None,
            f"workout_plan [{target_model}]",
            total_prompt_tok,
            total_comp_tok,
        )
        await event_bus.publish(user_id, "tokens.updated", next_wallet.model_dump(mode="json"))

    if not parsed or not parsed.days:
        raise RuntimeError(f"Could not generate workout plan: {last_err or 'empty output'}")

    # Fast parallel direct YouTube Form Demo lookup (hard 6.5s wall-clock cap)
    unique_queries: dict[str, tuple[str, str]] = {}
    for d in parsed.days:
        for ex in d.exercises:
            raw_q = (ex.youtube_search_query or ex.name).strip()
            if not any(k in raw_q.lower() for k in ("form", "tutorial", "how to", "exercise")):
                raw_q = f"{raw_q} proper form tutorial"
            key = (ex.youtube_search_query or ex.name).strip().lower()
            if key not in unique_queries:
                unique_queries[key] = (ex.name, raw_q)

    yt_map = await resolve_youtube_batch(unique_queries, default_suffix=None, max_total_secs=6.5)

    safe_time = preferred_time if re.match(r"^\d{2}:\d{2}$", preferred_time or "") else "18:30"
    days_models: list[WorkoutDay] = []
    training_days_actual = 0

    for d_idx, d_draft in enumerate(parsed.days[:7]):
        day_date = (start_d + timedelta(days=d_idx)).isoformat()
        is_rest = bool(d_draft.is_rest_day) or len(d_draft.exercises) == 0
        if not is_rest:
            training_days_actual += 1

        ex_models: list[WorkoutExercise] = []
        for e_idx, ex_draft in enumerate(d_draft.exercises):
            q_key = (ex_draft.youtube_search_query or ex_draft.name).strip().lower()
            yt_url, yt_title = yt_map.get(q_key, ("", ""))
            n_sets = max(1, min(8, int(ex_draft.sets)))
            initial_logs = [
                WorkoutSetLog(set_number=s + 1, completed=False)
                for s in range(n_sets)
            ]
            ex_models.append(
                WorkoutExercise(
                    id=f"d{d_idx + 1}_ex{e_idx + 1}",
                    name=ex_draft.name.strip()[:120],
                    muscle_group=ex_draft.muscle_group.strip()[:60],
                    sets=n_sets,
                    reps_target=ex_draft.reps_target.strip()[:30] or "8-12",
                    rest_secs=max(20, min(300, int(ex_draft.rest_secs))),
                    target_weight_hint=(ex_draft.target_weight_hint or "").strip()[:80],
                    form_cues=[c.strip()[:160] for c in ex_draft.form_cues if c and c.strip()][:4],
                    equipment=(ex_draft.equipment or "Gym").strip()[:60],
                    youtube_url=yt_url,
                    youtube_title=yt_title,
                    set_logs=initial_logs,
                )
            )

        days_models.append(
            WorkoutDay(
                day_number=d_idx + 1,
                date_iso=day_date,
                is_rest_day=is_rest,
                focus=d_draft.focus.strip()[:120] or ("Rest & Recovery" if is_rest else f"Day {d_idx + 1}"),
                time_local=safe_time,
                duration_mins=max(10, min(120, int(d_draft.duration_mins))),
                warmup=[w.strip()[:140] for w in d_draft.warmup if w and w.strip()][:5],
                exercises=ex_models,
                cooldown=[c.strip()[:140] for c in d_draft.cooldown if c and c.strip()][:4],
                completed=False,
                calendar_event_id=None,
            )
        )

    plan = await db.create_workout_plan(
        user_id=user_id,
        title=parsed.title.strip()[:120] or "Personal Gym Split",
        summary=parsed.summary.strip()[:320],
        raw_prompt=prompt.strip(),
        goal_type=parsed.goal_type,
        days_per_week=max(1, training_days_actual),
        total_days=len(days_models),
        default_time_local=safe_time,
        start_date=start_d.isoformat(),
        experience_level=parsed.experience_level.strip()[:32] or "intermediate",
        equipment_notes=parsed.equipment_notes.strip()[:180],
        progression_rule=parsed.progression_rule.strip()[:240],
        days=days_models,
        calendar_attached=False,
        calendar_events_count=0,
        linked_diet_plan_id=linked_diet.id if linked_diet else None,
        lang=effective_lang,
    )

    # Bidirectional link if generated from a Diet Plan
    if linked_diet:
        await db.update_diet_plan(linked_diet.id, user_id, linked_workout_plan_id=plan.id)
        all_diets = await db.list_diet_plans(user_id)
        await event_bus.publish(
            user_id, "diet.updated", {"plans": [p.model_dump(mode="json") for p in all_diets]}
        )

    created_events = 0
    if attach_to_calendar:
        plan, created_events = await attach_workout_plan_to_calendar(
            user_id,
            plan,
            start_date_str=start_d.isoformat(),
            preferred_time=safe_time,
            timezone_name=tz_str,
        )
    else:
        all_plans = await db.list_workout_plans(user_id)
        await event_bus.publish(
            user_id,
            "workout.updated",
            {"plans": [p.model_dump(mode="json") for p in all_plans]},
        )

    return plan, created_events


async def attach_workout_plan_to_calendar(
    user_id: str,
    plan: WorkoutPlan,
    *,
    start_date_str: str | None = None,
    preferred_time: str | None = None,
    timezone_name: str | None = None,
) -> tuple[WorkoutPlan, int]:
    """Attach every training day to the user's Agentic Calendar with warm-up, sets, form cues & YouTube links."""
    cal_prefs = await db.get_or_create_calendar_prefs(user_id)
    tz_str = timezone_name or cal_prefs.timezone or "Asia/Tbilisi"
    tz = _safe_tz(tz_str)
    reminders = cal_prefs.default_reminders or [60, 0]

    old_ids = [d.calendar_event_id for d in plan.days if d.calendar_event_id]
    if old_ids:
        await db.delete_calendar_events_by_ids(user_id, old_ids)

    base_str = start_date_str or plan.start_date
    try:
        base_d = date.fromisoformat(base_str)
    except Exception:
        base_d = datetime.now(tz).date()

    use_time = preferred_time or plan.default_time_local or "18:30"
    try:
        hh, mm = [int(x) for x in use_time.split(":")]
    except Exception:
        hh, mm = 18, 30

    created_count = 0
    updated_days: list[WorkoutDay] = []
    for d_idx, day in enumerate(plan.days):
        cur_date = base_d + timedelta(days=d_idx)
        if day.is_rest_day:
            updated_days.append(
                day.model_copy(
                    update={"date_iso": cur_date.isoformat(), "calendar_event_id": None}
                )
            )
            continue

        local_start = datetime(
            cur_date.year, cur_date.month, cur_date.day, hh, mm, tzinfo=tz
        )
        starts_utc = local_start.astimezone(timezone.utc)
        ends_utc = starts_utc + timedelta(minutes=max(30, min(120, day.duration_mins)))
        ev_title = f"🏋️ {day.focus}"[:140]
        ev_notes = _format_workout_calendar_notes(day, plan)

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
        updated_days.append(
            day.model_copy(
                update={
                    "date_iso": cur_date.isoformat(),
                    "time_local": use_time,
                    "calendar_event_id": ev.id,
                }
            )
        )

    updated_plan = await db.update_workout_plan(
        plan.id,
        user_id,
        start_date=base_d.isoformat(),
        default_time_local=use_time,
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
    all_plans = await db.list_workout_plans(user_id)
    await event_bus.publish(
        user_id,
        "workout.updated",
        {"plans": [p.model_dump(mode="json") for p in all_plans]},
    )
    return updated_plan, created_count


async def detach_workout_plan_from_calendar(user_id: str, plan: WorkoutPlan) -> WorkoutPlan:
    old_ids = [d.calendar_event_id for d in plan.days if d.calendar_event_id]
    if old_ids:
        await db.delete_calendar_events_by_ids(user_id, old_ids)

    cleared = [d.model_copy(update={"calendar_event_id": None}) for d in plan.days]
    updated = await db.update_workout_plan(
        plan.id,
        user_id,
        days=cleared,
        calendar_attached=False,
        calendar_events_count=0,
    )
    assert updated is not None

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
    all_plans = await db.list_workout_plans(user_id)
    await event_bus.publish(
        user_id,
        "workout.updated",
        {"plans": [p.model_dump(mode="json") for p in all_plans]},
    )
    return updated


async def log_workout_set(
    user_id: str,
    plan: WorkoutPlan,
    *,
    day_number: int,
    exercise_id: str,
    set_number: int,
    weight_kg: float | None,
    reps: int | None,
    completed: bool,
) -> WorkoutPlan:
    now_iso = datetime.now(timezone.utc).isoformat()
    next_days: list[WorkoutDay] = []
    for d in plan.days:
        if d.day_number != day_number:
            next_days.append(d)
            continue
        next_exs: list[WorkoutExercise] = []
        for ex in d.exercises:
            if ex.id != exercise_id:
                next_exs.append(ex)
                continue
            logs = list(ex.set_logs)
            # Ensure set_number slot exists
            while len(logs) < max(ex.sets, set_number):
                logs.append(WorkoutSetLog(set_number=len(logs) + 1, completed=False))
            updated_logs = [
                s.model_copy(
                    update={
                        "weight_kg": weight_kg if weight_kg is not None else s.weight_kg,
                        "reps": reps if reps is not None else s.reps,
                        "completed": completed,
                        "logged_at": now_iso if completed else s.logged_at,
                    }
                )
                if s.set_number == set_number
                else s
                for s in logs
            ]
            next_exs.append(ex.model_copy(update={"set_logs": updated_logs}))
        all_done = bool(next_exs) and all(
            all(s.completed for s in ex.set_logs) for ex in next_exs if ex.set_logs
        )
        next_days.append(d.model_copy(update={"exercises": next_exs, "completed": all_done}))

    updated = await db.update_workout_plan(plan.id, user_id, days=next_days)
    assert updated is not None
    all_plans = await db.list_workout_plans(user_id)
    await event_bus.publish(
        user_id, "workout.updated", {"plans": [p.model_dump(mode="json") for p in all_plans]}
    )
    return updated


async def coach_adjust_workout(
    user_id: str,
    plan: WorkoutPlan,
    *,
    day_number: int,
    instruction: str,
    exercise_id: str | None = None,
    lang: str = "en",
) -> tuple[WorkoutPlan, str, str | None, int]:
    """Live mid-workout Voice/Text Coach: swaps exercises with fresh YouTube demos OR logs spoken sets."""
    target_day = next((d for d in plan.days if d.day_number == day_number), None)
    if not target_day:
        raise ValueError("Workout day not found")

    settings = get_settings()
    effective_lang = "ka" if (_GEORGIAN_RE.search(instruction) or lang == "ka") else "en"
    lang_rule = (
        "Write `agent_reply` and any replacement exercise fields in natural Georgian (ქართული). Keep `youtube_search_query` in English."
        if effective_lang == "ka"
        else "Write `agent_reply` and any replacement exercise fields in concise, energetic English."
    )

    ex_listing = "\n".join(
        f"- id={ex.id} | {ex.name} ({ex.muscle_group}, {ex.sets}x{ex.reps_target}, equipment={ex.equipment})"
        for ex in target_day.exercises
    )

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    coach_model = await db.get_user_model_for_task(user_id, "primary")
    resp = await client.beta.chat.completions.parse(
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an elite live Gym Coach talking to the user mid-workout.\n"
                    "- If they say a machine is taken, equipment is unavailable, or something hurts -> set `action='swap_exercise'`, "
                    "pick the matching `target_exercise_id`, and provide a biomechanically safe `replacement_exercise` targeting the same muscle group.\n"
                    "- If they report a completed set (e.g. 'just did 80kg for 8 reps on bench press') -> set `action='log_set'`, "
                    "set `target_exercise_id`, `logged_weight_kg`, and `logged_reps`.\n"
                    "- Otherwise set `action='advice_only'` and give crisp coaching advice.\n"
                    f"- {lang_rule}"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"TODAY'S SESSION: Day {target_day.day_number} — {target_day.focus}\n"
                    f"EXERCISES:\n{ex_listing}\n"
                    + (f"FOCUSED EXERCISE ID: {exercise_id}\n" if exercise_id else "")
                    + f"\nUSER SAID: {instruction.strip()}"
                ),
            },
        ],
        response_format=_CoachSwapDraft,
        **openai_parse_kwargs(model=coach_model, max_tokens=1600, temperature=0.2, reasoning_effort="low"),
    )
    parsed = resp.choices[0].message.parsed
    usage = resp.usage
    if usage and (usage.prompt_tokens or usage.completion_tokens):
        next_wallet = await db.record_token_usage(
            user_id,
            None,
            f"workout_coach [{coach_model}]",
            int(usage.prompt_tokens or 0),
            int(usage.completion_tokens or 0),
        )
        await event_bus.publish(user_id, "tokens.updated", next_wallet.model_dump(mode="json"))

    if not parsed:
        return plan, "Got it — stay strong on your next set!", None, 0

    swapped_name: str | None = None
    logged_count = 0
    updated_plan = plan

    if parsed.action == "swap_exercise" and parsed.replacement_exercise:
        rep = parsed.replacement_exercise
        tid = parsed.target_exercise_id or exercise_id or (target_day.exercises[0].id if target_day.exercises else None)
        if tid:
            yt_url, yt_title = await _find_exercise_youtube(
                rep.name, rep.youtube_search_query or rep.name, asyncio.Semaphore(2)
            )
            n_sets = max(1, min(8, int(rep.sets)))
            new_ex = WorkoutExercise(
                id=tid,
                name=rep.name.strip()[:120],
                muscle_group=rep.muscle_group.strip()[:60],
                sets=n_sets,
                reps_target=rep.reps_target.strip()[:30] or "8-12",
                rest_secs=max(20, min(300, int(rep.rest_secs))),
                target_weight_hint=(rep.target_weight_hint or "").strip()[:80],
                form_cues=[c.strip()[:160] for c in rep.form_cues if c and c.strip()][:4],
                equipment=(rep.equipment or "Gym").strip()[:60],
                youtube_url=yt_url,
                youtube_title=yt_title,
                set_logs=[WorkoutSetLog(set_number=s + 1, completed=False) for s in range(n_sets)],
            )
            next_days = [
                d.model_copy(
                    update={"exercises": [new_ex if ex.id == tid else ex for ex in d.exercises]}
                )
                if d.day_number == day_number
                else d
                for d in plan.days
            ]
            saved = await db.update_workout_plan(plan.id, user_id, days=next_days)
            if saved:
                updated_plan = saved
                swapped_name = new_ex.name

    elif parsed.action == "log_set":
        tid = parsed.target_exercise_id or exercise_id
        if tid:
            ex_obj = next((e for e in target_day.exercises if e.id == tid), None)
            if ex_obj:
                next_unlogged = next((s.set_number for s in ex_obj.set_logs if not s.completed), len(ex_obj.set_logs) + 1)
                updated_plan = await log_workout_set(
                    user_id,
                    plan,
                    day_number=day_number,
                    exercise_id=tid,
                    set_number=next_unlogged,
                    weight_kg=parsed.logged_weight_kg,
                    reps=parsed.logged_reps,
                    completed=True,
                )
                logged_count = 1

    all_plans = await db.list_workout_plans(user_id)
    await event_bus.publish(
        user_id, "workout.updated", {"plans": [p.model_dump(mode="json") for p in all_plans]}
    )
    return updated_plan, parsed.agent_reply.strip(), swapped_name, logged_count


async def generate_matching_diet_for_workout(
    user_id: str,
    workout_plan: WorkoutPlan,
    *,
    timezone_name: str | None = None,
) -> tuple[DietPlan, int]:
    """Diet ↔ Gym Brain Sync: build a nutrition plan aligned to training days, gym hours & rest days!"""
    training_schedule = ", ".join(
        f"Day {d.day_number} ({d.date_iso}) {d.focus} at {d.time_local}"
        for d in workout_plan.days
        if not d.is_rest_day
    )
    rest_days = ", ".join(
        f"Day {d.day_number} ({d.date_iso})"
        for d in workout_plan.days
        if d.is_rest_day
    )
    n_days = max(1, min(7, workout_plan.total_days))
    diet_prompt = (
        f"Create a matching {n_days}-day nutrition & meal plan synced directly to my workout program: "
        f"'{workout_plan.title}' (goal: {workout_plan.goal_type}).\n"
        f"Training sessions: {training_schedule or 'Daily training'}.\n"
        + (f"Rest days: {rest_days}.\n" if rest_days else "")
        + f"On training days, schedule an energizing pre-workout snack ~60 min before {workout_plan.default_time_local} "
        f"and a high-protein recovery meal right after training. Keep rest days slightly lighter on carbs while maintaining high protein."
    )
    diet_plan, events_created = await generate_diet_plan(
        user_id,
        prompt=diet_prompt,
        days_count=n_days,
        start_date_str=workout_plan.start_date,
        attach_to_calendar=True,
        timezone_name=timezone_name,
        lang=workout_plan.lang,
    )
    await db.update_workout_plan(workout_plan.id, user_id, linked_diet_plan_id=diet_plan.id)
    updated_diet = await db.update_diet_plan(diet_plan.id, user_id, linked_workout_plan_id=workout_plan.id)
    all_w = await db.list_workout_plans(user_id)
    await event_bus.publish(user_id, "workout.updated", {"plans": [p.model_dump(mode="json") for p in all_w]})
    all_d = await db.list_diet_plans(user_id)
    await event_bus.publish(user_id, "diet.updated", {"plans": [p.model_dump(mode="json") for p in all_d]})
    return (updated_diet or diet_plan), events_created


async def analyze_gym_equipment_snap(
    user_id: str,
    image_bytes: bytes,
    *,
    mime_type: str = "image/jpeg",
    mode: Literal["explain", "build_workout"] = "explain",
    instruction: str = "",
    attach_to_calendar: bool = True,
    timezone_name: str | None = None,
    lang: str = "en",
) -> SnapEquipmentResponse:
    """Snap a photo of home dumbbells/gear or an unfamiliar gym machine -> GPT-6-Luna Vision explains it or builds a custom workout."""
    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OpenAI API key not configured.")

    safe_mime = mime_type if mime_type.startswith("image/") else "image/jpeg"
    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{safe_mime};base64,{b64}"

    effective_lang = "ka" if (_GEORGIAN_RE.search(instruction) or lang == "ka") else "en"
    lang_rule = (
        "Write `agent_reply` and `machine_guide_markdown` in natural Georgian (ქართული)."
        if effective_lang == "ka"
        else "Write `agent_reply` and `machine_guide_markdown` in crisp, clear English."
    )

    vision_model = await db.get_user_model_for_task(user_id, "primary")
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    resp = await client.beta.chat.completions.parse(
        messages=[
            {
                "role": "system",
                "content": (
                    "You are `do.`'s Vision Gym Coach.\n"
                    "Identify EVERY gym machine or home workout equipment visible in this photo.\n"
                    "- Write a crystal-clear, safe Markdown guide (`machine_guide_markdown`) with setup adjustments, "
                    "target muscles, form steps, and common mistakes.\n"
                    "- Also write `workout_prompt` describing a great 3-day workout using ONLY the equipment visible.\n"
                    f"- {lang_rule}"
                ),
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": f"Mode: {mode}." + (f" User note: {instruction.strip()}" if instruction.strip() else ""),
                    },
                    {"type": "image_url", "image_url": {"url": data_url, "detail": "auto"}},
                ],
            },
        ],
        response_format=_EquipmentVisionDraft,
        **openai_parse_kwargs(model=vision_model, max_tokens=2000, temperature=0.2, reasoning_effort="low"),
    )
    parsed = resp.choices[0].message.parsed
    usage = resp.usage
    if usage and (usage.prompt_tokens or usage.completion_tokens):
        next_wallet = await db.record_token_usage(
            user_id,
            None,
            f"workout_vision [{vision_model}]",
            int(usage.prompt_tokens or 0),
            int(usage.completion_tokens or 0),
        )
        await event_bus.publish(user_id, "tokens.updated", next_wallet.model_dump(mode="json"))

    if not parsed:
        raise RuntimeError("Could not identify equipment from photo.")

    created_plan: WorkoutPlan | None = None
    cal_created = 0
    if mode == "build_workout":
        eq_list = ", ".join(parsed.equipment_detected) or "equipment shown in photo"
        full_prompt = (
            f"{parsed.workout_prompt}\nEquipment strictly limited to: {eq_list}."
            + (f"\nUser goal: {instruction.strip()}" if instruction.strip() else "")
        )
        created_plan, cal_created = await generate_workout_plan(
            user_id,
            prompt=full_prompt,
            days_count=3,
            attach_to_calendar=attach_to_calendar,
            timezone_name=timezone_name,
            lang=effective_lang,
        )

    return SnapEquipmentResponse(
        mode=mode,
        equipment_detected=parsed.equipment_detected[:10],
        agent_reply=parsed.agent_reply.strip(),
        machine_guide_markdown=parsed.machine_guide_markdown.strip(),
        created_plan=created_plan,
        calendar_events_created=cal_created,
    )
