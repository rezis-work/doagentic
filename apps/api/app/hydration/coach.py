from __future__ import annotations

import logging
import re
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo

from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.auth.rate_limit_cache import guard_cache
from app.config import get_settings
from app.db.postgres import db
from app.events.bus import event_bus
from app.llm import openai_parse_kwargs
from app.push.webpush import push_service
from app.schemas.models import (
    HydrationDayLog,
    HydrationPlan,
    HydrationSlot,
    HydrationSnapshotResponse,
    HydrationSpan,
)

logger = logging.getLogger("do-agentic.hydration")

_GEORGIAN_RE = re.compile(r"[\u10A0-\u10FF]")
_YEAR_HINT_RE = re.compile(
    r"(whole\s+year|full\s+year|1\s+year|one\s+year|all\s+year|365|12\s+months?|მთელ\w*\s*წე?ლ|ერთ\w*\s*წე?ლ|1\s*წე?ლ|წლიურ|მთელი\s*წლ)",
    re.I,
)
_EXTEND_MONTH_RE = re.compile(r"(extend|next\s+month|another\s+month|\+1\s*month|გააგრძელ|შემდეგ\s*თვ|კიდევ\s*ერთი\s*თვ)", re.I)
_PAUSE_RE = re.compile(r"(pause|mute|stop|disable|turn\s+off|გამორთ|შეაჩერ|გააჩერ).*(remind|alert|push|notif|water|შეხსენ|წყალ)", re.I)
_RESUME_RE = re.compile(r"(resume|unmute|enable|turn\s+on|start|ჩართ|განაახლ).*(remind|alert|push|notif|water|შეხსენ|წყალ)", re.I)


def _safe_tz(tz_name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or "Asia/Tbilisi")
    except Exception:
        return ZoneInfo("Asia/Tbilisi")


def _today_iso(tz_name: str | None) -> str:
    return datetime.now(_safe_tz(tz_name)).date().isoformat()


def _compute_streak(recent_logs: list[HydrationDayLog], today_iso: str) -> int:
    by_date = {l.date_iso: l for l in recent_logs}
    d = date.fromisoformat(today_iso)
    streak = 0
    # Allow streak to count from today (if >=80% met) or yesterday if today is still in progress
    today_log = by_date.get(today_iso)
    if today_log and today_log.target_ml > 0 and today_log.total_ml >= int(today_log.target_ml * 0.8):
        streak += 1
        d -= timedelta(days=1)
    else:
        d -= timedelta(days=1)
    for _ in range(60):
        lg = by_date.get(d.isoformat())
        if lg and lg.target_ml > 0 and lg.total_ml >= int(lg.target_ml * 0.8):
            streak += 1
            d -= timedelta(days=1)
        else:
            break
    return streak


async def build_hydration_snapshot(user_id: str) -> HydrationSnapshotResponse:
    plan = await db.get_hydration_plan(user_id)
    tz_name = plan.timezone if plan else (await db.get_or_create_calendar_prefs(user_id)).timezone
    today = _today_iso(tz_name)
    target_ml = plan.daily_target_ml if plan else 2500
    today_log = await db.get_hydration_day_log(user_id, today, default_target_ml=target_ml)
    recent = await db.list_recent_hydration_logs(user_id, days=14)
    # Build last 7 days ordered oldest -> newest for clean chart rendering
    by_d = {r.date_iso: r for r in recent}
    today_d = date.fromisoformat(today)
    seven_days: list[HydrationDayLog] = []
    for offset in range(6, -1, -1):
        di = (today_d - timedelta(days=offset)).isoformat()
        if di in by_d:
            seven_days.append(by_d[di])
        else:
            seven_days.append(
                HydrationDayLog(date_iso=di, total_ml=0, target_ml=target_ml, completed_slot_ids=[], extra_ml=0)
            )
    streak = _compute_streak(recent, today)
    return HydrationSnapshotResponse(
        plan=plan,
        today_log=today_log,
        recent_logs=seven_days,
        streak_days=streak,
    )


async def _publish_hydration(user_id: str) -> HydrationSnapshotResponse:
    snap = await build_hydration_snapshot(user_id)
    await event_bus.publish(user_id, "hydration.updated", snap.model_dump(mode="json"))
    return snap


# ---------- Structured LLM Schemas ----------


class _HydrationSlotDraft(BaseModel):
    time_local: str = Field(description="24-hour local time HH:MM e.g. 08:00, 10:30, 13:00")
    amount_ml: int = Field(ge=100, le=900, description="Milliliters for this glass/bottle e.g. 300, 350, 400")
    label: str = Field(description="Short inspiring slot label in user's language e.g. 'Wake-Up Kickstart'")
    tip: str = Field(default="", description="Short 1-line practical hydration tip")


