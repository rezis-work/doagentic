import logging
from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from app.agent.graph import resolve_lang
from app.config import get_settings
from app.db.postgres import db
from app.events.bus import event_bus
from app.schemas.models import CalendarAgentCommandResponse, CalendarEvent

logger = logging.getLogger("do-agentic.calendar")


def _safe_tz(tz_name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo((tz_name or "Asia/Tbilisi").strip())
    except Exception:
        return ZoneInfo("Asia/Tbilisi")


def _parse_iso_dt(raw: str | None, tz: ZoneInfo) -> datetime | None:
    if not raw:
        return None
    s = raw.strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc)


def _format_reminder_label(mins: int, lang: str) -> str:
    if mins == 0:
        return "ზუსტ დროს" if lang == "ka" else "at start time"
    if mins % 1440 == 0:
        days = mins // 1440
        return f"{days} დღით ადრე" if lang == "ka" else f"{days}d before"
    if mins % 60 == 0:
        hrs = mins // 60
        return f"{hrs} საათით ადრე" if lang == "ka" else f"{hrs}h before"
    return f"{mins} წუთით ადრე" if lang == "ka" else f"{mins}m before"


# ---------- Structured LLM Plans ----------


class CalendarCreateOp(BaseModel):
    title: str
    starts_at_iso: str = Field(description="ISO-8601 datetime with timezone offset, e.g. 2026-04-20T15:00:00+04:00")
    ends_at_iso: str | None = None
    notes: str = ""
    location: str = ""
    all_day: bool = False
    remind_before_mins: list[int] | None = Field(
        default=None,
        description="Minutes before event to send push alert, e.g. [60, 0] for 1h before and at exact time. Null = use user defaults.",
    )


class CalendarUpdateOp(BaseModel):
    event_id: str
    title: str | None = None
    starts_at_iso: str | None = None
    ends_at_iso: str | None = None
    notes: str | None = None
    location: str | None = None
    status: Literal["scheduled", "done", "cancelled"] | None = None
    remind_before_mins: list[int] | None = None


class CalendarPrefsPatch(BaseModel):
    default_reminders: list[int] | None = Field(
        default=None,
        description="New default reminder offsets in minutes, e.g. [60, 15, 0].",
    )
    apply_to_existing_upcoming: bool = Field(
        default=False,
        description="True if the user wants the new reminder schedule applied to already-scheduled upcoming events too.",
    )
    quiet_hours_start: int | None = Field(default=None, description="0-23 start hour for quiet hours")
    quiet_hours_end: int | None = Field(default=None, description="0-23 end hour for quiet hours")
    clear_quiet_hours: bool = False
    push_enabled: bool | None = None
    agent_note: str | None = None


class CalendarAgentPlan(BaseModel):
    create: list[CalendarCreateOp] = Field(default_factory=list)
    update: list[CalendarUpdateOp] = Field(default_factory=list)
    delete_ids: list[str] = Field(default_factory=list)
    prefs_patch: CalendarPrefsPatch | None = None
    agent_reply: str = Field(description="Concise 1-2 sentence reply confirming what the agent did.")


class AutoExtractEvent(BaseModel):
    should_schedule: bool = False
    title: str = ""
    starts_at_iso: str = ""
    ends_at_iso: str | None = None
    location: str = ""
    notes: str = ""
    remind_before_mins: list[int] | None = None


async def _meter_tokens(user_id: str, goal_id: str | None, op: str, cb: UsageMetadataCallbackHandler) -> None:
    try:
        pt = 0
        ct = 0
        for meta in cb.usage_metadata.values():
            pt += int(meta.get("input_tokens", 0))
            ct += int(meta.get("output_tokens", 0))
        if pt + ct > 0:
            wallet = await db.record_token_usage(user_id, goal_id, op, pt, ct)
            await event_bus.publish(user_id, "tokens.updated", wallet.model_dump(mode="json"))
    except Exception:
        logger.debug("Token metering skipped for %s", op)


