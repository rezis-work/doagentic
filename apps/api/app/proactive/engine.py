from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Coroutine
from zoneinfo import ZoneInfo

import httpx
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.agent.tools import is_clean_url, web_search
from app.auth.rate_limit_cache import guard_cache
from app.billing.bog import bog_client
from app.billing.plans import resolve_pack
from app.config import get_settings
from app.db.postgres import db
from app.events.bus import event_bus
from app.llm import openai_parse_kwargs
from app.push.webpush import push_service
from app.schemas.models import (
    ActionButton,
    ConfirmCardPayload,
    GoalResponse,
    MorningBriefing,
    WatcherItem,
)

logger = logging.getLogger("do-agentic.proactive")


# ---------- Morning Audio Briefing ----------


class _BriefingDraft(BaseModel):
    headline: str = Field(description="Warm, crisp morning headline (4-10 words)")
    summary: str = Field(description="2-sentence executive overview of the day ahead")
    highlights: list[str] = Field(
        default_factory=list,
        description="3 to 5 crisp bullet points covering today's events, active missions, and pinned notes",
    )
    action_focus: str = Field(
        description="Single most important priority or quick win to focus on first today"
    )
    spoken_script: str = Field(
        description=(
            "Natural, warm 20-35 second spoken audio script written for text-to-speech (no markdown, "
            "no emojis, no asterisks). Greet the user by name as their personal agent."
        )
    )


def _safe_tz(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or "Asia/Tbilisi")
    except Exception:
        return ZoneInfo("Asia/Tbilisi")