class _HydrationPlanDraft(BaseModel):
    title: str = Field(description="Motivating hydration plan title (3-7 words)")
    summary: str = Field(description="1-2 sentence personalized overview")
    weight_kg: float | None = Field(default=None, description="Extracted user weight in kg if mentioned")
    height_cm: float | None = Field(default=None, description="Extracted user height in cm if mentioned")
    age: int | None = Field(default=None, description="Extracted user age if mentioned")
    activity_level: str = Field(default="moderate", description="sedentary | light | moderate | active | athlete")
    health_conditions: str = Field(default="", description="Concise summary of any health conditions mentioned")
    wake_time: str = Field(default="07:30", description="Wake-up time HH:MM")
    sleep_time: str = Field(default="23:00", description="Bedtime HH:MM")
    daily_target_ml: int = Field(
        ge=1200,
        le=5000,
        description="Total daily water target in milliliters (e.g. 2700 for 2.7L)",
    )
    calculation_rationale: str = Field(
        description="Clear 2-3 sentence explanation of how weight, height, age, activity & conditions determined this exact liter target"
    )
    medical_safety_note: str = Field(
        description="Responsible safety note; if kidney, heart, fluid-restriction, or pregnancy/medication conditions are mentioned, clearly advise confirming target with a physician"
    )
    slots: list[_HydrationSlotDraft] = Field(
        description="6 to 10 chronological drinking times between wake_time and ~75min before sleep_time whose amount_ml sum cleanly to daily_target_ml"
    )


class _HydrationAdjustDraft(BaseModel):
    action: Literal["adjust_plan", "log_extra", "advice_only"]
    daily_target_ml: int | None = Field(default=None, ge=1200, le=5000)
    slots: list[_HydrationSlotDraft] | None = None
    extra_ml_today: int | None = Field(default=None, ge=-1500, le=2500)
    agent_reply: str = Field(description="Warm 1-2 sentence reply in user's language")


# ---------- Calendar Sync (Every Cup Hour + 10m-Before & Exact-Time Alerts!) ----------

HYDRATION_CUP_REMINDERS = [10, 0]  # 10 min before each cup + exact cup time


def _parse_hhmm(raw: str, default_h: int = 8, default_m: int = 0) -> tuple[int, int]:
    try:
        parts = raw.strip().split(":")
        return max(0, min(23, int(parts[0]))), max(0, min(59, int(parts[1])))
    except Exception:
        return default_h, default_m


def _format_cup_calendar_notes(plan: HydrationPlan, slot: HydrationSlot, cup_index: int) -> str:
    is_ka = plan.lang == "ka"
    total_cups = len(plan.slots)
    lines: list[str] = [
        (
            f"💧 ჭიქა {cup_index}/{total_cups} · {slot.amount_ml} მლ ({slot.time_local})"
            if is_ka
            else f"💧 Cup {cup_index}/{total_cups} · {slot.amount_ml} ml ({slot.time_local})"
        ),
        (
            f"🎯 დღიური მიზანი: {plan.daily_target_liters:.2f} ლ ({plan.daily_target_ml:,} მლ)"
            if is_ka
            else f"🎯 Daily Target: {plan.daily_target_liters:.2f} L ({plan.daily_target_ml:,} ml)"
        ),
    ]
    if slot.tip:
        lines.append(f"💡 {slot.tip}")
    if plan.medical_safety_note:
        lines.append(f"🩺 {plan.medical_safety_note}")
    lines.append(
        f"📅 გეგმა: {plan.start_date} → {plan.active_until} ({'მთელი წელი' if plan.schedule_span == 'year' else '1 თვე'})"
        if is_ka
        else f"📅 Schedule: {plan.start_date} → {plan.active_until} ({'Full Year (365d)' if plan.schedule_span == 'year' else '1 Month'})"
    )
    return "\n".join(lines)


async def detach_hydration_from_calendar(user_id: str, plan: HydrationPlan) -> None:
    if not plan.calendar_event_ids:
        return
    try:
        await db.delete_calendar_events_bulk(user_id, plan.calendar_event_ids)
    except Exception:
        logger.exception("Bulk detach hydration calendar events failed for user %s", user_id)