async def run_calendar_agent_command(
    user_id: str,
    instruction: str,
    *,
    timezone_override: str | None = None,
    lang: str = "en",
) -> CalendarAgentCommandResponse:
    """
    Agentic calendar controller: interprets natural language (EN or KA) to create/reschedule/delete
    events AND configure push notification rules (reminder offsets, quiet hours, mute/unmute).
    """
    settings = get_settings()
    resolved_lang = resolve_lang(lang, instruction)
    prefs = await db.get_or_create_calendar_prefs(user_id)
    if timezone_override and timezone_override.strip() and timezone_override != prefs.timezone:
        prefs = await db.update_calendar_prefs(user_id, timezone_name=timezone_override.strip())

    tz = _safe_tz(prefs.timezone)
    now_local = datetime.now(tz)
    existing = await db.list_calendar_events(user_id)

    events_ctx = "\n".join(
        f"- id={e.id} | title={e.title} | starts={e.starts_at.astimezone(tz).isoformat()} | status={e.status} | reminders={e.remind_before_mins} | loc={e.location}"
        for e in existing[:40]
    ) or "(no events yet)"

    lang_rule = (
        "CRITICAL: Write `agent_reply` and any new/updated titles or notes STRICTLY in natural Georgian (ქართული Mkhedruli script)."
        if resolved_lang == "ka"
        else "Write `agent_reply` and any new/updated titles or notes in natural, concise English."
    )

    prompt = f"""You are the user's Agentic Calendar & Push Notification Assistant inside `do.`.
Current local date & time: {now_local.isoformat()} (weekday: {now_local.strftime('%A')}, timezone: {prefs.timezone}).

Current user notification preferences:
- default_reminders (minutes before event): {prefs.default_reminders}  (60 = 1 hour before, 0 = exact moment of event)
- push_enabled: {prefs.push_enabled}
- quiet_hours: {prefs.quiet_hours_start} to {prefs.quiet_hours_end}

Existing calendar events:
{events_ctx}

User instruction:
"{instruction}"

Rules:
1. If the user asks to schedule, add, or remind them about something, emit one or more items in `create` with exact ISO-8601 datetimes including the local offset ({now_local.strftime('%z')}).
   - If the user mentions only a day without a time, pick a sensible daytime hour (e.g. 10:00 for tasks/errands, 19:00 for dinners).
   - If the user specifies custom reminders for that event (e.g. "remind me 30 mins before and at start"), set `remind_before_mins: [30, 0]`. Otherwise leave `remind_before_mins: null` so it inherits `default_reminders`.
2. If the user asks to reschedule, rename, change reminders on, or mark done an existing event, emit `update` referencing its exact `event_id`.
3. If the user asks to remove/cancel an event, put its `event_id` in `delete_ids`.
4. If the user asks to configure how push notifications work (e.g. "always remind me 1 hour before and at the exact time", "add a 15 minute warning too", "quiet hours 11pm to 8am", "pause push notifications", "enable notifications"), fill `prefs_patch`. Set `apply_to_existing_upcoming: true` if they want existing scheduled events updated too.
5. If the user just asks a question about their schedule ("what do I have tomorrow?"), make no mutations and answer clearly in `agent_reply`.
6. {lang_rule}
"""

    llm = ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.openai_api_key,
        temperature=0.1,
    ).with_structured_output(CalendarAgentPlan)
    cb = UsageMetadataCallbackHandler()
    plan: CalendarAgentPlan = await llm.ainvoke(prompt, config={"callbacks": [cb]})
    await _meter_tokens(user_id, None, "calendar_agent", cb)

    prefs_updated = False
    if plan.prefs_patch is not None:
        pp = plan.prefs_patch
        q_start = None if pp.clear_quiet_hours else (pp.quiet_hours_start if pp.quiet_hours_start is not None else ...)
        q_end = None if pp.clear_quiet_hours else (pp.quiet_hours_end if pp.quiet_hours_end is not None else ...)
        if (
            pp.default_reminders is not None
            or pp.push_enabled is not None
            or pp.clear_quiet_hours
            or pp.quiet_hours_start is not None
            or pp.quiet_hours_end is not None
            or pp.agent_note is not None
        ):
            prefs = await db.update_calendar_prefs(
                user_id,
                default_reminders=pp.default_reminders,
                quiet_hours_start=q_start,
                quiet_hours_end=q_end,
                push_enabled=pp.push_enabled,
                agent_note=pp.agent_note or instruction[:200],
            )
            prefs_updated = True
            if pp.apply_to_existing_upcoming and pp.default_reminders is not None:
                now_utc = datetime.now(timezone.utc)
                for ev in existing:
                    if ev.status == "scheduled" and ev.starts_at > now_utc:
                        await db.update_calendar_event(
                            ev.id,
                            user_id,
                            remind_before_mins=prefs.default_reminders,
                        )

    created_count = 0
    for c in plan.create[:10]:
        start_dt = _parse_iso_dt(c.starts_at_iso, tz)
        if not start_dt:
            continue
        end_dt = _parse_iso_dt(c.ends_at_iso, tz) or (start_dt + timedelta(hours=1))
        await db.create_calendar_event(
            user_id,
            title=c.title,
            starts_at=start_dt,
            ends_at=end_dt,
            notes=c.notes,
            location=c.location,
            all_day=c.all_day,
            source="agent",
            remind_before_mins=c.remind_before_mins,
        )
        created_count += 1

    updated_count = 0
    for u in plan.update[:10]:
        start_dt = _parse_iso_dt(u.starts_at_iso, tz) if u.starts_at_iso else None
        end_dt = _parse_iso_dt(u.ends_at_iso, tz) if u.ends_at_iso else None
        res = await db.update_calendar_event(
            u.event_id,
            user_id,
            title=u.title,
            notes=u.notes,
            location=u.location,
            starts_at=start_dt,
            ends_at=end_dt,
            status=u.status,
            remind_before_mins=u.remind_before_mins,
        )
        if res:
            updated_count += 1

    deleted_count = 0
    for del_id in plan.delete_ids[:10]:
        if await db.delete_calendar_event(del_id, user_id):
            deleted_count += 1

    latest_events = await db.list_calendar_events(user_id)
    await event_bus.publish(
        user_id,
        "calendar.updated",
        {
            "events": [e.model_dump(mode="json") for e in latest_events],
            "prefs": prefs.model_dump(mode="json"),
        },
    )

    return CalendarAgentCommandResponse(
        agent_reply=plan.agent_reply,
        events=latest_events,
        prefs=prefs,
        created_count=created_count,
        updated_count=updated_count,
        deleted_count=deleted_count,
        prefs_updated=prefs_updated,
    )