async def generate_morning_briefing(
    user_id: str,
    *,
    display_name: str = "Director",
    agent_name: str = "Atlas",
    lang: str = "en",
    send_push: bool = False,
) -> MorningBriefing:
    prefs = await db.get_or_create_briefing_prefs(user_id)
    tz = _safe_tz(prefs.timezone)
    now_local = datetime.now(tz)
    date_str = now_local.strftime("%Y-%m-%d")

    events = await db.list_calendar_events(user_id)
    goals = await db.list_goals(user_id)
    notes = await db.list_notes(user_id, limit=15)
    watchers = await db.list_watchers(user_id)
    workout_plans = await db.list_workout_plans(user_id, limit=3)
    diet_plans = await db.list_diet_plans(user_id, limit=3)

    horizon = now_local + timedelta(hours=36)
    upcoming_events = [
        ev
        for ev in events
        if ev.status == "scheduled"
        and ev.starts_at.astimezone(tz) >= now_local - timedelta(hours=1)
        and ev.starts_at.astimezone(tz) <= horizon
    ][:8]

    active_goals = [
        g for g in goals if g.status in ("working", "needs_call", "mission")
    ][:6]
    pinned_notes = [n for n in notes if n.pinned][:5] or notes[:3]
    active_watchers = [w for w in watchers if w.status in ("active", "triggered")][:5]

    lines: list[str] = [
        f"Local date/time: {now_local.strftime('%A, %B %d, %Y %H:%M')} ({prefs.timezone})",
        f"User: {display_name} | Agent: {agent_name}",
        "",
        "UPCOMING CALENDAR EVENTS (next 36h):",
    ]
    if upcoming_events:
        for ev in upcoming_events:
            t_str = ev.starts_at.astimezone(tz).strftime("%a %H:%M")
            loc = f" @ {ev.location}" if ev.location else ""
            lines.append(f"- {t_str}: {ev.title}{loc}")
    else:
        lines.append("- None scheduled.")

    lines.append("\nACTIVE MISSIONS & OPEN CALLS:")
    if active_goals:
        for g in active_goals:
            lines.append(f"- [{g.status}] {g.title}")
    else:
        lines.append("- Stage is clear.")

    lines.append("\nPINNED / RECENT QUICK NOTES:")
    if pinned_notes:
        for n in pinned_notes:
            open_chk = [c.text for c in n.checklist if not c.done][:3]
            extra = f" (open items: {', '.join(open_chk)})" if open_chk else ""
            lines.append(f"- {n.title}: {n.summary or n.raw_content[:90]}{extra}")
    else:
        lines.append("- No pinned notes yet.")

    if active_watchers:
        lines.append("\nACTIVE WATCHERS:")
        for w in active_watchers:
            lines.append(f"- [{w.status}] {w.title}: {w.last_result_summary[:100]}")

    # Today's Gym Session & Diet Targets (Body Studio integration!)
    today_workout_lines: list[str] = []
    for wp in workout_plans:
        td = next((d for d in wp.days if d.date_iso == date_str), None)
        if td:
            if td.is_rest_day:
                today_workout_lines.append(f"- Rest/Recovery day ({wp.title}): {td.focus}")
            else:
                top_exs = ", ".join(
                    f"{ex.name} ({ex.target_weight_hint or f'{ex.sets}x{ex.reps_target}'})"
                    for ex in td.exercises[:3]
                )
                today_workout_lines.append(
                    f"- {td.time_local} {td.focus} ({td.duration_mins}m): {top_exs}"
                )
    if today_workout_lines:
        lines.append("\nTODAY'S GYM WORKOUT:")
        lines.extend(today_workout_lines)

    today_diet_lines: list[str] = []
    for dp in diet_plans:
        dd = next((d for d in dp.days if d.date_iso == date_str), None)
        if dd:
            today_diet_lines.append(
                f"- {dp.title}: {dp.daily_calories_target} kcal, {dp.daily_protein_g}g protein ({len(dd.meals)} meals)"
            )
    if today_diet_lines:
        lines.append("\nTODAY'S DIET TARGET:")
        lines.extend(today_diet_lines)

    context_blob = "\n".join(lines)
    settings = get_settings()
    is_ka = lang == "ka"

    headline = (
        f"დილა მშვიდობისა, {display_name}" if is_ka else f"Good morning, {display_name}"
    )
    summary = (
        f"დღეს გაქვს {len(upcoming_events)} შეხვედრა და {len(active_goals)} აქტიური მისია."
        if is_ka
        else f"You have {len(upcoming_events)} upcoming event(s) and {len(active_goals)} active mission(s) on your stage."
    )
    highlights = [
        f"{ev.starts_at.astimezone(tz).strftime('%H:%M')} — {ev.title}"
        for ev in upcoming_events[:3]
    ] + [f"{g.title}" for g in active_goals[:2]]
    action_focus = (
        upcoming_events[0].title
        if upcoming_events
        else (active_goals[0].title if active_goals else ("სუფთა სცენა — დაამატე დღის მთავარი მიზანი." if is_ka else "Clean slate — pick one bold goal for today."))
    )
    spoken_script = f"{headline}. {summary} {action_focus}"

    wallet = await db.get_token_wallet(user_id)
    if settings.openai_api_key and wallet.tokens_remaining > 0:
        lang_directive = (
            "Write EVERYTHING in warm, natural Georgian (ქართული)."
            if is_ka
            else "Write EVERYTHING in crisp, warm, natural English."
        )
        try:
            brief_model = await db.get_user_model_for_task(user_id, "primary")
            client = AsyncOpenAI(api_key=settings.openai_api_key)
            resp = await client.beta.chat.completions.parse(
                messages=[
                    {
                        "role": "system",
                        "content": (
                            f"You are {agent_name}, {display_name}'s proactive personal AI agent inside `do.`.\n"
                            "Synthesize a super crisp, high-signal Morning Briefing from the user's real data.\n"
                            "- Never invent fake meetings or tasks not in the context.\n"
                            "- Keep it energizing, human, and concise.\n"
                            f"- {lang_directive}"
                        ),
                    },
                    {"role": "user", "content": context_blob},
                ],
                response_format=_BriefingDraft,
                **openai_parse_kwargs(model=brief_model, max_tokens=1200, temperature=0.35, reasoning_effort="low"),
            )
            parsed = resp.choices[0].message.parsed
            if parsed:
                headline = parsed.headline.strip()[:120]
                summary = parsed.summary.strip()[:350]
                highlights = [h.strip()[:160] for h in parsed.highlights[:5] if h.strip()]
                action_focus = parsed.action_focus.strip()[:220]
                spoken_script = parsed.spoken_script.strip()[:1200]
            usage = resp.usage
            if usage and (usage.prompt_tokens or usage.completion_tokens):
                next_wallet = await db.record_token_usage(
                    user_id,
                    None,
                    f"morning_briefing [{brief_model}]",
                    int(usage.prompt_tokens or 0),
                    int(usage.completion_tokens or 0),
                )
                await event_bus.publish(user_id, "tokens.updated", next_wallet.model_dump(mode="json"))
        except Exception:
            logger.exception("Morning briefing LLM synthesis failed; using clean fallback")

    briefing = await db.save_morning_briefing(
        user_id=user_id,
        briefing_date=date_str,
        headline=headline,
        summary=summary,
        highlights=highlights,
        action_focus=action_focus,
        spoken_script=spoken_script,
        lang=lang,
    )
    await db.update_briefing_prefs(user_id, last_sent_date=date_str)
    await event_bus.publish(user_id, "briefing.updated", briefing.model_dump(mode="json"))

    if send_push:
        try:
            await push_service.send_to_user(
                user_id,
                title=f"☀️ {headline}",
                body=summary[:160],
                url="/",
                tag=f"do-briefing-{date_str}",
                emit_sse=True,
            )
        except Exception:
            logger.exception("Failed sending morning briefing push for %s", user_id)

    return briefing