async def attach_hydration_window_to_calendar(
    user_id: str,
    plan: HydrationPlan,
    *,
    window_start: date,
    window_days: int = 30,
    replace_existing: bool = True,
) -> tuple[HydrationPlan, int]:
    """
    Create an individual Calendar event for EVERY scheduled water cup/hour across `window_days`
    (30 days per batch; Full Year plans auto-roll forward in the background) so every cup appears
    at its exact hour and triggers reminders 10 minutes BEFORE each cup + at cup time!
    """
    if replace_existing and plan.calendar_event_ids:
        await detach_hydration_from_calendar(user_id, plan)
        existing_ids: list[str] = []
    else:
        existing_ids = list(plan.calendar_event_ids)

    tz = _safe_tz(plan.timezone)
    is_ka = plan.lang == "ka"
    reminders = list(HYDRATION_CUP_REMINDERS) if plan.push_reminders_enabled else []

    end_bound = date.fromisoformat(plan.active_until)
    days_to_create = max(1, min(31, int(window_days)))

    bulk_items: list[dict[str, Any]] = []
    for offset in range(days_to_create):
        d = window_start + timedelta(days=offset)
        if d > end_bound:
            break
        for idx, slot in enumerate(plan.slots, start=1):
            hh, mm = _parse_hhmm(slot.time_local, 8 + idx, 0)
            starts_local = datetime.combine(d, dt_time(hh, mm), tzinfo=tz)
            ends_local = starts_local + timedelta(minutes=15)
            title = (
                f"💧 {slot.amount_ml} მლ · {slot.label}"
                if is_ka
                else f"💧 {slot.amount_ml} ml · {slot.label}"
            )
            bulk_items.append(
                {
                    "title": title,
                    "notes": _format_cup_calendar_notes(plan, slot, idx),
                    "location": "",
                    "starts_at": starts_local.astimezone(timezone.utc),
                    "ends_at": ends_local.astimezone(timezone.utc),
                    "all_day": False,
                    "source": "agent",
                    "remind_before_mins": reminders,
                }
            )

    new_ids = await db.create_calendar_events_bulk(user_id, bulk_items)
    all_ids = existing_ids + new_ids
    updated = await db.update_hydration_plan_fields(
        user_id,
        calendar_attached=True,
        calendar_events_count=len(all_ids),
        calendar_event_ids=all_ids,
    )
    assert updated is not None

    cal_prefs = await db.get_or_create_calendar_prefs(user_id)
    all_events = await db.list_calendar_events(user_id)
    await event_bus.publish(
        user_id,
        "calendar.updated",
        {"events": [e.model_dump(mode="json") for e in all_events], "prefs": cal_prefs.model_dump(mode="json")},
    )
    return updated, len(new_ids)


async def sync_hydration_reminders_toggle(user_id: str, enabled: bool) -> HydrationSnapshotResponse:
    plan = await db.get_hydration_plan(user_id)
    if not plan:
        raise ValueError("No hydration plan found")
    updated = await db.update_hydration_plan_fields(user_id, push_reminders_enabled=enabled)
    if updated and updated.calendar_event_ids:
        await db.set_calendar_events_reminders_bulk(
            user_id,
            updated.calendar_event_ids,
            list(HYDRATION_CUP_REMINDERS) if enabled else [],
        )
        cal_prefs = await db.get_or_create_calendar_prefs(user_id)
        all_events = await db.list_calendar_events(user_id)
        await event_bus.publish(
            user_id,
            "calendar.updated",
            {"events": [e.model_dump(mode="json") for e in all_events], "prefs": cal_prefs.model_dump(mode="json")},
        )
    return await _publish_hydration(user_id)


async def resync_hydration_calendar(user_id: str, *, lang: str = "en") -> tuple[HydrationPlan, int, str]:
    """Re-sync an existing hydration plan so every cup hour is in Calendar with 10m-before alerts."""
    plan = await db.get_hydration_plan(user_id)
    if not plan:
        raise ValueError("Create your hydration plan first.")
    today_d = date.fromisoformat(_today_iso(plan.timezone))
    updated, created = await attach_hydration_window_to_calendar(
        user_id,
        plan,
        window_start=today_d,
        window_days=30,
        replace_existing=True,
    )
    await _publish_hydration(user_id)
    is_ka = lang == "ka" or updated.lang == "ka"
    reply = (
        f"📅 კალენდარში სინქრონიზდა {created} ჭიქის საათი ({len(updated.slots)} ჭიქა/დღე · შეხსენება თითოეულამდე 10 წთ ადრე)!"
        if is_ka
        else f"📅 Synced {created} individual cup events to Calendar ({len(updated.slots)} cups/day · reminds 10m before each cup)!"
    )
    return updated, created, reply


# ---------- Generate & Extend Hydration Plan ----------


