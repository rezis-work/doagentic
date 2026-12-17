from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

from app.calendar.agent import run_calendar_agent_command
from app.config import get_settings
from app.db.postgres import db
from app.events.bus import event_bus
from app.notes.beautifier import beautify_quick_note
from app.proactive.engine import plan_watcher
from app.vision.snap import analyze_snap_image
from app.voice.transcribe import transcribe_audio_bilingual

logger = logging.getLogger("do-agentic.telegram")


def telegram_webhook_secret() -> str:
    settings = get_settings()
    basis = f"tg:{settings.auth_secret_key}:{settings.telegram_bot_token}"
    return hashlib.sha3_256(basis.encode("utf-8")).hexdigest()[:28]


async def _tg_send_message(chat_id: int, text: str) -> None:
    settings = get_settings()
    if not settings.telegram_bot_token:
        return
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            await client.post(
                url,
                json={"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": True},
            )
    except Exception:
        logger.exception("Failed to send Telegram reply to chat %s", chat_id)


async def _tg_download_file(file_id: str) -> tuple[bytes, str]:
    settings = get_settings()
    async with httpx.AsyncClient(timeout=20.0) as client:
        r = await client.get(
            f"https://api.telegram.org/bot{settings.telegram_bot_token}/getFile",
            params={"file_id": file_id},
        )
        r.raise_for_status()
        file_path = r.json()["result"]["file_path"]
        f_resp = await client.get(
            f"https://api.telegram.org/file/bot{settings.telegram_bot_token}/{file_path}"
        )
        f_resp.raise_for_status()
        return f_resp.content, file_path