# ---------- Autonomous Background Watchers ----------


class _WatcherPlanSchema(BaseModel):
    title: str = Field(description="Short punchy watcher title (3-7 words)")
    search_query: str = Field(description="Clean web search query to check the live condition")


class _WatcherEvalSchema(BaseModel):
    triggered: bool = Field(
        description="True ONLY if clear real evidence from the live search/page satisfies the user's watch condition right now."
    )
    summary: str = Field(
        description="1-2 sentence factual status of what was found right now (mention exact prices/status if seen)."
    )
    best_url: str | None = Field(
        default=None,
        description="Single most relevant verified https:// URL from the fetched sources, or null.",
    )
    recommended_action: str = Field(
        default="",
        description="If triggered, a crisp next action label e.g. 'View Deal' or 'Open Page'",
    )


async def plan_watcher(
    condition_prompt: str,
    target_url: str | None = None,
    lang: str = "en",
) -> tuple[str, str]:
    cleaned = condition_prompt.strip()
    fallback_title = cleaned[:64] + ("…" if len(cleaned) > 64 else "")
    fallback_query = cleaned[:120]
    settings = get_settings()
    if not settings.openai_api_key:
        return fallback_title, fallback_query
    try:
        client = AsyncOpenAI(api_key=settings.openai_api_key)
        resp = await client.beta.chat.completions.parse(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Extract a short title (same language as user) and an effective web search query "
                        "for an autonomous background watcher."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Condition: {cleaned}" + (f"\nTarget URL: {target_url}" if target_url else ""),
                },
            ],
            response_format=_WatcherPlanSchema,
            **openai_parse_kwargs(max_tokens=500, temperature=0.1, reasoning_effort="low"),
        )
        parsed = resp.choices[0].message.parsed
        if parsed:
            return parsed.title.strip()[:90] or fallback_title, parsed.search_query.strip()[:180] or fallback_query
    except Exception:
        logger.exception("Watcher plan failed; using fallback")
    return fallback_title, fallback_query


async def _fetch_target_page_snippet(url: str) -> str:
    if not is_clean_url(url):
        return ""
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            r = await client.get(url, headers={"User-Agent": "do-agentic-watcher/1.0"})
            if r.status_code >= 400:
                return f"HTTP {r.status_code} fetching {url}"
            text = re.sub(r"<script[\s\S]*?</script>", " ", r.text, flags=re.I)
            text = re.sub(r"<style[\s\S]*?</style>", " ", text, flags=re.I)
            text = re.sub(r"<[^>]+>", " ", text)
            text = re.sub(r"\s+", " ", text).strip()
            return text[:3200]
    except Exception as exc:
        return f"Fetch error: {str(exc)[:120]}"