async def maybe_auto_schedule_from_goal(
    user_id: str,
    goal_id: str,
    raw_intent: str,
    *,
    lang: str = "en",
) -> CalendarEvent | None:
    """
    Lightweight agentic hook called when a user drops a todo/intent.
    If the intent contains a date, time, deadline, meeting, appointment, or reminder,
    the agent automatically places it on the user's Agentic Calendar with their configured
    push reminders (default: 1 hour before + at the exact moment).
    """
    settings = get_settings()
    if not settings.openai_api_key:
        return None

    # Quick heuristic gate so purely shopping/draft intents with zero time signal don't spend tokens
    lower = raw_intent.lower()
    time_hints = (
        "today", "tomorrow", "tonight", "monday", "tuesday", "wednesday", "thursday",
        "friday", "saturday", "sunday", "next week", "weekend", "am", "pm", ":00", ":30",
        ":15", ":45", "remind", "schedule", "calendar", "meeting", "call ", "dentist",
        "doctor", "flight", "appointment", "deadline", "dinner", "lunch", "birthday",
        "at ", "on ", "in 1 ", "in 2 ", "hour", "minute", "jan", "feb", "mar", "apr",
        "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec",
        # Georgian temporal & calendar hints
        "დღეს", "ხვალ", "ზეგ", "საათ", "წუთ", "კვირ", "ორშაბ", "სამშაბ", "ოთხშაბ",
        "ხუთშაბ", "პარასკ", "შაბათ", "შეხვედრ", "შემახსენ", "კალენდარ", "ექიმ",
        "სტომატოლოგ", "ფრენა", "დაბადების", "ვახშამ", "სადილ", "დარეკ", "ჩანიშნ",
    )
    if not any(h in lower for h in time_hints):
        return None

    try:
        prefs = await db.get_or_create_calendar_prefs(user_id)
        tz = _safe_tz(prefs.timezone)
        now_local = datetime.now(tz)
        resolved_lang = resolve_lang(lang, raw_intent)

        prompt = f"""Decide if this user todo/intent implies a scheduled calendar event or timed reminder.
Current local date & time: {now_local.isoformat()} ({now_local.strftime('%A')}, timezone: {prefs.timezone}).
User todo: "{raw_intent}"

Set `should_schedule: true` ONLY if there is a concrete or clearly inferable date/time (e.g., "tomorrow at 3pm", "Friday dinner", "call mom tonight", "dentist next Monday", "in 2 hours", "ხვალ 18:00-ზე").
If it is an undated brainstorm/gift/research request with no date or time, set `should_schedule: false`.
Keep `title` crisp (max 60 chars) in {"Georgian (ქართული)" if resolved_lang == "ka" else "English"}.
Provide `starts_at_iso` with explicit offset ({now_local.strftime('%z')})."""

        llm = ChatOpenAI(
            model=settings.openai_model,
            api_key=settings.openai_api_key,
            temperature=0.0,
        ).with_structured_output(AutoExtractEvent)
        cb = UsageMetadataCallbackHandler()
        res: AutoExtractEvent = await llm.ainvoke(prompt, config={"callbacks": [cb]})
        await _meter_tokens(user_id, goal_id, "calendar_auto_extract", cb)

        if not res.should_schedule or not res.title or not res.starts_at_iso:
            return None

        start_dt = _parse_iso_dt(res.starts_at_iso, tz)
        if not start_dt:
            return None
        end_dt = _parse_iso_dt(res.ends_at_iso, tz) or (start_dt + timedelta(hours=1))

        ev = await db.create_calendar_event(
            user_id,
            title=res.title,
            starts_at=start_dt,
            ends_at=end_dt,
            notes=res.notes or raw_intent[:240],
            location=res.location,
            source="agent",
            goal_id=goal_id,
            remind_before_mins=res.remind_before_mins,
        )

        # Log agent activity + broadcast calendar update over SSE
        rem_text = ", ".join(_format_reminder_label(m, resolved_lang) for m in ev.remind_before_mins)
        msg = (
            f"კალენდარში ჩაინიშნა: «{ev.title}» ({start_dt.astimezone(tz).strftime('%d.%m %H:%M')}) · შეხსენება: {rem_text}"
            if resolved_lang == "ka"
            else f"Scheduled on calendar: “{ev.title}” ({start_dt.astimezone(tz).strftime('%b %d, %H:%M')}) · alerts: {rem_text}"
        )
        act = await db.add_activity(user_id, goal_id, msg, "calendar")
        await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))

        latest_events = await db.list_calendar_events(user_id)
        await event_bus.publish(
            user_id,
            "calendar.updated",
            {
                "events": [e.model_dump(mode="json") for e in latest_events],
                "prefs": prefs.model_dump(mode="json"),
            },
        )
        return ev
    except Exception:
        logger.exception("Auto-schedule from goal failed for %s", goal_id)
        return None