async def handle_telegram_update(
    update: dict[str, Any],
    *,
    spawn_goal_fn: Callable[[str, str, str], Awaitable[Any]],
) -> dict[str, str]:
    """Process an incoming Telegram Bot webhook update (text, voice note, photo, or /start link code)."""
    msg = update.get("message") or update.get("edited_message")
    if not isinstance(msg, dict):
        return {"ok": "ignored"}

    chat = msg.get("chat") or {}
    chat_id = chat.get("id")
    if not isinstance(chat_id, int):
        return {"ok": "no_chat"}

    from_user = msg.get("from") or {}
    tg_username = str(from_user.get("username") or from_user.get("first_name") or "")
    text = str(msg.get("text") or msg.get("caption") or "").strip()

    # 1. Handle /start <LINK_CODE>
    if text.lower().startswith("/start"):
        parts = text.split(maxsplit=1)
        if len(parts) == 2 and parts[1].strip():
            bound = await db.bind_telegram_chat_by_code(parts[1].strip(), chat_id, tg_username)
            if bound:
                await _tg_send_message(
                    chat_id,
                    f"✨ Connected to {bound['agent_name']} ({bound['display_name']})!\n\n"
                    "Send or forward anything here:\n"
                    "• Any text / voice note → Living Stage Goal\n"
                    "• /note <text> → AI-rendered Quick Note\n"
                    "• /cal <text> → Agentic Calendar\n"
                    "• /watch <condition> → Background Watcher\n"
                    "• Any photo → Snap-to-Agent (Vision)",
                )
                return {"ok": "linked"}
            await _tg_send_message(
                chat_id,
                "That link code is invalid or expired. Generate a fresh code inside do. → Radar → Telegram Bridge.",
            )
            return {"ok": "invalid_code"}

        await _tg_send_message(
            chat_id,
            "Welcome to do. Telegram Bridge! Open https://toagentic.vercel.app → Radar → Telegram Bridge to get your 1-tap link code.",
        )
        return {"ok": "hello"}

    # 2. Look up linked do. user
    user = await db.get_user_by_telegram_chat(chat_id)
    if not user:
        await _tg_send_message(
            chat_id,
            "Your Telegram isn't linked to a do. account yet. Open https://toagentic.vercel.app → Radar → Telegram Bridge to connect in 1 tap.",
        )
        return {"ok": "unlinked"}

    user_id = str(user["id"])
    settings = get_settings()
    web_url = settings.public_web_url.rstrip("/")

    # 3. Photo -> Snap-to-Agent (Vision)
    photos = msg.get("photo")
    if isinstance(photos, list) and photos:
        try:
            largest = photos[-1]
            img_bytes, path = await _tg_download_file(str(largest["file_id"]))
            mime = "image/png" if path.lower().endswith(".png") else "image/jpeg"
            prefs = await db.get_or_create_calendar_prefs(user_id)
            analysis = await analyze_snap_image(
                img_bytes,
                mime_type=mime,
                mode="auto",
                instruction=text,
                lang="en",
                now_iso=datetime.now(timezone.utc).isoformat(),
                tz_name=prefs.timezone,
            )
            note = await db.create_note(
                user_id=user_id,
                title=analysis.title,
                raw_content=text or analysis.summary,
                rendered_markdown=analysis.rendered_markdown,
                summary=analysis.summary,
                category=analysis.category,
                tags=analysis.tags,
                checklist=analysis.checklist,
                accent_color=analysis.accent_color,
                ai_polished=True,
            )
            all_notes = await db.list_notes(user_id)
            await event_bus.publish(user_id, "notes.updated", {"notes": [n.model_dump(mode="json") for n in all_notes]})
            if analysis.detected_kind == "mission" and analysis.mission_intent:
                await spawn_goal_fn(user_id, analysis.mission_intent, "en")
            await _tg_send_message(
                chat_id,
                f"📸 Snapped & saved: {note.title}\n{analysis.agent_reply}\n{web_url}",
            )
            return {"ok": "photo_processed"}
        except Exception:
            logger.exception("Telegram photo snap failed")
            await _tg_send_message(chat_id, "Couldn't read that photo — try sending a clearer shot.")
            return {"ok": "photo_error"}

    # 4. Voice note -> Transcribe via gpt-4o-transcribe
    voice = msg.get("voice") or msg.get("audio")
    if isinstance(voice, dict) and voice.get("file_id") and not text:
        try:
            audio_bytes, path = await _tg_download_file(str(voice["file_id"]))
            transcript, _lang = await transcribe_audio_bilingual(
                audio_bytes,
                filename=path.split("/")[-1] or "voice.ogg",
                content_type=str(voice.get("mime_type") or "audio/ogg"),
                preferred_lang=None,
            )
            text = transcript.strip()
        except Exception:
            logger.exception("Telegram voice transcription failed")
            await _tg_send_message(chat_id, "Couldn't transcribe that voice note.")
            return {"ok": "voice_error"}

    if not text:
        return {"ok": "empty"}

    lower = text.lower()

    # 5. Route commands: /note, /cal, /watch, or default Goal on Living Stage
    if lower.startswith("/note "):
        body = text[6:].strip()
        formatted = await beautify_quick_note(body, enhance_with_ai=True, lang="en")
        note = await db.create_note(
            user_id=user_id,
            title=formatted.title,
            raw_content=body,
            rendered_markdown=formatted.rendered_markdown,
            summary=formatted.summary,
            category=formatted.category,
            tags=formatted.tags,
            checklist=formatted.checklist,
            accent_color=formatted.accent_color,
            ai_polished=formatted.ai_polished,
        )
        all_notes = await db.list_notes(user_id)
        await event_bus.publish(user_id, "notes.updated", {"notes": [n.model_dump(mode="json") for n in all_notes]})
        await _tg_send_message(chat_id, f"📝 Quick Note rendered: {note.title}\n{note.summary}\n{web_url}/?view=notes")
        return {"ok": "note_created"}

    if lower.startswith("/cal "):
        cmd = text[5:].strip()
        prefs = await db.get_or_create_calendar_prefs(user_id)
        res = await run_calendar_agent_command(user_id, cmd, timezone_name=prefs.timezone, lang="en")
        await _tg_send_message(chat_id, f"📅 {res.agent_reply}\n{web_url}/?view=calendar")
        return {"ok": "cal_updated"}

    if lower.startswith("/watch "):
        cond = text[7:].strip()
        title, sq = await plan_watcher(cond)
        w = await db.create_watcher(user_id=user_id, title=title, condition_prompt=cond, search_query=sq)
        all_w = await db.list_watchers(user_id)
        await event_bus.publish(user_id, "watchers.updated", {"watchers": [x.model_dump(mode="json") for x in all_w]})
        await _tg_send_message(chat_id, f"👁️ Watching: {w.title}\nI'll alert you the moment it triggers.\n{web_url}")
        return {"ok": "watcher_created"}

    # Default: drop straight onto the user's Living Stage!
    clean_intent = text[4:].strip() if lower.startswith("/do ") else text
    await spawn_goal_fn(user_id, clean_intent, "en")
    await _tg_send_message(
        chat_id,
        f"✨ Dropped onto {user['agent_name']}'s stage:\n“{clean_intent[:200]}”\n{web_url}",
    )
    return {"ok": "goal_created"}