async def generate_hydration_plan(
    user_id: str,
    *,
    prompt: str = "",
    weight_kg: float | None = None,
    height_cm: float | None = None,
    age: int | None = None,
    activity_level: str | None = None,
    health_conditions: str | None = None,
    wake_time: str | None = None,
    sleep_time: str | None = None,
    schedule_span: HydrationSpan = "month",
    attach_to_calendar: bool = True,
    timezone_name: str | None = None,
    lang: str = "en",
) -> tuple[HydrationPlan, int, str]:
    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OpenAI API key is not configured.")

    cal_prefs = await db.get_or_create_calendar_prefs(user_id)
    tz_str = timezone_name or cal_prefs.timezone or "Asia/Tbilisi"
    now_local = datetime.now(_safe_tz(tz_str))
    start_d = now_local.date()

    effective_span: HydrationSpan = (
        "year" if (schedule_span == "year" or _YEAR_HINT_RE.search(prompt or "")) else "month"
    )
    span_days = 365 if effective_span == "year" else 30
    active_until_d = start_d + timedelta(days=span_days - 1)

    effective_lang: Literal["en", "ka"] = (
        "ka" if (_GEORGIAN_RE.search(prompt or "") or _GEORGIAN_RE.search(health_conditions or "") or lang == "ka") else "en"
    )

    # Check if user has an active workout plan to personalize workout hydration!
    workouts = await db.list_workout_plans(user_id, limit=1)
    workout_hint = ""
    if workouts:
        wp = workouts[0]
        workout_hint = (
            f"LINKED GYM WORKOUT PLAN: {wp.title} ({wp.days_per_week} days/week, typical gym time {wp.default_time_local}). "
            "Factor this into hydration timing (extra pre- and post-workout fluid)."
        )

    structured_facts = []
    if weight_kg is not None:
        structured_facts.append(f"Weight: {weight_kg} kg")
    if height_cm is not None:
        structured_facts.append(f"Height: {height_cm} cm")
    if age is not None:
        structured_facts.append(f"Age: {age}")
    if activity_level:
        structured_facts.append(f"Activity level: {activity_level}")
    if health_conditions:
        structured_facts.append(f"Health conditions / notes: {health_conditions}")
    if wake_time:
        structured_facts.append(f"Wake-up time: {wake_time}")
    if sleep_time:
        structured_facts.append(f"Sleep time: {sleep_time}")

    lang_rule = (
        "Write `title`, `summary`, `calculation_rationale`, `medical_safety_note`, and every slot's `label` & `tip` in warm, clear Georgian (ქართული)."
        if effective_lang == "ka"
        else "Write `title`, `summary`, `calculation_rationale`, `medical_safety_note`, and every slot's `label` & `tip` in crisp, warm English."
    )

    system_prompt = (
        "You are `do.`'s Personal Hydration & Health Coach.\n"
        "Calculate a realistic, evidence-based daily water intake target (ml & liters) and build a practical daily glass-by-glass drinking schedule.\n"
        "Guidelines:\n"
        "- Baseline formula: ~30–35 ml per kg of body weight (adjusted for height/BMI, age, activity/workouts, climate, caffeine, and health conditions).\n"
        "- HEALTH SAFETY: If the user mentions kidney disease (CKD), heart failure, edema, hyponatremia, fluid restriction, pregnancy, breastfeeding, diabetes, or diuretics, "
        "be conservative and explicitly advise confirming the daily liter limit with their doctor inside `medical_safety_note`.\n"
        "- Schedule 6 to 9 evenly spaced drinking slots starting shortly after wake-up and finishing at least 60-90 minutes before bedtime so sleep isn't disrupted.\n"
        "- Make the sum of all slot `amount_ml` values EQUAL `daily_target_ml` (round slots cleanly to multiples of 50 ml, e.g. 250, 300, 350, 400).\n"
        f"- {lang_rule}"
    )

    user_msg = (
        "USER BIOMETRICS & HEALTH PROFILE:\n"
        + ("\n".join(f"- {f}" for f in structured_facts) if structured_facts else "- (Extract details from prompt below)")
        + (f"\n- {workout_hint}" if workout_hint else "")
        + f"\n\nUSER DESCRIPTION:\n{(prompt or 'Create a balanced daily hydration schedule for an average adult.').strip()}"
    )

    target_model = await db.get_user_model_for_task(user_id, "primary")
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    resp = await client.beta.chat.completions.parse(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_msg},
        ],
        response_format=_HydrationPlanDraft,
        **openai_parse_kwargs(model=target_model, max_tokens=2000, temperature=0.25, reasoning_effort="low"),
    )
    parsed = resp.choices[0].message.parsed
    usage = resp.usage
    if usage and (usage.prompt_tokens or usage.completion_tokens):
        next_wallet = await db.record_token_usage(
            user_id,
            None,
            f"hydration_plan [{target_model}]",
            int(usage.prompt_tokens or 0),
            int(usage.completion_tokens or 0),
        )
        await event_bus.publish(user_id, "tokens.updated", next_wallet.model_dump(mode="json"))

    if not parsed or not parsed.slots:
        raise RuntimeError("Could not build hydration schedule.")

    # Clean & sort slots chronologically, ensuring exact sum matches daily_target_ml
    clean_slots: list[HydrationSlot] = []
    for idx, s in enumerate(parsed.slots[:12]):
        tm = s.time_local.strip()
        if not re.match(r"^\d{2}:\d{2}$", tm):
            tm = f"{min(21, 8 + idx * 2):02d}:00"
        clean_slots.append(
            HydrationSlot(
                id=f"slot_{idx + 1}",
                time_local=tm,
                amount_ml=max(100, min(900, int(s.amount_ml))),
                label=s.label.strip()[:70],
                tip=(s.tip or "").strip()[:160],
            )
        )
    clean_slots.sort(key=lambda x: x.time_local)
    for i, sl in enumerate(clean_slots):
        sl.id = f"slot_{i + 1}"
    sum_ml = sum(s.amount_ml for s in clean_slots)
    final_target_ml = sum_ml if sum_ml >= 1000 else int(parsed.daily_target_ml)

    # Detach old hydration calendar events if user had a previous plan
    old_plan = await db.get_hydration_plan(user_id)
    if old_plan and old_plan.calendar_event_ids:
        await detach_hydration_from_calendar(user_id, old_plan)

    plan = await db.upsert_hydration_plan(
        user_id,
        title=parsed.title.strip(),
        summary=parsed.summary.strip(),
        raw_profile_prompt=prompt.strip(),
        weight_kg=weight_kg if weight_kg is not None else parsed.weight_kg,
        height_cm=height_cm if height_cm is not None else parsed.height_cm,
        age=age if age is not None else parsed.age,
        activity_level=(activity_level or parsed.activity_level or "moderate").strip(),
        health_conditions=(health_conditions or parsed.health_conditions or "").strip(),
        wake_time=wake_time or parsed.wake_time or "07:30",
        sleep_time=sleep_time or parsed.sleep_time or "23:00",
        daily_target_ml=final_target_ml,
        calculation_rationale=parsed.calculation_rationale.strip(),
        medical_safety_note=parsed.medical_safety_note.strip(),
        slots=clean_slots,
        schedule_span=effective_span,
        start_date=start_d.isoformat(),
        active_until=active_until_d.isoformat(),
        timezone_name=tz_str,
        push_reminders_enabled=True,
        calendar_attached=False,
        calendar_events_count=0,
        calendar_event_ids=[],
        lang=effective_lang,
    )

    cal_created = 0
    if attach_to_calendar:
        plan, cal_created = await attach_hydration_window_to_calendar(
            user_id,
            plan,
            window_start=start_d,
            window_days=30,
            replace_existing=True,
        )

    await _publish_hydration(user_id)
    liters = plan.daily_target_liters
    if effective_lang == "ka":
        span_txt = "მთელი წლისთვის (365 დღე)" if effective_span == "year" else "1 თვით (30 დღე)"
        reply = (
            f"💧 შენი დღიური მიზანია {liters:.2f} ლ ({final_target_ml:,} მლ · {len(plan.slots)} მიღება). "
            f"დაგეგმილია {span_txt} ({plan.start_date} → {plan.active_until}) push შეხსენებებით!"
        )
    else:
        span_txt = "a full year (365 days)" if effective_span == "year" else "1 month (30 days)"
        reply = (
            f"💧 Your daily target is {liters:.2f} L ({final_target_ml:,} ml across {len(plan.slots)} glasses). "
            f"Scheduled for {span_txt} ({plan.start_date} → {plan.active_until}) with exact-time push reminders!"
        )
    return plan, cal_created, reply


