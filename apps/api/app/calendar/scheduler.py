import asyncio
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from psycopg_pool import PoolTimeout

from app.db.postgres import db
from app.hydration.coach import run_hydration_reminder_tick
from app.push.webpush import push_service

logger = logging.getLogger("do-agentic.scheduler")


def _in_quiet_hours(now_local: datetime, start_h: int | None, end_h: int | None) -> bool:
    if start_h is None or end_h is None or start_h == end_h:
        return False
    h = now_local.hour
    if start_h < end_h:
        return start_h <= h < end_h
    # Overnight window (e.g. 23 -> 8)
    return h >= start_h or h < end_h


def _format_notification_copy(
    title: str,
    location: str,
    starts_local: datetime,
    offset_mins: int,
    lang: str,
) -> tuple[str, str]:
    time_str = starts_local.strftime("%H:%M")
    loc_part = f" · {location}" if location else ""
    if lang == "ka":
        if offset_mins == 0:
            return f"🔔 ახლა იწყება: {title}", f"{time_str}{loc_part} · შენი აგენტი შეგახსენებს"
        if offset_mins == 60:
            return f"⏰ 1 საათში: {title}", f"იწყება {time_str}-ზე{loc_part}"
        if offset_mins % 1440 == 0:
            d = offset_mins // 1440
            return f"📅 {d} დღეში: {title}", f"დრო: {time_str}{loc_part}"
        if offset_mins % 60 == 0:
            h = offset_mins // 60
            return f"⏰ {h} საათში: {title}", f"იწყება {time_str}-ზე{loc_part}"
        return f"⏰ {offset_mins} წუთში: {title}", f"იწყება {time_str}-ზე{loc_part}"
    else:
        if offset_mins == 0:
            return f"🔔 Happening now: {title}", f"{time_str}{loc_part} · Reminder from your agent"
        if offset_mins == 60:
            return f"⏰ In 1 hour: {title}", f"Starts at {time_str}{loc_part}"
        if offset_mins % 1440 == 0:
            d = offset_mins // 1440
            return f"📅 In {d} day{'s' if d != 1 else ''}: {title}", f"Scheduled for {time_str}{loc_part}"
        if offset_mins % 60 == 0:
            h = offset_mins // 60
            return f"⏰ In {h} hours: {title}", f"Starts at {time_str}{loc_part}"
        return f"⏰ In {offset_mins} min: {title}", f"Starts at {time_str}{loc_part}"


async def run_reminder_tick() -> None:
    now_utc = datetime.now(timezone.utc)
    rows = await db.list_upcoming_scheduled_events_all_users()

    for row in rows:
        if not row.get("push_enabled", True):
            continue

        event_id = str(row["id"])
        user_id = str(row["user_id"])
        starts_at: datetime = row["starts_at"]
        offsets: list[int] = list(row.get("remind_before_mins") or [])
        sent_set: set[int] = set(row.get("sent_reminders") or [])
        tz_name = str(row.get("user_tz") or "Asia/Tbilisi")
        try:
            tz = ZoneInfo(tz_name)
        except Exception:
            tz = ZoneInfo("Asia/Tbilisi")
        now_local = now_utc.astimezone(tz)
        starts_local = starts_at.astimezone(tz)

        quiet = _in_quiet_hours(now_local, row.get("quiet_hours_start"), row.get("quiet_hours_end"))

        for offset_mins in offsets:
            if offset_mins in sent_set:
                continue
            trigger_at = starts_at - timedelta(minutes=int(offset_mins))
            # Fire if within [trigger_at, trigger_at + 15min]
            if not (trigger_at <= now_utc <= trigger_at + timedelta(minutes=15)):
                continue
            # Respect quiet hours for advance reminders (still deliver exact-time 0-min alerts if not quiet, or skip all if quiet)
            if quiet and offset_mins > 0:
                continue

            # HA-safe atomic claim across Fly.io machines
            claimed = await db.claim_event_reminder(event_id, int(offset_mins))
            if not claimed:
                continue

            # Pick user's language from their latest push subscription (fallback: Georgian chars in title)
            subs = await db.list_push_subscriptions(user_id)
            lang = "en"
            if subs and subs[0].get("lang") == "ka":
                lang = "ka"
            elif any("\u10d0" <= ch <= "\u10fa" for ch in str(row["title"])):
                lang = "ka"

            notif_title, notif_body = _format_notification_copy(
                str(row["title"]),
                str(row.get("location") or ""),
                starts_local,
                int(offset_mins),
                lang,
            )
            sent_n, _ = await push_service.send_to_user(
                user_id,
                title=notif_title,
                body=notif_body,
                url="/?view=calendar",
                tag=f"cal-{event_id}-{offset_mins}",
                event_id=event_id,
                emit_sse=True,
            )
            logger.info(
                "Dispatched calendar reminder event=%s offset=%sm user=%s pushed=%s",
                event_id,
                offset_mins,
                user_id,
                sent_n,
            )


async def calendar_reminder_loop(stop_event: asyncio.Event) -> None:
    logger.info("Calendar reminder scheduler started (20s interval)")
    while not stop_event.is_set():
        try:
            await run_reminder_tick()
            await run_hydration_reminder_tick()
        except PoolTimeout:
            logger.warning("Scheduler hit PoolTimeout — triggering DB pool recovery")
            await db.recover_pool()
        except Exception:
            logger.exception("Calendar / Hydration reminder tick failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=20.0)
        except asyncio.TimeoutError:
            continue
    logger.info("Calendar reminder scheduler stopped")