async def check_watcher_live(
    watcher: WatcherItem,
    user_id: str,
    *,
    lang: str = "en",
) -> tuple[WatcherItem, bool, str, GoalResponse | None]:
    """Run a live web/URL check for a watcher; if triggered, pop a Decision Card & push alert."""
    sources_lines: list[str] = []
    verified_urls: set[str] = set()

    if watcher.target_url and is_clean_url(watcher.target_url):
        verified_urls.add(watcher.target_url)
        snippet = await _fetch_target_page_snippet(watcher.target_url)
        sources_lines.append(f"TARGET URL: {watcher.target_url}\nCONTENT SNIPPET:\n{snippet}")

    query = watcher.search_query or watcher.condition_prompt
    results, provider = await web_search(query, max_results=5)
    for r in results:
        u = r.get("url", "")
        if is_clean_url(u):
            verified_urls.add(u)
        sources_lines.append(f"- {r.get('title', '')} ({u}): {r.get('snippet', '')}")

    evidence_blob = "\n".join(sources_lines) or "No live results returned."
    settings = get_settings()

    triggered = False
    summary = (
        f"Checked via {provider}; watching quietly — condition not met yet."
        if lang != "ka"
        else f"შევამოწმე ({provider}) — პირობა ჯერ არ შესრულებულა, ვაგრძელებ დაკვირვებას."
    )
    best_url: str | None = watcher.target_url if is_clean_url(watcher.target_url) else None
    recommended_action = "Open Link"

    if settings.openai_api_key:
        try:
            client = AsyncOpenAI(api_key=settings.openai_api_key)
            resp = await client.beta.chat.completions.parse(
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You evaluate an autonomous background web watcher.\n"
                            "Compare the live web evidence against the user's trigger condition.\n"
                            "- Set `triggered=true` ONLY if the live evidence clearly satisfies the condition.\n"
                            "- Never hallucinate prices or availability not present in the evidence.\n"
                            f"- Write `summary` in {'Georgian (ქართული)' if lang == 'ka' else 'English'}."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"WATCH CONDITION: {watcher.condition_prompt}\n"
                            f"PREVIOUS STATUS: {watcher.last_result_summary or 'First check'}\n\n"
                            f"LIVE WEB EVIDENCE:\n{evidence_blob}"
                        ),
                    },
                ],
                response_format=_WatcherEvalSchema,
                **openai_parse_kwargs(max_tokens=900, temperature=0.1, reasoning_effort="low"),
            )
            parsed = resp.choices[0].message.parsed
            if parsed:
                triggered = bool(parsed.triggered)
                summary = parsed.summary.strip()[:280] or summary
                if parsed.best_url and parsed.best_url in verified_urls:
                    best_url = parsed.best_url
                if parsed.recommended_action:
                    recommended_action = parsed.recommended_action.strip()[:40]
            usage = resp.usage
            if usage and (usage.prompt_tokens or usage.completion_tokens):
                next_wallet = await db.record_token_usage(
                    user_id,
                    None,
                    "watcher_check",
                    int(usage.prompt_tokens or 0),
                    int(usage.completion_tokens or 0),
                )
                await event_bus.publish(user_id, "tokens.updated", next_wallet.model_dump(mode="json"))
        except Exception:
            logger.exception("Watcher LLM eval failed for %s", watcher.id)

    now = datetime.now(timezone.utc)
    spawned_goal: GoalResponse | None = None

    if triggered:
        goal = await db.create_goal(user_id, f"[Watcher Alert] {watcher.condition_prompt}", "prep", [])
        actions: list[ActionButton] = []
        if best_url and is_clean_url(best_url):
            actions.append(ActionButton(id="act_1", label=recommended_action, kind="link", url=best_url))
        card = ConfirmCardPayload(
            headline=f"🔔 {watcher.title}",
            agent_summary=summary,
            consequence=watcher.condition_prompt,
            primary_action_label="Mark Handled" if lang != "ka" else "შესრულებულია",
            secondary_action_label="Keep Watching" if lang != "ka" else "გაგრძელება",
            actions=actions,
            steer_chips=["Dig deeper", "Add to Calendar"] if lang != "ka" else ["დეტალურად", "კალენდარში დამატება"],
        )
        spawned_goal = await db.update_goal(
            goal.id,
            title=f"🔔 {watcher.title}",
            status="needs_call",
            clear_current_step=True,
            card=card.model_dump(),
        )
        if spawned_goal:
            await event_bus.publish(user_id, "goal.updated", spawned_goal.model_dump(mode="json"))

        try:
            await push_service.send_to_user(
                user_id,
                title=f"🔔 {watcher.title}",
                body=summary[:160],
                url="/",
                tag=f"do-watcher-{watcher.id}",
                emit_sse=True,
            )
        except Exception:
            logger.exception("Watcher push failed for %s", watcher.id)

    updated = await db.update_watcher(
        watcher.id,
        user_id,
        status="triggered" if triggered else watcher.status,
        last_checked_at=now,
        last_result_summary=summary,
        triggered_at=now if triggered else None,
        triggered_goal_id=spawned_goal.id if spawned_goal else None,
        increment_checks=True,
    )
    assert updated is not None
    all_watchers = await db.list_watchers(user_id)
    await event_bus.publish(
        user_id,
        "watchers.updated",
        {"watchers": [w.model_dump(mode="json") for w in all_watchers]},
    )
    return updated, triggered, summary, spawned_goal