async def extend_hydration_plan(
    user_id: str,
    *,
    mode: HydrationSpan = "month",
    attach_to_calendar: bool = True,
    lang: str = "en",
) -> tuple[HydrationPlan, int, str]:
    plan = await db.get_hydration_plan(user_id)
    if not plan:
        raise ValueError("Create your hydration plan first before extending.")

    today_d = date.fromisoformat(_today_iso(plan.timezone))
    current_until = date.fromisoformat(plan.active_until)
    base_d = max(current_until, today_d)

    if mode == "year":
        new_until = today_d + timedelta(days=364)
        if new_until <= current_until:
            new_until = current_until + timedelta(days=365)
        new_span: HydrationSpan = "year"
        window_start = today_d
    else:
        new_until = base_d + timedelta(days=30)
        new_span = plan.schedule_span
        window_start = current_until + timedelta(days=1) if current_until >= today_d else today_d

    updated = await db.update_hydration_plan_fields(
        user_id,
        schedule_span=new_span,
        active_until=new_until.isoformat(),
        push_reminders_enabled=True,
    )
    assert updated is not None

    cal_created = 0
    if attach_to_calendar:
        updated, cal_created = await attach_hydration_window_to_calendar(
            user_id,
            updated,
            window_start=window_start,
            window_days=30,
            replace_existing=(mode == "year"),
        )

    await _publish_hydration(user_id)
    is_ka = lang == "ka" or updated.lang == "ka"
    if mode == "year":
        reply = (
            f"🗓️ წყლის გეგმა და შეხსენებები გადართულია მთელ წელზე ({updated.start_date} → {updated.active_until}) — კალენდარში დაემატა ყველა ჭიქის საათი (10წთ ადრე შეხსენებით)!"
            if is_ka
            else f"🗓️ Hydration schedule upgraded to Full Year ({updated.start_date} → {updated.active_until}) with every cup synced to Calendar (10m-before alerts)!"
        )
    else:
        reply = (
            f"📅 წყლის გეგმა გაგრძელდა +1 თვით ({updated.active_until}-მდე) და კალენდარში დაემატა {cal_created} ჭიქის შეხსენება!"
            if is_ka
            else f"📅 Extended your hydration schedule by +1 month (active through {updated.active_until}) and added {cal_created} cup reminders to Calendar!"
        )
    return updated, cal_created, reply


