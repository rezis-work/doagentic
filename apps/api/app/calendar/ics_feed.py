from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.schemas.models import CalendarEvent


def _ics_escape(text: str) -> str:
    return (
        (text or "")
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


def _fmt_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_ics_feed(
    events: list[CalendarEvent],
    *,
    calendar_name: str = "do. Agentic Calendar",
    owner_name: str = "Director",
) -> str:
    """Build a standards-compliant RFC 5545 live subscription .ics feed for Apple & Google Calendar."""
    now_stamp = _fmt_utc(datetime.now(timezone.utc))
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//do-agentic//Agentic Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_ics_escape(calendar_name)}",
        f"X-WR-CALDESC:{_ics_escape(f'Live agent-managed schedule for {owner_name}')}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT15M",
        "X-PUBLISHED-TTL:PT15M",
    ]

    for ev in events:
        if ev.status == "cancelled":
            continue
        start_dt = ev.starts_at
        end_dt = ev.ends_at or (start_dt + timedelta(hours=1))
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{ev.id}@doagentic.app",
                f"DTSTAMP:{now_stamp}",
                f"DTSTART:{_fmt_utc(start_dt)}",
                f"DTEND:{_fmt_utc(end_dt)}",
                f"SUMMARY:{_ics_escape(ev.title)}",
                f"STATUS:{'COMPLETED' if ev.status == 'done' else 'CONFIRMED'}",
            ]
        )
        if ev.notes:
            lines.append(f"DESCRIPTION:{_ics_escape(ev.notes)}")
        if ev.location:
            lines.append(f"LOCATION:{_ics_escape(ev.location)}")

        for offset_mins in sorted(set(ev.remind_before_mins or [60, 0]), reverse=True):
            trigger = "-PT0M" if offset_mins <= 0 else f"-PT{int(offset_mins)}M"
            lines.extend(
                [
                    "BEGIN:VALARM",
                    "ACTION:DISPLAY",
                    f"TRIGGER:{trigger}",
                    f"DESCRIPTION:{_ics_escape(ev.title)}",
                    "END:VALARM",
                ]
            )
        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