# ---------- Automatic BOG Monthly Subscription Renewal ----------


async def process_due_bog_renewals() -> int:
    """
    HA-safe automatic monthly renewal using BOG saved subscription cards (`POST .../subscribe`).
    Uses a per-user daily Redis lock + 12h Postgres attempt guard so two Fly machines NEVER double-charge.
    """
    cfg = get_settings()
    if not cfg.bog_live_enabled:
        return 0

    due_users = await db.list_due_auto_renewals()
    renewed_count = 0
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    callback_url = f"{cfg.public_api_url.rstrip('/')}/api/billing/bog/callback"

    for u in due_users:
        user_id = str(u["id"])
        parent_order_id = str(u.get("bog_sub_parent_order_id") or "").strip()
        plan_id = str(u.get("bog_saved_plan_id") or u.get("plan_tier") or "pro_monthly")
        pack = resolve_pack(plan_id)
        if not parent_order_id or parent_order_id.startswith("sandbox_") or not pack or pack.billing_cycle != "monthly":
            continue

        claim_key = f"proactive:bog_renew:{user_id}:{today_utc}"
        if await guard_cache.get_json(claim_key):
            continue
        await guard_cache.set_json(claim_key, {"claimed": True}, ttl_seconds=43200)

        order_id = f"bog_ren_{uuid.uuid4().hex[:12]}"
        try:
            new_bog_id, charge_data = await bog_client.charge_saved_subscription(
                parent_order_id,
                external_order_id=order_id,
                callback_url=callback_url,
            )
            await db.create_payment_order(
                order_id=order_id,
                user_id=user_id,
                plan_id=pack.id,
                tokens_amount=pack.tokens,
                amount_gel=pack.amount_gel,
                provider="bog_auto_renew",
                bog_order_id=new_bog_id or f"ren_{order_id}",
                is_auto_renewal=True,
            )
            await db.mark_renewal_attempt(user_id, error=None)

            settled_now = bog_client.is_receipt_paid(charge_data)
            if not settled_now and new_bog_id:
                await asyncio.sleep(1.0)
                try:
                    rec = await bog_client.get_order_receipt(new_bog_id)
                    settled_now = bog_client.is_receipt_paid(rec)
                except Exception:
                    pass

            if settled_now:
                row, newly_fulfilled = await db.fulfill_payment_order(order_id)
                if newly_fulfilled and row:
                    wallet = await db.get_token_wallet(user_id)
                    await event_bus.publish(user_id, "tokens.updated", wallet.model_dump(mode="json"))
                    try:
                        await push_service.send_to_user(
                            user_id,
                            title=f"✨ Auto-Renewed: {pack.name}",
                            body=f"+{pack.tokens:,} tokens added ({pack.amount_gel:.0f} GEL via saved BOG card).",
                            url="/",
                            tag=f"do-renew-{order_id}",
                            emit_sse=True,
                        )
                    except Exception:
                        pass
            renewed_count += 1
        except Exception as exc:
            err_msg = str(exc)[:180]
            logger.warning("Auto-renewal charge failed for user %s: %s", user_id, err_msg)
            await db.mark_renewal_attempt(user_id, error=err_msg)
            try:
                await push_service.send_to_user(
                    user_id,
                    title="⚠️ Monthly Renewal Needs Attention",
                    body="Could not charge your saved BOG card. Open Agent Fuel to renew or update your card.",
                    url="/",
                    tag=f"do-renew-fail-{today_utc}",
                    emit_sse=True,
                )
            except Exception:
                pass

    return renewed_count