async def log_water_intake(
    user_id: str,
    *,
    slot_id: str | None = None,
    add_ml: int | None = None,
    date_iso: str | None = None,
) -> HydrationSnapshotResponse:
    plan = await db.get_hydration_plan(user_id)
    tz_name = plan.timezone if plan else (await db.get_or_create_calendar_prefs(user_id)).timezone
    target_date = date_iso or _today_iso(tz_name)
    target_ml = plan.daily_target_ml if plan else 2500

    cur = await db.get_hydration_day_log(user_id, target_date, default_target_ml=target_ml)
    completed = list(cur.completed_slot_ids)
    extra = int(cur.extra_ml)
    toggled_done: bool | None = None

    if slot_id:
        if slot_id in completed:
            completed = [x for x in completed if x != slot_id]
            toggled_done = False
        else:
            completed.append(slot_id)
            toggled_done = True

    if add_ml is not None:
        extra = max(-2000, extra + int(add_ml))

    slot_map = {s.id: s.amount_ml for s in (plan.slots if plan else [])}
    slot_ml = sum(slot_map.get(sid, 0) for sid in completed)
    total_ml = max(0, slot_ml + extra)

    await db.upsert_hydration_day_log(
        user_id,
        date_iso=target_date,
        total_ml=total_ml,
        target_ml=target_ml,
        completed_slot_ids=completed,
        extra_ml=extra,
    )

    # Sync cup check-off directly to that cup's Calendar event so already-drunk cups won't nag!
    if plan and slot_id and toggled_done is not None and plan.calendar_event_ids:
        slot_obj = next((s for s in plan.slots if s.id == slot_id), None)
        if slot_obj is not None:
            try:
                tz = _safe_tz(plan.timezone)
                hh, mm = _parse_hhmm(slot_obj.time_local)
                starts_local = datetime.combine(date.fromisoformat(target_date), dt_time(hh, mm), tzinfo=tz)
                await db.sync_hydration_cup_event_status(
                    user_id,
                    plan.calendar_event_ids,
                    starts_local.astimezone(timezone.utc),
                    done=toggled_done,
                )
            except Exception:
                logger.debug("Optional calendar cup sync skipped for %s", slot_id)

    return await _publish_hydration(user_id)


async def handle_hydration_agent_command(
    user_id: str,
    instruction: str,
    *,
    lang: str = "en",
) -> tuple[HydrationSnapshotResponse, int, str]:
    """Natural-language Hydration Agent: extend month/year, pause/resume alerts, log water, or tweak slots."""
    plan = await db.get_hydration_plan(user_id)
    is_ka = lang == "ka" or bool(_GEORGIAN_RE.search(instruction))
    text = instruction.strip()

    if not plan:
        plan, cal_c, reply = await generate_hydration_plan(user_id, prompt=text, lang="ka" if is_ka else "en")
        snap = await build_hydration_snapshot(user_id)
        return snap, cal_c, reply

    # Fast deterministic routing for common instant commands (0 tokens!)
    if _YEAR_HINT_RE.search(text):
        _, cal_c, reply = await extend_hydration_plan(user_id, mode="year", attach_to_calendar=True, lang="ka" if is_ka else "en")
        return await build_hydration_snapshot(user_id), cal_c, reply

    if _EXTEND_MONTH_RE.search(text):
        _, cal_c, reply = await extend_hydration_plan(user_id, mode="month", attach_to_calendar=True, lang="ka" if is_ka else "en")
        return await build_hydration_snapshot(user_id), cal_c, reply

    if _PAUSE_RE.search(text):
        snap = await sync_hydration_reminders_toggle(user_id, False)
        return snap, 0, ("🔕 წყლის push შეხსენებები შეჩერებულია." if is_ka else "🔕 Water push reminders paused.")

    if _RESUME_RE.search(text):
        snap = await sync_hydration_reminders_toggle(user_id, True)
        return snap, 0, ("🔔 წყლის push შეხსენებები ისევ ჩართულია!" if is_ka else "🔔 Water push reminders resumed!")

    # Otherwise ask the user's tier AI model to adjust slots/target or log extra ml!
    settings = get_settings()
    target_model = await db.get_user_model_for_task(user_id, "primary")
    slots_desc = "\n".join(f"- {s.id}: {s.time_local} · {s.amount_ml}ml · {s.label}" for s in plan.slots)
    lang_rule = "Reply in Georgian (ქართული)." if is_ka else "Reply in concise English."

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    resp = await client.beta.chat.completions.parse(
        messages=[
            {
                "role": "system",
                "content": (
                    "You are `do.`'s Personal Hydration Coach adjusting an existing water schedule.\n"
                    "- If the user asks to change their daily liters, shift times, add/remove glasses, or adjust for exercise/heat -> set `action='adjust_plan'`, return updated `daily_target_ml` and full updated `slots` list.\n"
                    "- If the user says they just drank extra water (e.g. 'drank 500ml') -> set `action='log_extra'` and `extra_ml_today`.\n"
                    "- Otherwise set `action='advice_only'`.\n"
                    f"- {lang_rule}"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"CURRENT PLAN: {plan.daily_target_ml} ml/day ({plan.daily_target_liters} L)\n"
                    f"SLOTS:\n{slots_desc}\n\n"
                    f"USER INSTRUCTION: {text}"
                ),
            },
        ],
        response_format=_HydrationAdjustDraft,
        **openai_parse_kwargs(model=target_model, max_tokens=1600, temperature=0.2, reasoning_effort="low"),
    )
    parsed = resp.choices[0].message.parsed
    usage = resp.usage
    if usage and (usage.prompt_tokens or usage.completion_tokens):
        next_wallet = await db.record_token_usage(
            user_id,
            None,
            f"hydration_adjust [{target_model}]",
            int(usage.prompt_tokens or 0),
            int(usage.completion_tokens or 0),
        )
        await event_bus.publish(user_id, "tokens.updated", next_wallet.model_dump(mode="json"))

    if not parsed:
        raise RuntimeError("Could not process hydration instruction.")

    cal_created = 0
    if parsed.action == "log_extra" and parsed.extra_ml_today:
        snap = await log_water_intake(user_id, add_ml=int(parsed.extra_ml_today))
        return snap, 0, parsed.agent_reply.strip()

    if parsed.action == "adjust_plan" and parsed.slots:
        new_slots: list[HydrationSlot] = []
        for idx, s in enumerate(parsed.slots[:12]):
            tm = s.time_local.strip() if re.match(r"^\d{2}:\d{2}$", s.time_local.strip()) else f"{min(21, 8 + idx * 2):02d}:00"
            new_slots.append(
                HydrationSlot(
                    id=f"slot_{idx + 1}",
                    time_local=tm,
                    amount_ml=max(100, min(900, int(s.amount_ml))),
                    label=s.label.strip()[:70],
                    tip=(s.tip or "").strip()[:160],
                )
            )
        new_slots.sort(key=lambda x: x.time_local)
        for i, sl in enumerate(new_slots):
            sl.id = f"slot_{i + 1}"
        new_target = sum(s.amount_ml for s in new_slots)
        updated = await db.update_hydration_plan_fields(
            user_id,
            daily_target_ml=new_target,
            slots=new_slots,
        )
        if updated and updated.calendar_attached:
            _, cal_created = await attach_hydration_window_to_calendar(
                user_id,
                updated,
                window_start=date.fromisoformat(_today_iso(updated.timezone)),
                window_days=30,
                replace_existing=True,
            )
        snap = await _publish_hydration(user_id)
        return snap, cal_created, parsed.agent_reply.strip()

    return await build_hydration_snapshot(user_id), 0, parsed.agent_reply.strip()