# ---------- HA-Safe Background Proactive Loop ----------


async def proactive_background_loop(stop_event: asyncio.Event) -> None:
    """
    Runs every 60s across Fly.io machines with distributed Redis claims:
    1) Generates & pushes scheduled Morning Briefings at each user's chosen local time.
    2) Checks due active autonomous Watchers silently in the background.
    3) Auto-renews due BOG monthly subscriptions on saved cards (checked every ~10m).
    """
    logger.info("Proactive background engine started (Morning Briefings + Watchers + BOG Auto-Renew)")
    # Small startup grace period
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=20.0)
        return
    except asyncio.TimeoutError:
        pass

    cycle = 0
    while not stop_event.is_set():
        cycle += 1
        try:
            # 1) Scheduled Morning Briefings
            brief_rows = await db.list_users_for_scheduled_briefing()
            for row in brief_rows:
                try:
                    tz = _safe_tz(str(row.get("timezone") or "Asia/Tbilisi"))
                    now_local = datetime.now(tz)
                    today_str = now_local.strftime("%Y-%m-%d")
                    if row.get("last_sent_date") == today_str:
                        continue
                    target_hhmm = str(row.get("time_local") or "08:30")
                    parts = target_hhmm.split(":")
                    if len(parts) != 2:
                        continue
                    th, tm = int(parts[0]), int(parts[1])
                    now_mins = now_local.hour * 60 + now_local.minute
                    target_mins = th * 60 + tm
                    # Trigger within a 15-minute window after the user's chosen time
                    if not (target_mins <= now_mins <= target_mins + 15):
                        continue

                    claim_key = f"proactive:briefing:{row['user_id']}:{today_str}"
                    already = await guard_cache.get_json(claim_key)
                    if already:
                        continue
                    await guard_cache.set_json(claim_key, {"claimed": True}, ttl_seconds=3600)

                    await generate_morning_briefing(
                        str(row["user_id"]),
                        display_name=str(row.get("display_name") or "Director"),
                        agent_name=str(row.get("agent_name") or "Atlas"),
                        lang="en",
                        send_push=True,
                    )
                except Exception:
                    logger.exception("Scheduled briefing error for user %s", row.get("user_id"))

            # 2) Due Autonomous Watchers
            due = await db.list_due_watchers_all_users()
            for watcher, owner_id in due:
                try:
                    claim_key = f"proactive:watcher:{watcher.id}:{int(datetime.now(timezone.utc).timestamp() // 900)}"
                    already = await guard_cache.get_json(claim_key)
                    if already:
                        continue
                    await guard_cache.set_json(claim_key, {"claimed": True}, ttl_seconds=900)
                    await check_watcher_live(watcher, owner_id)
                except Exception:
                    logger.exception("Background watcher check failed for %s", watcher.id)

            # 3) Due BOG Monthly Subscription Auto-Renewals (every ~10 minutes)
            if cycle % 10 == 1:
                try:
                    await process_due_bog_renewals()
                except Exception:
                    logger.exception("BOG auto-renewal cycle error")
        except Exception as exc:
            if type(exc).__name__ == "PoolTimeout":
                logger.warning("Proactive loop hit PoolTimeout — triggering DB pool recovery")
                await db.recover_pool()
            else:
                logger.exception("Proactive loop cycle error")

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=60.0)
        except asyncio.TimeoutError:
            continue