# ---------- HA-Safe Exact-Time Water Push Reminder Tick (Month & Full Year!) ----------


async def run_hydration_reminder_tick() -> None:
    """
    Runs every 20s inside the background scheduler across Fly.io machines.
    1) For Full-Year plans synced to Calendar, automatically rolls forward the next 30 days
       of per-cup calendar events whenever <10 days remain in the calendar window.
    2) For plans NOT attached to Calendar, fires direct 10-min-before & exact-time Web Push
       alerts with Redis HA deduplication (when Calendar IS attached, the Calendar Scheduler
       handles the 10-min-before + exact-time alerts so users never receive duplicates!).
    """
    plans = await db.list_active_hydration_plans_all_users()
    if not plans:
        return

    now_utc = datetime.now(timezone.utc)
    for plan, user_id in plans:
        try:
            tz = _safe_tz(plan.timezone)
            now_local = now_utc.astimezone(tz)
            today_d = now_local.date()
            today_iso = today_d.isoformat()
            if not (plan.start_date <= today_iso <= plan.active_until):
                continue

            # 1) Auto-roll forward Calendar per-cup events once/day for long-horizon (Full Year) plans
            if plan.calendar_attached:
                end_bound = date.fromisoformat(plan.active_until)
                topup_key = f"hyd:caltopup:{plan.id}:{today_iso}"
                if not await guard_cache.get_json(topup_key):
                    await guard_cache.set_json(topup_key, {"checked": True}, ttl_seconds=43200)
                    latest_dt = await db.get_latest_calendar_event_start(user_id, plan.calendar_event_ids)
                    latest_d = latest_dt.astimezone(tz).date() if latest_dt else (today_d - timedelta(days=1))
                    if latest_d < end_bound and (latest_d - today_d).days < 10:
                        next_start = max(today_d, latest_d + timedelta(days=1))
                        await attach_hydration_window_to_calendar(
                            user_id,
                            plan,
                            window_start=next_start,
                            window_days=30,
                            replace_existing=False,
                        )
                # Calendar Scheduler already dispatches the 10m-before & exact-time cup alerts!
                continue

            # 2) Fallback direct push engine when user chose NOT to attach to Calendar
            now_mins = now_local.hour * 60 + now_local.minute
            today_log: HydrationDayLog | None = None

            for slot in plan.slots:
                parts = slot.time_local.split(":")
                if len(parts) != 2:
                    continue
                sh, sm = int(parts[0]), int(parts[1])
                slot_mins = sh * 60 + sm
                for offset_m in HYDRATION_CUP_REMINDERS:
                    trig = slot_mins - offset_m
                    if not (trig <= now_mins <= trig + 8):
                        continue

                    claim_key = f"hyd:sent:{plan.id}:{today_iso}:{slot.id}:{offset_m}"
                    if await guard_cache.get_json(claim_key):
                        continue

                    if today_log is None:
                        today_log = await db.get_hydration_day_log(
                            user_id, today_iso, default_target_ml=plan.daily_target_ml
                        )
                    if slot.id in today_log.completed_slot_ids:
                        await guard_cache.set_json(claim_key, {"done": True}, ttl_seconds=86400)
                        continue

                    await guard_cache.set_json(claim_key, {"sent": True}, ttl_seconds=86400)

                    is_ka = plan.lang == "ka"
                    if offset_m > 0:
                        title = (
                            f"⏰ {offset_m} წუთში: 💧 {slot.amount_ml} მლ · {slot.label}"
                            if is_ka
                            else f"⏰ In {offset_m}m: 💧 {slot.amount_ml} ml · {slot.label}"
                        )
                    else:
                        title = (
                            f"💧 დალიე {slot.amount_ml} მლ წყალი · {slot.label}"
                            if is_ka
                            else f"💧 Drink {slot.amount_ml} ml · {slot.label}"
                        )
                    body = (
                        f"{slot.time_local} · დღეს: {today_log.total_ml:,} / {plan.daily_target_ml:,} მლ ({plan.daily_target_liters:.2f} ლ)"
                        + (f" · {slot.tip}" if slot.tip else "")
                        if is_ka
                        else f"{slot.time_local} · Today: {today_log.total_ml:,} / {plan.daily_target_ml:,} ml ({plan.daily_target_liters:.2f} L)"
                        + (f" · {slot.tip}" if slot.tip else "")
                    )
                    await push_service.send_to_user(
                        user_id,
                        title=title,
                        body=body[:180],
                        url="/",
                        tag=f"hyd-{today_iso}-{slot.id}-{offset_m}",
                        emit_sse=True,
                    )
        except Exception:
            logger.exception("Hydration reminder tick error for plan %s", plan.id)
