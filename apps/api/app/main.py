import asyncio
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import psycopg
from psycopg_pool import PoolTimeout
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from openai import AsyncOpenAI
from sse_starlette.sse import EventSourceResponse

from app.admin.service import (
    delete_admin_user,
    get_admin_live_activity,
    get_admin_overview,
    get_admin_user_detail,
    list_admin_payments,
    list_admin_users,
    mint_admin_token,
    revoke_admin_token,
    update_admin_user,
    verify_admin_credentials,
    verify_admin_token,
)
from app.agent.graph import build_agent_graph, resolve_lang, synthesize_mission_dossier
from app.auth.living_prompt import (
    classify_secret_prompt,
    extract_voice_prompt_setup,
    generate_gate_challenge,
    judge_secret_prompt_attempt,
)
from app.auth.rate_limit_cache import guard_cache, sha3_key
from app.auth.security import (
    PQ_SUITE_LABEL,
    code_lookup_digest,
    decrypt_secret_prompt,
    encrypt_secret_prompt,
    generate_agent_code,
    generate_ml_dsa_keypair,
    handshake_limiter,
    hash_agent_code,
    hash_session_token,
    is_pq_hash,
    legacy_code_lookup_digest,
    mint_session_token,
    normalize_agent_code,
    normalize_handle,
    sign_session_pq,
    verify_agent_code,
    verify_session_pq,
)
from app.auth.voiceprint import (
    VOICE_MATCH_THRESHOLD,
    compare_voiceprints,
    extract_voiceprint,
    voice_match_threshold_for_samples,
)
from app.billing.bog import bog_client
from app.billing.plans import TOKEN_PACKS, is_billing_intent, pack_to_dict, resolve_pack
from app.calendar.agent import maybe_auto_schedule_from_goal, run_calendar_agent_command
from app.calendar.ics_feed import build_ics_feed
from app.calendar.scheduler import calendar_reminder_loop
from app.config import get_settings
from app.db.postgres import db
from app.diet.planner import (
    attach_diet_plan_to_calendar,
    detach_diet_plan_from_calendar,
    generate_diet_plan,
)
from app.events.bus import event_bus
from app.integrations.telegram import handle_telegram_update, telegram_webhook_secret
from app.hydration.coach import (
    build_hydration_snapshot,
    detach_hydration_from_calendar,
    extend_hydration_plan,
    generate_hydration_plan,
    handle_hydration_agent_command,
    log_water_intake,
    resync_hydration_calendar,
    sync_hydration_reminders_toggle,
)
from app.movies.concierge import (
    add_favorite_movie,
    learn_from_movie_reaction,
    schedule_movie_night,
    search_movies_live,
    suggest_personalized_movies,
)
from app.notes.beautifier import beautify_quick_note
from app.proactive.engine import (
    check_watcher_live,
    generate_morning_briefing,
    plan_watcher,
    proactive_background_loop,
)
from app.push.webpush import push_service
from app.vision.snap import analyze_snap_image
from app.voice.transcribe import (
    ai_decide_voice_login,
    extract_spoken_awaken_profile,
    extract_spoken_code_candidates,
    transcribe_audio_bilingual,
)
from app.voice.tts import synthesize_speech_mp3
from app.workout.planner import (
    analyze_gym_equipment_snap,
    attach_workout_plan_to_calendar,
    coach_adjust_workout,
    detach_workout_plan_from_calendar,
    generate_matching_diet_for_workout,
    generate_workout_plan,
    log_workout_set,
)
from app.schemas.models import (
    ActionButton,
    AddFavoriteMovieRequest,
    AdminLoginRequest,
    AdminLoginResponse,
    AdminUpdateUserRequest,
    AgenticCheckoutRequest,
    AgenticCheckoutResponse,
    ArtifactSection,
    AttachDietCalendarRequest,
    AttachWorkoutCalendarRequest,
    AttachmentMeta,
    AwakenAgentRequest,
    AwakenAgentResponse,
    BillingCardPayload,
    BillingPackOption,
    BogSandboxCompleteRequest,
    BogSandboxCompleteResponse,
    BriefingPrefs,
    BriefingSnapshotResponse,
    CalendarAgentCommandRequest,
    CalendarAgentCommandResponse,
    CalendarEvent,
    CalendarFeedUrlResponse,
    CalendarPrefs,
    CalendarSnapshotResponse,
    CoachAdjustWorkoutRequest,
    CoachAdjustWorkoutResponse,
    CreateDietPlanRequest,
    CreateGoalRequest,
    CreateHydrationPlanRequest,
    CreateNoteRequest,
    CreatePublicLockRequest,
    CreatePublicLockResponse,
    CreateShareRequest,
    CreateShareResponse,
    CreateWatcherRequest,
    CreateWorkoutPlanRequest,
    DietPlan,
    DietPlanActionResponse,
    DietPlansListResponse,
    ExtendHydrationRequest,
    FinalArtifact,
    FollowUpSuggestion,
    GoalResponse,
    HandshakeRequest,
    HandshakeResponse,
    HealthResponse,
    HydrationActionResponse,
    HydrationAgentCommandRequest,
    HydrationSnapshotResponse,
    LogWaterRequest,
    LogWorkoutSetRequest,
    ManageCardResponse,
    MorningBriefing,
    MovieItem,
    MovieSearchResponse,
    MoviesSnapshotResponse,
    MovieTasteProfile,
    NotesListResponse,
    PaymentOrderSummary,
    PromptKnockRequest,
    PromptKnockResponse,
    PromptRegisterRequest,
    PromptVerifyRequest,
    PromptVerifyResponse,
    PublicLockAttemptRequest,
    PublicLockAttemptResponse,
    PublicLockInfoResponse,
    PublicLockWinner,
    PublicShareResponse,
    PushStatusResponse,
    PushSubscribeRequest,
    PushTestResponse,
    PushUnsubscribeRequest,
    QuickNote,
    RotateCodeRequest,
    RotateCodeResponse,
    ScheduleMovieNightRequest,
    ScheduleMovieNightResponse,
    SnapEquipmentResponse,
    SnapResultResponse,
    SpeakRequest,
    StageSnapshotResponse,
    SuggestMoviesRequest,
    SuggestMoviesResponse,
    TelegramLinkCodeResponse,
    TelegramStatusResponse,
    TokenWallet,
    TranscriptionResponse,
    UpdateAutoRenewRequest,
    UpdateAutonomyRequest,
    UpdateBriefingPrefsRequest,
    UpdateCalendarEventRequest,
    UpdateCalendarPrefsRequest,
    UpdateMovieProfileRequest,
    UpdateMovieRequest,
    UpdateNoteRequest,
    UpdateSecretPromptRequest,
    UpdateSecretPromptResponse,
    UpdateWatcherRequest,
    UserDecisionRequest,
    UserProfile,
    VoiceEnrollResponse,
    VoiceHandshakeResponse,
    WatcherCheckResponse,
    WatcherItem,
    WatchersListResponse,
    WorkoutPlan,
    WorkoutPlanActionResponse,
    WorkoutPlansListResponse,
)
from app.storage.tigris import StorageService

logger = logging.getLogger("do-agentic")
logging.basicConfig(level=logging.INFO)
logging.getLogger("primp").setLevel(logging.WARNING)
logging.getLogger("ddgs").setLevel(logging.WARNING)

storage = StorageService()
agent_graph: Any = None
pq_public_key: bytes = b""
pq_secret_key: bytes = b""
_running_tasks: set[asyncio.Task[Any]] = set()


async def _issue_pq_session(user_id: str) -> str:
    raw_token, token_hash = mint_session_token()
    expires_at = datetime.now(timezone.utc) + timedelta(days=30)
    expires_epoch = int(expires_at.timestamp())
    sig = sign_session_pq(pq_secret_key, user_id, token_hash, expires_epoch)
    await db.create_session(
        user_id,
        token_hash,
        expires_at=expires_at,
        expires_epoch=expires_epoch,
        pq_signature=sig,
    )
    return raw_token


def _track_task(task: asyncio.Task[Any]) -> None:
    _running_tasks.add(task)
    task.add_done_callback(_running_tasks.discard)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _req_lang(request: Request, explicit: str | None = None, text: str = "") -> str:
    if explicit in ("en", "ka"):
        return resolve_lang(explicit, text)
    hdr = request.headers.get("accept-language", "").lower()
    header_lang = "ka" if hdr.startswith("ka") else "en"
    return resolve_lang(header_lang, text)


def _extract_raw_token(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.query_params.get("token", "").strip()


async def get_current_user(request: Request) -> UserProfile:
    raw = _extract_raw_token(request)
    if not raw:
        raise HTTPException(status_code=401, detail="Speak your agent code to enter.")
    token_hash = hash_session_token(raw)
    try:
        row = await db.get_session_record(token_hash)
    except (psycopg.OperationalError, psycopg.InterfaceError, PoolTimeout) as exc:
        logger.warning("Transient DB error in get_current_user (%s); recovering pool and retrying once", type(exc).__name__)
        if isinstance(exc, PoolTimeout):
            await db.recover_pool()
        elif db.pool is not None:
            await db.pool.check()
        row = await db.get_session_record(token_hash)
    if not row:
        raise HTTPException(status_code=401, detail="Session locked or expired.")

    # Verify NIST FIPS 204 ML-DSA-65 post-quantum signature on every PQ session
    if row.get("pq_signature") is not None and row.get("expires_epoch") is not None:
        ok = verify_session_pq(
            pq_public_key,
            bytes(row["pq_signature"]),
            row["id"],
            row["token_hash"],
            int(row["expires_epoch"]),
        )
        if not ok:
            raise HTTPException(status_code=401, detail="Post-quantum session signature invalid.")

    vp = row.get("voiceprint_json") or {}
    vp_samples = vp.get("samples", []) if isinstance(vp, dict) else []
    mode = row.get("secret_prompt_mode") or "direct"
    return UserProfile(
        id=row["id"],
        display_name=row["display_name"],
        agent_name=row["agent_name"],
        handle=row.get("handle"),
        has_secret_prompt=bool(row.get("secret_prompt_enc")),
        secret_prompt_mode="challenge" if mode == "challenge" else "direct",
        crypto_suite=PQ_SUITE_LABEL,
        voice_enrolled=len(vp_samples) > 0,
        voice_samples=len(vp_samples),
        created_at=row["created_at"],
    )


async def _run_goal_thread(
    user_id: str,
    goal: GoalResponse,
    thread_id: str | None = None,
    extra_state: dict[str, Any] | None = None,
    lang: str = "en",
) -> None:
    tid = thread_id or goal.id
    config = {"configurable": {"thread_id": tid}}
    initial_state: dict[str, Any] = {
        "user_id": user_id,
        "goal_id": goal.id,
        "lang": resolve_lang(lang, goal.raw_intent),
        "raw_intent": goal.raw_intent,
        "autonomy": goal.autonomy,
        "attachments": [a.model_dump() for a in goal.attachments],
        "title": goal.title,
    }
    if extra_state:
        initial_state.update(extra_state)
    try:
        await agent_graph.ainvoke(initial_state, config=config)
    except Exception as exc:
        logger.exception("Agent thread failed for %s", goal.id)
        err_msg = f"Agent encountered an error: {str(exc)[:180]}"
        act = await db.add_activity(user_id, goal.id, err_msg, "error")
        fallback_status = "mission" if goal.mission else "deferred"
        updated = await db.update_goal(
            goal.id,
            status=fallback_status,
            current_step=err_msg,
        )
        await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))
        if updated:
            await event_bus.publish(user_id, "goal.updated", updated.model_dump(mode="json"))


async def _resume_goal_thread(user_id: str, goal_id: str, decision: dict[str, Any]) -> None:
    tid = await db.get_thread_id(goal_id)
    config = {"configurable": {"thread_id": tid}}
    try:
        await agent_graph.ainvoke(Command(resume=decision), config=config)
    except Exception as exc:
        logger.exception("Agent resume failed for %s", goal_id)
        err_msg = f"Resume failed: {str(exc)[:180]}"
        act = await db.add_activity(user_id, goal_id, err_msg, "error")
        goal = await db.get_goal(goal_id, user_id)
        fallback_status = "mission" if (goal and goal.mission) else "deferred"
        updated = await db.update_goal(
            goal_id,
            status=fallback_status,
            current_step=err_msg,
        )
        await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))
        if updated:
            await event_bus.publish(user_id, "goal.updated", updated.model_dump(mode="json"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global agent_graph, pq_public_key, pq_secret_key
    await db.open()
    await event_bus.start()
    await guard_cache.start()
    assert db.pool is not None
    pq_public_key, pq_secret_key = await db.get_or_create_pq_keypair(
        "primary_ml_dsa_65",
        "ML-DSA-65 (FIPS 204)",
        generate_ml_dsa_keypair,
    )
    await push_service.initialize()
    checkpointer = AsyncPostgresSaver(db.pool)
    await checkpointer.setup()
    agent_graph = build_agent_graph(checkpointer, storage)

    scheduler_stop = asyncio.Event()
    scheduler_task = asyncio.create_task(calendar_reminder_loop(scheduler_stop))
    proactive_stop = asyncio.Event()
    proactive_task = asyncio.create_task(proactive_background_loop(proactive_stop))

    # Auto-recover any user-scoped goals interrupted mid-flight by a server reload or deploy
    orphaned = await db.list_orphaned_working_goals()
    for g, owner_id in orphaned:
        logger.info("Recovering orphaned working goal %s for %s", g.id, owner_id)
        new_tid = f"{g.id}_rec_{int(time.time())}"
        await db.set_thread_id(g.id, new_tid)
        extra = None
        if g.mission and g.mission.active_step_id:
            extra = {
                "mission": g.mission.model_dump(),
                "active_mission_step_id": g.mission.active_step_id,
                "recalled_memories": g.recalled_memories,
            }
        _track_task(
            asyncio.create_task(_run_goal_thread(owner_id, g, thread_id=new_tid, extra_state=extra))
        )

    logger.info("do-agentic API ready (storage=%s)", storage.mode)
    yield
    scheduler_stop.set()
    proactive_stop.set()
    scheduler_task.cancel()
    proactive_task.cancel()
    for task in list(_running_tasks):
        task.cancel()
    await guard_cache.stop()
    await event_bus.stop()
    await db.close()


settings = get_settings()

app = FastAPI(
    title="do-agentic API",
    version="0.3.0",
    description="GaaS (Agentic-as-a-Service) Todo backend with Agent-Code Handshake Auth, LangGraph, pgvector, and Tigris.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(psycopg.OperationalError)
@app.exception_handler(psycopg.InterfaceError)
@app.exception_handler(PoolTimeout)
async def _handle_transient_db_error(request: Request, exc: Exception) -> JSONResponse:
    logger.warning("Transient Postgres error on %s %s (%s): %s", request.method, request.url.path, type(exc).__name__, exc)
    try:
        if isinstance(exc, PoolTimeout):
            await db.recover_pool()
        elif db.pool is not None:
            await db.pool.check()
    except Exception:
        pass
    return JSONResponse(
        status_code=503,
        headers={"Retry-After": "1"},
        content={"detail": "Database connection refreshed — please retry."},
    )


# ---------- Health ----------


@app.get("/api/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        storage_mode=storage.mode,  # type: ignore[arg-type]
        redis_enabled=event_bus.redis_connected,
        model=settings.openai_model,
    )


# ---------- Agent-Native Handshake Auth (Zero Login/Register Forms!) ----------


@app.post("/api/auth/handshake", response_model=HandshakeResponse)
async def auth_handshake(payload: HandshakeRequest, request: Request) -> HandshakeResponse:
    """Tell your agent your secret code (even casually in a sentence) to unlock your private stage."""
    lang = _req_lang(request, payload.lang, payload.message)
    is_ka = lang == "ka"
    ip = _client_ip(request)
    allowed, retry_after = await guard_cache.check_text_auth(ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"ძალიან ბევრი მცდელობაა — სცადე {retry_after} წამში."
                if is_ka
                else f"Slow down — too many code attempts. Try again in {retry_after}s."
            ),
            headers={"Retry-After": str(retry_after)},
        )

    normalized = normalize_agent_code(payload.message)
    if len(normalized) < 4:
        await guard_cache.record_auth_failure(ip)
        return HandshakeResponse(
            status="unknown_code",
            agent_reply=(
                "კოდი ძალიან მოკლეა. მითხარი შენი სრული აგენტის კოდი ან გააღვიძე ახალი პირადი აგენტი."
                if is_ka
                else "That code is a bit short. Speak your full agent code, or wake a new private agent below."
            ),
            extracted_code=normalized or None,
            suggested_code=generate_agent_code(),
        )

    record, matched_code = await _find_user_by_candidate_codes([payload.message])
    if record and matched_code:
        await guard_cache.record_auth_success(ip)
        raw_token = await _issue_pq_session(record["id"])
        vp = record.get("voiceprint_json") or {}
        vp_samples = vp.get("samples", []) if isinstance(vp, dict) else []
        user = UserProfile(
            id=record["id"],
            display_name=record["display_name"],
            agent_name=record["agent_name"],
            crypto_suite=PQ_SUITE_LABEL,
            voice_enrolled=len(vp_samples) > 0,
            voice_samples=len(vp_samples),
            created_at=record["created_at"],
        )
        return HandshakeResponse(
            status="authenticated",
            agent_reply=(
                f"კეთილი იყოს შენი დაბრუნება, {user.display_name}. {user.agent_name} ხაზზეა (PQ-დაცული)."
                if is_ka
                else f"Welcome back, {user.display_name}. {user.agent_name} is online (PQ-verified)."
            ),
            token=raw_token,
            user=user,
        )

    await guard_cache.record_auth_failure(ip)
    return HandshakeResponse(
        status="unknown_code",
        agent_reply=(
            "ეს კოდი ჯერ არ მეცნობა. გინდა გავაღვიძო ახალი პირადი აგენტი ამ კოდით, თუ ახალი კოდი დავაგენერირო?"
            if is_ka
            else "I don't recognize that code yet. Want me to wake a new private agent using that code, or mint a fresh one?"
        ),
        extracted_code=normalized,
        suggested_code=generate_agent_code(),
    )


_KA_TO_LATIN = {
    "ა": "a", "ბ": "b", "გ": "g", "დ": "d", "ე": "e", "ვ": "v", "ზ": "z",
    "თ": "t", "ი": "i", "კ": "k", "ლ": "l", "მ": "m", "ნ": "n", "ო": "o",
    "პ": "p", "ჟ": "zh", "რ": "r", "ს": "s", "ტ": "t", "უ": "u", "ფ": "f",
    "ქ": "k", "ღ": "gh", "ყ": "q", "შ": "sh", "ჩ": "ch", "ც": "ts", "ძ": "dz",
    "წ": "ts", "ჭ": "ch", "ხ": "kh", "ჯ": "j", "ჰ": "h",
}


def _translit_ka_to_latin(text: str) -> str:
    return "".join(_KA_TO_LATIN.get(ch, ch) for ch in text)


_LATIN_DIGRAPHS_TO_KA = (
    ("dz", "ძ"), ("ts", "ც"), ("ch", "ჩ"), ("sh", "შ"),
    ("gh", "ღ"), ("kh", "ხ"), ("zh", "ჟ"), ("ph", "ფ"), ("th", "თ"),
)
_LATIN_SINGLE_TO_KA = {
    "a": "ა", "b": "ბ", "g": "გ", "d": "დ", "e": "ე", "v": "ვ", "z": "ზ",
    "t": "თ", "i": "ი", "k": "კ", "l": "ლ", "m": "მ", "n": "ნ", "o": "ო",
    "p": "პ", "r": "რ", "s": "ს", "u": "უ", "f": "ფ", "q": "ქ", "j": "ჯ",
    "h": "ჰ", "c": "ც", "w": "ვ", "y": "ყ", "x": "ხ",
}


def _translit_latin_to_ka(text: str) -> str:
    s = text.lower()
    out: list[str] = []
    i = 0
    while i < len(s):
        matched = False
        if i + 1 < len(s):
            pair = s[i : i + 2]
            for lat, ka in _LATIN_DIGRAPHS_TO_KA:
                if pair == lat:
                    out.append(ka)
                    i += 2
                    matched = True
                    break
        if not matched:
            out.append(_LATIN_SINGLE_TO_KA.get(s[i], s[i]))
            i += 1
    return "".join(out)


def _expand_code_candidates(candidates: list[str]) -> list[str]:
    """
    Deterministically expand spoken code candidates into mechanical spacing/hyphen/script variants
    before exact cryptographic PQ lookup (HMAC-SHA3-512 + scrypt-512).
    Handles:
      - 'tbilisi2026' <-> 'tbilisi-2026'
      - 'tbilisi-voice-13-e-1' -> 'tbilisi-voice-13e1'
      - 'amber-cedar-origami-48-20' -> 'amber-cedar-origami-4820'
      - 'თბილისი-2026' <-> 'tbilisi-2026' (bidirectional Georgian <-> Latin!)
    """
    out: list[str] = []
    seen: set[str] = set()

    def push(val: str) -> None:
        n = normalize_agent_code(val)
        if len(n) >= 4 and n not in seen:
            seen.add(n)
            out.append(n)

    for raw in candidates:
        base = normalize_agent_code(raw)
        if len(base) < 4:
            continue
        push(base)
        # Split letter/digit boundary: tbilisi2026 -> tbilisi-2026
        split_ld = re.sub(r"([a-z\u10d0-\u10fa])([0-9])", r"\1-\2", base)
        split_ld = re.sub(r"([0-9])([a-z\u10d0-\u10fa])", r"\1-\2", split_ld)
        push(split_ld)
        # Join trailing short digit/alphanumeric segments: 48-20 -> 4820, 13-e-1 -> 13e1
        parts = base.split("-")
        if len(parts) >= 2:
            tail_idx = len(parts)
            while tail_idx > 1 and (parts[tail_idx - 1].isdigit() or len(parts[tail_idx - 1]) <= 2):
                tail_idx -= 1
            if tail_idx < len(parts) - 1:
                joined_tail = parts[:tail_idx] + ["".join(parts[tail_idx:])]
                push("-".join(joined_tail))
            if parts[-1].isdigit():
                push("-".join(parts[:-2] + [parts[-2] + parts[-1]]) if len(parts) >= 2 else base)
        # Strip all hyphens
        push(base.replace("-", ""))
        # Bidirectional Georgian <-> Latin transliteration
        has_ka = any("\u10d0" <= ch <= "\u10fa" for ch in base)
        has_lat = any("a" <= ch <= "z" for ch in base)
        if has_ka:
            lat = _translit_ka_to_latin(base)
            push(lat)
            push(lat.replace("-", ""))
        if has_lat:
            ka = _translit_latin_to_ka(base)
            push(ka)
            push(ka.replace("-", ""))
            # Also handle common Georgian t/k/p variants (თ<->ტ, კ<->ქ)
            if "თ" in ka:
                push(ka.replace("თ", "ტ"))
            if "კ" in ka:
                push(ka.replace("კ", "ქ"))
    return out[:40]


async def _find_user_by_candidate_codes(candidates: list[str]) -> tuple[dict[str, Any] | None, str | None]:
    for norm in _expand_code_candidates(candidates):
        lookup = code_lookup_digest(norm)
        record = await db.get_user_record_by_code_lookup(lookup)
        if not record:
            record = await db.get_user_record_by_code_lookup(legacy_code_lookup_digest(norm))
        if record and verify_agent_code(norm, record["code_hash"]):
            if not is_pq_hash(record["code_hash"]) or record["code_lookup"] != lookup:
                await db.update_user_code(record["id"], lookup, hash_agent_code(norm))
            return record, norm
    return None, None


@app.post("/api/auth/voice-handshake", response_model=VoiceHandshakeResponse)
async def auth_voice_handshake(
    request: Request,
    audio: UploadFile = File(...),
    lang: str | None = Form(default=None),
) -> VoiceHandshakeResponse:
    """
    AI Voice Login Gatekeeper:
    1. Distributed Redis anti-hammer rate limit + progressive failure lockout.
    2. Multi-layer Redis cache (audio SHA3-256 -> transcription + voiceprint; transcript -> AI extraction).
    3. Bilingual Georgian + English `gpt-4o-transcribe` speech understanding.
    4. Real 35-dim acoustic speaker voiceprint extraction & cosine verification (enroll on 1st valid voice login).
    5. Cryptographic PQ code verification + AI gatekeeper decision.
    """
    hint_lang = _req_lang(request, lang)
    is_ka = hint_lang == "ka"
    ip = _client_ip(request)

    allowed, retry_after = await guard_cache.check_voice_auth(ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"ძალიან ბევრი ხმოვანი მცდელობაა — სცადე {retry_after} წამში."
                if is_ka
                else f"Too many voice login attempts — try again in {retry_after}s."
            ),
            headers={"Retry-After": str(retry_after)},
        )

    data = await audio.read()
    if not data or len(data) < 400:
        raise HTTPException(
            status_code=400,
            detail="ხმა ვერ ჩაიწერა — სცადე თავიდან." if is_ka else "No voice audio captured — try speaking again.",
        )
    if len(data) > 4 * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail="ხმოვანი ჩანაწერი ძალიან დიდია (მაქს. 4MB)." if is_ka else "Voice clip too large (4MB max).",
        )

    # Layer 1 Cache: identical audio clip -> skip OpenAI transcription & DSP completely
    audio_cache_key = f"vauth3:aud:{hint_lang}:{sha3_key(data)}"
    cached_audio = await guard_cache.cache_get(audio_cache_key)
    cache_hit = False

    if cached_audio is not None:
        cache_hit = True
        transcript = str(cached_audio.get("transcript") or "")
        detected_lang = "ka" if cached_audio.get("detected_lang") == "ka" else "en"
        probe_vector = cached_audio.get("voiceprint")
        voiced_sec = float(cached_audio.get("voiced_sec") or 0.0)
    else:
        try:
            tx_task = transcribe_audio_bilingual(
                data,
                audio.content_type or "audio/webm",
                hint_lang=hint_lang,
                context="auth",
            )
            vp_task = asyncio.to_thread(extract_voiceprint, data)
            (transcript, detected_lang), vp_res = await asyncio.gather(tx_task, vp_task)
            probe_vector = vp_res.vector
            voiced_sec = vp_res.voiced_sec
        except Exception as exc:
            logger.exception("Voice handshake processing failed")
            raise HTTPException(
                status_code=502,
                detail="ხმის დამუშავება ვერ მოხერხდა — სცადე თავიდან." if is_ka else f"Voice processing failed: {str(exc)[:120]}",
            )
        await guard_cache.cache_set(
            audio_cache_key,
            {
                "transcript": transcript,
                "detected_lang": detected_lang,
                "voiceprint": probe_vector,
                "voiced_sec": voiced_sec,
            },
            ttl_sec=600,
        )

    resp_lang: str = "ka" if (detected_lang == "ka" or is_ka) else "en"

    if not transcript or len(transcript.strip()) < 2:
        await guard_cache.record_auth_failure(ip)
        return VoiceHandshakeResponse(
            status="unclear_audio",
            agent_reply=(
                "ხმა მკაფიოდ ვერ გავიგე — გთხოვ ცოტა უფრო გარკვევით თქვა შენი კოდი."
                if resp_lang == "ka"
                else "I couldn't hear a clear code — please speak your secret code a little closer to the mic."
            ),
            transcript=transcript,
            detected_language="ka" if resp_lang == "ka" else "en",
            voice_match_status="unavailable",
            cached=cache_hit,
        )

    # Layer 2 Cache: AI spoken-code extraction keyed by transcript hash
    ext_cache_key = f"vauth3:ext:{hint_lang}:{sha3_key(transcript.lower())}"
    cached_ext = await guard_cache.cache_get(ext_cache_key)
    if cached_ext is not None:
        candidate_codes: list[str] = list(cached_ext.get("candidate_codes") or [])
    else:
        extraction = await extract_spoken_code_candidates(transcript, resp_lang)
        candidate_codes = list(extraction.candidate_codes[:8])
        await guard_cache.cache_set(
            ext_cache_key,
            {"candidate_codes": candidate_codes, "intent": extraction.intent},
            ttl_sec=900,
        )

    # Always also include direct deterministic normalization of the raw transcript
    all_candidates = candidate_codes + [transcript]
    record, matched_code = await _find_user_by_candidate_codes(all_candidates)

    if record and matched_code:
        enrolled_samples = await db.get_user_voiceprint_samples(record["id"])
        threshold = voice_match_threshold_for_samples(len(enrolled_samples))
        voice_score: float | None = None
        voice_status: str = "unavailable"

        if probe_vector and voiced_sec >= 0.4:
            if not enrolled_samples:
                # First valid voice login: enroll this owner's speaker voiceprint!
                voice_status = "enrolled"
                voice_score = 1.0
            else:
                voice_score = compare_voiceprints(enrolled_samples, probe_vector)
                voice_status = "verified" if voice_score >= threshold else "mismatch"

        decision = await ai_decide_voice_login(
            code_verified=True,
            voice_match_status=voice_status,  # type: ignore[arg-type]
            voice_score=voice_score,
            threshold=threshold,
            transcript=transcript,
            lang="ka" if resp_lang == "ka" else "en",
            display_name=record["display_name"],
            agent_name=record["agent_name"],
        )

        if decision.allow_login:
            await guard_cache.record_auth_success(ip)
            samples_count = len(enrolled_samples)
            if probe_vector and voiced_sec >= 0.4 and voice_status in ("enrolled", "verified"):
                samples_count = await db.add_user_voiceprint_sample(record["id"], probe_vector)

            raw_token = await _issue_pq_session(record["id"])
            user = UserProfile(
                id=record["id"],
                display_name=record["display_name"],
                agent_name=record["agent_name"],
                crypto_suite=PQ_SUITE_LABEL,
                voice_enrolled=samples_count > 0,
                voice_samples=samples_count,
                created_at=record["created_at"],
            )
            return VoiceHandshakeResponse(
                status="authenticated",
                agent_reply=decision.agent_reply,
                transcript=transcript,
                detected_language="ka" if resp_lang == "ka" else "en",
                voice_match_status=voice_status,  # type: ignore[arg-type]
                voice_score=voice_score,
                cached=cache_hit,
                token=raw_token,
                user=user,
            )

        # Voice mismatch even though code matched!
        await guard_cache.record_auth_failure(ip)
        return VoiceHandshakeResponse(
            status="voice_mismatch",
            agent_reply=decision.agent_reply,
            transcript=transcript,
            detected_language="ka" if resp_lang == "ka" else "en",
            voice_match_status="mismatch",
            voice_score=voice_score,
            cached=cache_hit,
            extracted_code=matched_code,
        )

    # Code did not match any user
    await guard_cache.record_auth_failure(ip)
    best_extracted = normalize_agent_code(candidate_codes[0]) if candidate_codes else normalize_agent_code(transcript)
    decision = await ai_decide_voice_login(
        code_verified=False,
        voice_match_status="unavailable",
        voice_score=None,
        threshold=VOICE_MATCH_THRESHOLD,
        transcript=transcript,
        lang="ka" if resp_lang == "ka" else "en",
    )
    return VoiceHandshakeResponse(
        status="unknown_code",
        agent_reply=decision.agent_reply,
        transcript=transcript,
        detected_language="ka" if resp_lang == "ka" else "en",
        voice_match_status="unavailable",
        cached=cache_hit,
        extracted_code=best_extracted if len(best_extracted) >= 6 else None,
        suggested_code=generate_agent_code(),
    )


@app.post("/api/auth/voiceprint/enroll", response_model=VoiceEnrollResponse)
async def auth_enroll_voiceprint(
    request: Request,
    audio: UploadFile = File(...),
    lang: str | None = Form(default=None),
    user: UserProfile = Depends(get_current_user),
) -> VoiceEnrollResponse:
    """Record or refine the logged-in owner's speaker voiceprint sample."""
    hint_lang = _req_lang(request, lang)
    is_ka = hint_lang == "ka"
    data = await audio.read()
    if not data or len(data) < 400:
        raise HTTPException(
            status_code=400,
            detail="ხმა ვერ ჩაიწერა — ისაუბრე 2-3 წამი." if is_ka else "No voice audio captured — speak for 2–3 seconds.",
        )
    if len(data) > 4 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio clip too large (4MB max)")

    vp_res = await asyncio.to_thread(extract_voiceprint, data)
    if not vp_res.vector or vp_res.voiced_sec < 0.45:
        raise HTTPException(
            status_code=400,
            detail="ჩანაწერი ძალიან მოკლე ან ჩუმია — ისაუბრე გარკვევით 2-3 წამი."
            if is_ka
            else "Voice sample too short or quiet — speak clearly for 2–3 seconds.",
        )

    transcript = ""
    try:
        transcript, _ = await transcribe_audio_bilingual(
            data, audio.content_type or "audio/webm", hint_lang=hint_lang, context="auth"
        )
    except Exception:
        pass

    count = await db.add_user_voiceprint_sample(user.id, vp_res.vector)
    return VoiceEnrollResponse(
        voice_enrolled=True,
        voice_samples=count,
        transcript=transcript,
        agent_reply=(
            f"შენი ხმის ნიმუში შენახულია ({count}/5). აწი ხმით შესვლისას {user.agent_name} გიცნობს!"
            if is_ka
            else f"Your voiceprint sample is saved ({count}/5). {user.agent_name} will recognize your voice at login!"
        ),
    )


@app.delete("/api/auth/voiceprint", response_model=VoiceEnrollResponse)
async def auth_clear_voiceprint(
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> VoiceEnrollResponse:
    is_ka = _req_lang(request) == "ka"
    await db.clear_user_voiceprint(user.id)
    return VoiceEnrollResponse(
        voice_enrolled=False,
        voice_samples=0,
        agent_reply=(
            "ხმის ანაბეჭდი გასუფთავდა — შემდეგ ხმოვან შესვლაზე თავიდან ჩავიწერ."
            if is_ka
            else "Voiceprint cleared — I will enroll your voice fresh on your next voice login."
        ),
    )


# ---------- Living Secret Prompt Auth (Teach Your Agent Your Own Custom AI Lock!) ----------


async def _find_user_by_handle_flexible(raw_handle: str) -> tuple[dict[str, Any] | None, str]:
    norm = normalize_handle(raw_handle)
    if len(norm) < 2:
        return None, norm
    candidates = [norm]
    if any("\u10d0" <= ch <= "\u10fa" for ch in norm):
        candidates.append(normalize_handle(_translit_ka_to_latin(norm)))
    if any("a" <= ch <= "z" for ch in norm):
        ka = normalize_handle(_translit_latin_to_ka(norm))
        candidates.append(ka)
        if "თ" in ka:
            candidates.append(ka.replace("თ", "ტ"))
        if "კ" in ka:
            candidates.append(ka.replace("კ", "ქ"))
    seen: set[str] = set()
    for c in candidates:
        if len(c) < 2 or c in seen:
            continue
        seen.add(c)
        rec = await db.get_user_record_by_handle(c)
        if rec:
            return rec, c
    return None, norm


async def _issue_prompt_challenge(record: dict[str, Any], lang: str) -> tuple[str, str, str]:
    """Generate a fresh server-side challenge and store it in Redis (TTL 5 min)."""
    secret_prompt = decrypt_secret_prompt(str(record["secret_prompt_enc"]))
    mode = str(record.get("secret_prompt_mode") or "direct")
    chal = await generate_gate_challenge(
        secret_prompt=secret_prompt,
        mode=mode,
        display_name=record["display_name"],
        agent_name=record["agent_name"],
        lang=lang,
    )
    challenge_id = f"chal_{uuid.uuid4().hex[:16]}"
    await guard_cache.cache_set(
        f"pchal:{challenge_id}",
        {
            "user_id": record["id"],
            "handle": record["handle"],
            "display_name": record["display_name"],
            "agent_name": record["agent_name"],
            "mode": mode,
            "challenge_message": chal.challenge_message,
            "server_expected_notes": chal.server_expected_notes,
            "attempts": 0,
        },
        ttl_sec=300,
    )
    return challenge_id, chal.challenge_message, mode


@app.post("/api/auth/prompt/register", response_model=AwakenAgentResponse)
async def auth_prompt_register(
    payload: PromptRegisterRequest,
    request: Request,
) -> AwakenAgentResponse:
    """Create a private agent protected by the user's own custom Living Secret Prompt."""
    lang = _req_lang(request, payload.lang, payload.secret_prompt)
    is_ka = lang == "ka"
    ip = _client_ip(request)
    allowed, retry_after = await guard_cache.check_voice_awaken(ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"ძალიან ბევრი ახალი აგენტი შეიქმნა — სცადე {retry_after} წამში."
                if is_ka
                else f"Too many accounts created — try again in {retry_after}s."
            ),
            headers={"Retry-After": str(retry_after)},
        )

    handle = normalize_handle(payload.handle)
    if len(handle) < 2:
        raise HTTPException(
            status_code=400,
            detail="სახელი/ჰენდლი მინიმუმ 2 სიმბოლო უნდა იყოს." if is_ka else "Handle must be at least 2 characters.",
        )

    if await db.get_user_record_by_handle(handle):
        raise HTTPException(
            status_code=409,
            detail=(
                f"@{handle} უკვე დაკავებულია — აირჩიე სხვა სახელი ან შედი ამ სახელით."
                if is_ka
                else f"@{handle} is already taken — pick another handle or knock to unlock it."
            ),
        )

    rule_text = payload.secret_prompt.strip()
    classification = await classify_secret_prompt(rule_text, lang)
    if not classification.is_valid:
        raise HTTPException(
            status_code=400,
            detail=(
                "საიდუმლო წესი ცოტა უფრო მკაფიო უნდა იყოს — მაგალითად, რა უნდა თქვა ან რაზე გიპასუხო."
                if is_ka
                else "Please make your secret lock rule a bit clearer (e.g. a secret greeting, personal fact, or riddle rule)."
            ),
        )

    backup_code = generate_agent_code()
    lookup = code_lookup_digest(backup_code)
    display_name = payload.display_name.strip() or handle
    agent_name = payload.agent_name.strip() or "Atlas"

    user = await db.create_user(
        display_name=display_name,
        agent_name=agent_name,
        code_lookup=lookup,
        code_hash=hash_agent_code(backup_code),
        handle=handle,
        secret_prompt_enc=encrypt_secret_prompt(rule_text),
        secret_prompt_mode=classification.mode,
    )
    raw_token = await _issue_pq_session(user.id)
    await guard_cache.record_auth_success(ip)

    return AwakenAgentResponse(
        token=raw_token,
        user=user,
        agent_code=backup_code,
        saved_secret_prompt=rule_text,
        agent_reply=(
            f"@{handle} მზადაა! {agent_name} დაიმახსოვრა შენი AI საიდუმლო წესი ({classification.summary_hint}). აწი მხოლოდ შენ შეგიძლია შეხვიდე."
            if is_ka
            else f"@{handle} is live! {agent_name} memorized your custom AI lock ({classification.summary_hint}). Only you can pass it."
        ),
        detected_language="ka" if is_ka else "en",
    )


@app.post("/api/auth/prompt/voice-register", response_model=AwakenAgentResponse)
async def auth_prompt_voice_register(
    request: Request,
    audio: UploadFile = File(...),
    lang: str | None = Form(default=None),
) -> AwakenAgentResponse:
    """Speak your name and your custom AI login rule to create your Living Secret Prompt agent with zero typing!"""
    hint_lang = _req_lang(request, lang)
    is_ka_hint = hint_lang == "ka"
    ip = _client_ip(request)
    allowed, retry_after = await guard_cache.check_voice_awaken(ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"ძალიან ბევრი მცდელობაა — სცადე {retry_after} წამში."
                if is_ka_hint
                else f"Too many attempts — try again in {retry_after}s."
            ),
            headers={"Retry-After": str(retry_after)},
        )

    data = await audio.read()
    if not data or len(data) < 400:
        raise HTTPException(
            status_code=400,
            detail="ხმა ვერ ჩაიწერა — ისაუბრე 2-3 წამი." if is_ka_hint else "No audio captured — speak for 2–3 seconds.",
        )
    if len(data) > 4 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Voice clip too large (4MB max)")

    transcript, detected_lang = await transcribe_audio_bilingual(
        data,
        audio.content_type or "audio/webm",
        hint_lang=hint_lang,
        context="auth",
    )
    resp_lang = "ka" if (detected_lang == "ka" or is_ka_hint) else "en"
    is_ka = resp_lang == "ka"
    if not transcript or len(transcript.strip()) < 6:
        raise HTTPException(
            status_code=400,
            detail="ხმა მკაფიოდ ვერ გავიგე — თქვი შენი სახელი და შესვლის საიდუმლო წესი."
            if is_ka
            else "Couldn't hear clearly — say your name and your custom login rule.",
        )

    extracted = await extract_voice_prompt_setup(transcript, resp_lang)
    rule_text = (extracted.secret_prompt or transcript).strip()
    classification = await classify_secret_prompt(rule_text, resp_lang)
    if not classification.is_valid:
        raise HTTPException(
            status_code=400,
            detail="გთხოვ უფრო მკაფიოდ თქვა საიდუმლო წესი (მაგ. „შემომიშვი თუ ქართულად მოგესალმები და ყავას ვახსენებ“)."
            if is_ka
            else "Please state a clear custom login rule (e.g. 'only let me in if I greet you in Georgian and mention coffee').",
        )

    display_name = (extracted.display_name or "").strip()[:60] or ("დირექტორი" if is_ka else "Director")
    agent_name = (extracted.agent_name or "").strip()[:40] or "Atlas"
    base_handle = normalize_handle(extracted.handle or display_name or "user")
    if len(base_handle) < 2:
        base_handle = f"agent-{uuid.uuid4().hex[:4]}"
    handle = base_handle
    if await db.get_user_record_by_handle(handle):
        handle = f"{base_handle}-{uuid.uuid4().hex[:3]}"

    backup_code = generate_agent_code()
    lookup = code_lookup_digest(backup_code)
    user = await db.create_user(
        display_name=display_name,
        agent_name=agent_name,
        code_lookup=lookup,
        code_hash=hash_agent_code(backup_code),
        handle=handle,
        secret_prompt_enc=encrypt_secret_prompt(rule_text),
        secret_prompt_mode=classification.mode,
    )
    raw_token = await _issue_pq_session(user.id)
    await guard_cache.record_auth_success(ip)

    return AwakenAgentResponse(
        token=raw_token,
        user=user,
        agent_code=backup_code,
        transcript=transcript,
        saved_secret_prompt=rule_text,
        detected_language="ka" if is_ka else "en",
        agent_reply=(
            f"@{handle} შექმნილია! {agent_name} დაიმახსოვრა შენი საიდუმლო წესი ({classification.summary_hint})."
            if is_ka
            else f"@{handle} created! {agent_name} memorized your Living Secret Prompt ({classification.summary_hint})."
        ),
    )


@app.post("/api/auth/prompt/knock", response_model=PromptKnockResponse)
async def auth_prompt_knock(
    payload: PromptKnockRequest,
    request: Request,
) -> PromptKnockResponse:
    """Knock on your agent's door using your @handle — agent responds with a dynamic zero-leak challenge."""
    lang = _req_lang(request, payload.lang, payload.handle)
    is_ka = lang == "ka"
    ip = _client_ip(request)
    norm_h = normalize_handle(payload.handle)

    allowed, retry_after = await guard_cache.check_prompt_knock(ip, norm_h or "anon")
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"ძალიან ბევრი მცდელობაა — სცადე {retry_after} წამში."
                if is_ka
                else f"Too many knocks — wait {retry_after}s."
            ),
            headers={"Retry-After": str(retry_after)},
        )

    record, matched_handle = await _find_user_by_handle_flexible(payload.handle)
    if not record:
        return PromptKnockResponse(
            status="unknown_handle",
            handle=norm_h,
            agent_reply=(
                f"@{norm_h} ჯერ არ არსებობს. გინდა შევქმნათ ახალი აგენტი შენი AI საიდუმლო წესით?"
                if is_ka
                else f"@{norm_h} doesn't exist yet. Want to teach a brand-new agent your custom AI lock?"
            ),
        )

    if not record.get("secret_prompt_enc"):
        return PromptKnockResponse(
            status="no_prompt_set",
            handle=matched_handle,
            display_name=record["display_name"],
            agent_name=record["agent_name"],
            agent_reply=(
                "ამ ანგარიშზე AI საიდუმლო წესი ჯერ არ არის დაყენებული — შედი სარეზერვო კოდით და დააყენე მენიუდან."
                if is_ka
                else "This account hasn't set a Living Secret Prompt yet — unlock with your backup key and set one in the menu."
            ),
        )

    challenge_id, challenge_msg, mode = await _issue_prompt_challenge(record, lang)
    return PromptKnockResponse(
        status="challenge_ready",
        challenge_id=challenge_id,
        handle=matched_handle,
        display_name=record["display_name"],
        agent_name=record["agent_name"],
        challenge_message=challenge_msg,
        mode="challenge" if mode == "challenge" else "direct",
        agent_reply=challenge_msg,
    )


async def _evaluate_prompt_attempt(
    challenge_id: str,
    attempt_text: str,
    ip: str,
    lang: str,
    transcript: str = "",
) -> PromptVerifyResponse:
    is_ka = lang == "ka"
    chal_key = f"pchal:{challenge_id}"
    chal_data = await guard_cache.cache_get(chal_key)
    if not chal_data:
        return PromptVerifyResponse(
            status="expired",
            transcript=transcript,
            agent_reply=(
                "გამოწვევის დრო ამოიწურა — დააკაკუნე თავიდან."
                if is_ka
                else "That challenge expired — knock again for a fresh one."
            ),
        )

    handle = str(chal_data.get("handle") or "anon")
    allowed, retry_after = await guard_cache.check_prompt_verify(ip, handle)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"ძალიან ბევრი მცდელობაა — სცადე {retry_after} წამში."
                if is_ka
                else f"Too many login attempts — wait {retry_after}s."
            ),
            headers={"Retry-After": str(retry_after)},
        )

    record = await db.get_user_record_by_handle(handle)
    if not record or not record.get("secret_prompt_enc"):
        await guard_cache.cache_delete(chal_key)
        return PromptVerifyResponse(
            status="expired",
            transcript=transcript,
            agent_reply="Session challenge invalid — knock again.",
        )

    secret_prompt = decrypt_secret_prompt(str(record["secret_prompt_enc"]))
    verdict = await judge_secret_prompt_attempt(
        secret_prompt=secret_prompt,
        challenge_message=str(chal_data.get("challenge_message") or ""),
        server_expected_notes=str(chal_data.get("server_expected_notes") or ""),
        user_attempt=attempt_text,
        display_name=record["display_name"],
        agent_name=record["agent_name"],
        lang=lang,
    )

    # Always consume the single-use challenge to prevent replay attacks!
    await guard_cache.cache_delete(chal_key)

    if verdict.allow_login and not verdict.injection_detected:
        await guard_cache.record_auth_success(ip)
        raw_token = await _issue_pq_session(record["id"])
        user = db._row_to_user(record)
        return PromptVerifyResponse(
            status="authenticated",
            agent_reply=verdict.agent_reply,
            transcript=transcript,
            injection_detected=False,
            token=raw_token,
            user=user,
        )

    await guard_cache.record_auth_failure(ip)
    # Issue a fresh challenge right away so the owner can retry cleanly without re-knocking
    next_id, next_msg, _ = await _issue_prompt_challenge(record, lang)
    return PromptVerifyResponse(
        status="denied",
        agent_reply=verdict.agent_reply,
        transcript=transcript,
        injection_detected=verdict.injection_detected,
        next_challenge_id=next_id,
        next_challenge_message=next_msg,
    )


@app.post("/api/auth/prompt/verify", response_model=PromptVerifyResponse)
async def auth_prompt_verify(
    payload: PromptVerifyRequest,
    request: Request,
) -> PromptVerifyResponse:
    """Verify a typed answer against the owner's Living Secret Prompt."""
    lang = _req_lang(request, payload.lang, payload.attempt)
    return await _evaluate_prompt_attempt(
        payload.challenge_id,
        payload.attempt.strip(),
        _client_ip(request),
        lang,
    )


@app.post("/api/auth/prompt/verify-voice", response_model=PromptVerifyResponse)
async def auth_prompt_verify_voice(
    request: Request,
    challenge_id: str = Form(...),
    audio: UploadFile = File(...),
    lang: str | None = Form(default=None),
) -> PromptVerifyResponse:
    """Verify a spoken answer (Georgian or English) against the owner's Living Secret Prompt."""
    hint_lang = _req_lang(request, lang)
    is_ka = hint_lang == "ka"
    data = await audio.read()
    if not data or len(data) < 350:
        raise HTTPException(
            status_code=400,
            detail="ხმა ვერ ჩაიწერა — სცადე თავიდან." if is_ka else "No audio captured — try speaking again.",
        )
    if len(data) > 4 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Voice clip too large (4MB max)")

    # Audio-hash cache avoids duplicate OpenAI transcription cost on double-taps
    cache_key = f"pver:aud:{hint_lang}:{sha3_key(data)}"
    cached = await guard_cache.cache_get(cache_key)
    if cached is not None:
        transcript = str(cached.get("text") or "")
        detected = "ka" if cached.get("lang") == "ka" else "en"
    else:
        transcript, detected = await transcribe_audio_bilingual(
            data,
            audio.content_type or "audio/webm",
            hint_lang=hint_lang,
            context="auth",
        )
        await guard_cache.cache_set(cache_key, {"text": transcript, "lang": detected}, ttl_sec=300)

    if not transcript.strip():
        raise HTTPException(
            status_code=400,
            detail="ხმა ვერ გავიგე — სცადე უფრო გარკვევით თქმა." if is_ka else "Couldn't hear clearly — try speaking again.",
        )

    eff_lang = "ka" if (detected == "ka" or is_ka) else "en"
    return await _evaluate_prompt_attempt(
        challenge_id,
        transcript.strip(),
        _client_ip(request),
        eff_lang,
        transcript=transcript.strip(),
    )


@app.get("/api/auth/prompt", response_model=UpdateSecretPromptResponse)
async def auth_get_secret_prompt(
    user: UserProfile = Depends(get_current_user),
) -> UpdateSecretPromptResponse:
    """Owner-only read of their own decrypted Living Secret Prompt so they can inspect or refine it."""
    rec = await db.get_user_record_by_handle(user.handle) if user.handle else None
    decrypted = ""
    if rec and rec.get("secret_prompt_enc"):
        try:
            decrypted = decrypt_secret_prompt(str(rec["secret_prompt_enc"]))
        except Exception:
            decrypted = ""
    return UpdateSecretPromptResponse(
        handle=user.handle,
        secret_prompt=decrypted,
        secret_prompt_mode=user.secret_prompt_mode,
        summary_hint="",
        agent_reply="",
    )


@app.patch("/api/auth/prompt", response_model=UpdateSecretPromptResponse)
async def auth_update_secret_prompt(
    payload: UpdateSecretPromptRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> UpdateSecretPromptResponse:
    """Update (or set for the first time) your Living Secret Prompt & @handle while logged in."""
    lang = _req_lang(request, payload.lang, payload.secret_prompt)
    is_ka = lang == "ka"
    rule_text = payload.secret_prompt.strip()
    classification = await classify_secret_prompt(rule_text, lang)
    if not classification.is_valid:
        raise HTTPException(
            status_code=400,
            detail="საიდუმლო წესი ცოტა უფრო მკაფიო უნდა იყოს." if is_ka else "Please write a clearer custom login rule.",
        )

    next_handle: str | None = None
    if payload.handle and payload.handle.strip():
        next_handle = normalize_handle(payload.handle)
        if len(next_handle) < 2:
            raise HTTPException(status_code=400, detail="Handle must be at least 2 characters.")
        existing = await db.get_user_record_by_handle(next_handle)
        if existing and existing["id"] != user.id:
            raise HTTPException(
                status_code=409,
                detail=f"@{next_handle} უკვე დაკავებულია." if is_ka else f"@{next_handle} is already taken.",
            )

    updated = await db.update_user_secret_prompt(
        user.id,
        secret_prompt_enc=encrypt_secret_prompt(rule_text),
        secret_prompt_mode=classification.mode,
        handle=next_handle,
    )
    final_handle = updated.handle if updated else user.handle
    return UpdateSecretPromptResponse(
        handle=final_handle,
        secret_prompt=rule_text,
        secret_prompt_mode=classification.mode,
        summary_hint=classification.summary_hint,
        agent_reply=(
            f"შენი AI საიდუმლო წესი განახლდა ({classification.summary_hint})!"
            if is_ka
            else f"Your Living Secret Prompt is updated ({classification.summary_hint})!"
        ),
    )


@app.post("/api/auth/awaken", response_model=AwakenAgentResponse)
async def auth_awaken(payload: AwakenAgentRequest, request: Request) -> AwakenAgentResponse:
    """Wake a brand-new private agent and mint a memorable Agent Code (or claim a custom passphrase)."""
    lang = _req_lang(request, payload.lang, payload.display_name)
    is_ka = lang == "ka"
    ip = _client_ip(request)
    if not handshake_limiter.allow(f"awaken:{ip}"):
        raise HTTPException(
            status_code=429,
            detail="ძალიან ბევრი ახალი აგენტი შეიქმნა. დაელოდე 1 წუთს." if is_ka else "Too many new agents awakened. Wait a minute.",
        )

    if payload.custom_code and payload.custom_code.strip():
        agent_code = normalize_agent_code(payload.custom_code)
        if len(agent_code) < 6:
            raise HTTPException(
                status_code=400,
                detail="კოდი მინიმუმ 6 სიმბოლო უნდა იყოს." if is_ka else "Your secret agent code should be at least 6 characters (e.g., two words + a number).",
            )
    else:
        agent_code = generate_agent_code()

    lookup = code_lookup_digest(agent_code)
    existing = await db.get_user_record_by_code_lookup(lookup)
    if existing:
        raise HTTPException(
            status_code=409,
            detail="ეს კოდი უკვე დაკავებულია. სცადე სხვა ფრაზა." if is_ka else "That secret code is already claimed. Try another phrase or let me mint a unique one.",
        )

    display_name = payload.display_name.strip() or ("დირექტორი" if is_ka else "Director")
    agent_name = payload.agent_name.strip() or "Atlas"
    user = await db.create_user(
        display_name=display_name,
        agent_name=agent_name,
        code_lookup=lookup,
        code_hash=hash_agent_code(agent_code),
    )
    raw_token = await _issue_pq_session(user.id)

    return AwakenAgentResponse(
        token=raw_token,
        user=user,
        agent_code=agent_code,
        agent_reply=(
            f"{agent_name} გაღვიძებულია და დაცულია პოსტ-კვანტური კრიპტოგრაფიით (ML-DSA-65 + SHA3-512). შეინახე ეს კოდი სცენის გასახსნელად."
            if is_ka
            else f"{agent_name} is awake and protected with post-quantum cryptography (ML-DSA-65 + SHA3-512). Keep this code to unlock your stage anytime."
        ),
        detected_language="ka" if is_ka else "en",
    )


@app.post("/api/auth/voice-awaken", response_model=AwakenAgentResponse)
async def auth_voice_awaken(
    request: Request,
    audio: UploadFile = File(...),
    lang: str | None = Form(default=None),
) -> AwakenAgentResponse:
    """
    Zero-typing voice onboarding:
    User simply speaks their name, desired agent name, and optional secret code in Georgian or English.
    Backend transcribes via `gpt-4o-transcribe`, extracts their 35-dim speaker voiceprint IMMEDIATELY
    during account creation, mints/claims their PQ secret code, and returns a live ML-DSA-65 session!
    Protected by Redis anti-hammer rate limiting & audio-hash caching.
    """
    hint_lang = _req_lang(request, lang)
    is_ka_hint = hint_lang == "ka"
    ip = _client_ip(request)

    allowed, retry_after = await guard_cache.check_voice_awaken(ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"ძალიან ბევრი ახალი აგენტი შეიქმნა — სცადე {retry_after} წამში."
                if is_ka_hint
                else f"Too many voice account creations — try again in {retry_after}s."
            ),
            headers={"Retry-After": str(retry_after)},
        )

    data = await audio.read()
    if not data or len(data) < 400:
        raise HTTPException(
            status_code=400,
            detail="ხმა ვერ ჩაიწერა — ისაუბრე 2-3 წამი." if is_ka_hint else "No voice audio captured — speak for 2–3 seconds.",
        )
    if len(data) > 4 * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail="ხმოვანი ჩანაწერი ძალიან დიდია (მაქს. 4MB)." if is_ka_hint else "Voice clip too large (4MB max).",
        )

    # Audio-hash cache prevents double-tap duplicate OpenAI transcription calls
    audio_cache_key = f"vawaken:aud:{hint_lang}:{sha3_key(data)}"
    cached_audio = await guard_cache.cache_get(audio_cache_key)
    if cached_audio is not None:
        transcript = str(cached_audio.get("transcript") or "")
        detected_lang = "ka" if cached_audio.get("detected_lang") == "ka" else "en"
        vp_vector = cached_audio.get("voiceprint")
        voiced_sec = float(cached_audio.get("voiced_sec") or 0.0)
    else:
        try:
            tx_task = transcribe_audio_bilingual(
                data,
                audio.content_type or "audio/webm",
                hint_lang=hint_lang,
                context="auth",
            )
            vp_task = asyncio.to_thread(extract_voiceprint, data)
            (transcript, detected_lang), vp_res = await asyncio.gather(tx_task, vp_task)
            vp_vector = vp_res.vector
            voiced_sec = vp_res.voiced_sec
        except Exception as exc:
            logger.exception("Voice awaken processing failed")
            raise HTTPException(
                status_code=502,
                detail="ხმის დამუშავება ვერ მოხერხდა — სცადე თავიდან."
                if is_ka_hint
                else f"Voice onboarding failed: {str(exc)[:120]}",
            )
        await guard_cache.cache_set(
            audio_cache_key,
            {
                "transcript": transcript,
                "detected_lang": detected_lang,
                "voiceprint": vp_vector,
                "voiced_sec": voiced_sec,
            },
            ttl_sec=600,
        )

    resp_lang = "ka" if (detected_lang == "ka" or is_ka_hint) else "en"
    is_ka = resp_lang == "ka"

    if not transcript or len(transcript.strip()) < 2:
        raise HTTPException(
            status_code=400,
            detail="ხმა მკაფიოდ ვერ გავიგე — თქვი შენი სახელი და სასურველი კოდი."
            if is_ka
            else "I couldn't hear you clearly — say your name and (optionally) your secret code.",
        )

    profile = await extract_spoken_awaken_profile(transcript, resp_lang)
    display_name = (profile.display_name or "").strip()[:60] or ("დირექტორი" if is_ka else "Director")
    agent_name = (profile.agent_name or "").strip()[:40] or "Atlas"

    if profile.custom_code and len(normalize_agent_code(profile.custom_code)) >= 6:
        agent_code = normalize_agent_code(profile.custom_code)
    else:
        agent_code = generate_agent_code()

    lookup = code_lookup_digest(agent_code)
    existing = await db.get_user_record_by_code_lookup(lookup)
    if existing:
        raise HTTPException(
            status_code=409,
            detail=(
                f"კოდი „{agent_code}“ უკვე დაკავებულია — სცადე სხვა ფრაზა ან ციფრი დაამატე."
                if is_ka
                else f"The code “{agent_code}” is already claimed — try adding a number or saying another phrase."
            ),
        )

    user = await db.create_user(
        display_name=display_name,
        agent_name=agent_name,
        code_lookup=lookup,
        code_hash=hash_agent_code(agent_code),
    )

    # Enroll their speaker voiceprint RIGHT AWAY during account creation!
    samples_count = 0
    if vp_vector and voiced_sec >= 0.35:
        samples_count = await db.add_user_voiceprint_sample(user.id, vp_vector)
        user = UserProfile(
            id=user.id,
            display_name=user.display_name,
            agent_name=user.agent_name,
            crypto_suite=PQ_SUITE_LABEL,
            voice_enrolled=samples_count > 0,
            voice_samples=samples_count,
            created_at=user.created_at,
        )

    raw_token = await _issue_pq_session(user.id)
    await guard_cache.record_auth_success(ip)

    if samples_count > 0:
        reply = (
            f"გამარჯობა, {display_name}! {agent_name} გაღვიძებულია და შენი ხმის ანაბეჭდი უკვე დამახსოვრებულია (PQ-დაცული)."
            if is_ka
            else f"Welcome, {display_name}! {agent_name} is awake and your speaker voiceprint is already enrolled (PQ-protected)."
        )
    else:
        reply = (
            f"გამარჯობა, {display_name}! {agent_name} გაღვიძებულია (PQ-დაცული). შეინახე ეს კოდი სცენის გასახსნელად."
            if is_ka
            else f"Welcome, {display_name}! {agent_name} is awake (PQ-protected). Keep this code to unlock your stage anytime."
        )

    return AwakenAgentResponse(
        token=raw_token,
        user=user,
        agent_code=agent_code,
        agent_reply=reply,
        transcript=transcript,
        detected_language="ka" if is_ka else "en",
    )


@app.get("/api/auth/me", response_model=UserProfile)
async def auth_me(user: UserProfile = Depends(get_current_user)) -> UserProfile:
    return user


@app.post("/api/auth/rotate", response_model=RotateCodeResponse)
async def auth_rotate_code(
    payload: RotateCodeRequest,
    user: UserProfile = Depends(get_current_user),
) -> RotateCodeResponse:
    if payload.custom_code and payload.custom_code.strip():
        new_code = normalize_agent_code(payload.custom_code)
        if len(new_code) < 6:
            raise HTTPException(status_code=400, detail="New code must be at least 6 characters.")
    else:
        new_code = generate_agent_code()

    lookup = code_lookup_digest(new_code)
    existing = await db.get_user_record_by_code_lookup(lookup)
    if existing and existing["id"] != user.id:
        raise HTTPException(status_code=409, detail="That code is already in use. Pick another.")

    await db.update_user_code(user.id, lookup, hash_agent_code(new_code))
    return RotateCodeResponse(
        agent_code=new_code,
        agent_reply=f"Done — your old code is retired. Tell {user.agent_name} this new code next time.",
    )


@app.post("/api/auth/lock")
async def auth_lock(request: Request) -> dict[str, bool]:
    raw = _extract_raw_token(request)
    if raw:
        await db.delete_session(hash_session_token(raw))
    return {"locked": True}


# ---------- Private Per-User Living Stage Endpoints ----------


def _build_billing_card(
    wallet: TokenWallet,
    user: UserProfile,
    *,
    reason: str,
    pending_intent: str | None = None,
    lang: str = "en",
) -> BillingCardPayload:
    is_ka = lang == "ka"
    packs = [BillingPackOption.model_validate(pack_to_dict(p, lang=lang)) for p in TOKEN_PACKS.values()]
    if reason == "depleted":
        headline = (
            f"{user.agent_name}-ს საწვავი სჭირდება გასაგრძელებლად"
            if is_ka
            else f"{user.agent_name} needs fuel to keep working"
        )
        note = (
            f"შენი {wallet.plan_tier} პაკეტის ყველა {wallet.tokens_limit:,} ტოკენი ამოიწურა. "
            f"აირჩიე საქართველოს ბანკის (BOG) შევსების პაკეტი და გადახდისთანავე ავტომატურად გავაგრძელებ შენს საქმეს."
            if is_ka
            else (
                f"You've used all {wallet.tokens_limit:,} tokens on your {wallet.plan_tier} plan. "
                f"Pick a Bank of Georgia (BOG) token refill below — the second it clears, I'll automatically run your goal."
            )
        )
    else:
        headline = (
            f"შეავსე {user.agent_name}-ის ტოკენები საქართველოს ბანკით"
            if is_ka
            else f"Refuel {user.agent_name} via Bank of Georgia"
        )
        note = (
            f"დარჩენილია {wallet.tokens_remaining:,} / {wallet.tokens_limit:,} ტოკენი "
            f"(გამოყენებულია {wallet.pct_used:.0f}%). აირჩიე პაკეტი და გადაიხადე BOG-ით."
            if is_ka
            else (
                f"You have {wallet.tokens_remaining:,} of {wallet.tokens_limit:,} tokens left "
                f"({wallet.pct_used:.0f}% used on {wallet.plan_tier}). Tap a pack to check out seamlessly with BOG."
            )
        )
    return BillingCardPayload(
        headline=headline,
        agent_note=note,
        reason=reason,  # type: ignore[arg-type]
        pending_intent=pending_intent,
        tokens_used=wallet.tokens_used,
        tokens_limit=wallet.tokens_limit,
        tokens_remaining=wallet.tokens_remaining,
        bog_mode=wallet.bog_mode,
        saved_card=wallet.saved_card,
        packs=packs,
    )


async def _spawn_billing_goal(
    user: UserProfile,
    wallet: TokenWallet,
    *,
    reason: str,
    raw_intent: str,
    pending_intent: str | None = None,
    lang: str = "en",
) -> GoalResponse:
    card = _build_billing_card(wallet, user, reason=reason, pending_intent=pending_intent, lang=lang)
    goal = await db.create_goal(
        user_id=user.id,
        raw_intent=raw_intent,
        autonomy="prep",
        attachments=[],
    )
    updated = await db.update_goal(
        goal.id,
        title="ტოკენების შევსება (BOG)" if lang == "ka" else "Refuel Agent Tokens (BOG)",
        status="needs_call",
        card=card.model_dump(),
        clear_current_step=True,
    )
    assert updated is not None
    act = await db.add_activity(
        user.id,
        updated.id,
        "მომზადდა საქართველოს ბანკის (BOG) შევსების ბარათი"
        if lang == "ka"
        else "Prepared Bank of Georgia (BOG) agentic refill card",
        "card",
    )
    await event_bus.publish(user.id, "goal.updated", updated.model_dump(mode="json"))
    await event_bus.publish(user.id, "agent.step", act.model_dump(mode="json"))
    return updated


async def _finalize_paid_order(
    order_id: str,
    *,
    receipt: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, TokenWallet | None, GoalResponse | None]:
    row, newly_fulfilled = await db.fulfill_payment_order(order_id)
    if not row:
        return None, None, None

    user_id = str(row["user_id"])

    # If this order armed BOG Card Saving (subscription or 1-click card), persist the parent_order_id + masked card
    save_mode = row.get("save_card_mode")
    bog_order_id = row.get("bog_order_id")
    if newly_fulfilled and save_mode in ("subscription", "card") and bog_order_id:
        if str(row.get("provider") or "").startswith("bog_sandbox"):
            card_brand, card_mask, card_expiry = "Visa", "•••• 4242", "12/29"
        else:
            card_brand, card_mask, card_expiry = bog_client.extract_card_details(receipt)
        await db.save_user_bog_card(
            user_id,
            parent_order_id=str(bog_order_id),
            mode=str(save_mode),
            plan_id=str(row["plan_id"]) if save_mode == "subscription" else None,
            card_brand=card_brand,
            card_mask=card_mask,
            card_expiry=card_expiry,
            enable_auto_renew=(save_mode == "subscription"),
        )

    wallet = await db.get_token_wallet(user_id)
    resumed_goal: GoalResponse | None = None

    if newly_fulfilled:
        await event_bus.publish(user_id, "tokens.updated", wallet.model_dump(mode="json"))
        pack = resolve_pack(str(row["plan_id"]))
        pack_name = pack.name if pack else str(row["plan_id"]).title()
        tokens_added = int(row["tokens_amount"])
        amount_gel = float(row["amount_gel"])

        # Notify via Web Push when an automatic monthly renewal settles in the background
        if row.get("is_auto_renewal"):
            try:
                await push_service.send_to_user(
                    user_id,
                    title=f"✨ Auto-Renewed: {pack_name}",
                    body=f"+{tokens_added:,} tokens credited ({amount_gel:.0f} GEL via saved BOG card).",
                    url="/",
                    tag=f"do-renew-{row['id']}",
                    emit_sse=True,
                )
            except Exception:
                logger.warning("Auto-renewal push failed for order %s", row["id"], exc_info=True)

        # Turn the billing card into a clean Payment Receipt Dossier in Handled
        billing_goal_id = row.get("goal_id")
        if billing_goal_id:
            receipt_items = [
                f"Order ID: {row['id']}",
                f"Pack: {pack_name} (+{tokens_added:,} tokens)",
                f"Amount Paid: {amount_gel:.2f} GEL via {row['provider']}",
                f"Active Balance: {wallet.tokens_remaining:,} / {wallet.tokens_limit:,} tokens",
            ]
            if wallet.saved_card:
                receipt_items.append(
                    f"Saved Card: {wallet.saved_card.brand} {wallet.saved_card.mask}"
                    + (" · Auto-Renew ON" if wallet.auto_renew_enabled else " · 1-Click Ready")
                )
            receipt_artifact = FinalArtifact(
                outcome_title=f"BOG Payment Confirmed · {pack_name}",
                summary=(
                    f"Added +{tokens_added:,} tokens via Bank of Georgia ({amount_gel:.2f} GEL). "
                    f"New balance: {wallet.tokens_remaining:,} tokens ready."
                ),
                sections=[
                    ArtifactSection(
                        heading="Payment Receipt",
                        items=receipt_items,
                    )
                ],
                highlights=[f"+{tokens_added:,} tokens credited instantly"],
                actions=[],
                follow_ups=[
                    FollowUpSuggestion(
                        label="Check my stage & delegate next goal",
                        intent="Plan my top 3 priorities for today",
                        autonomy="prep",
                    )
                ],
            )
            g = await db.update_goal(
                str(billing_goal_id),
                status="handled",
                clear_card=True,
                clear_current_step=True,
                artifact=receipt_artifact.model_dump(),
            )
            act = await db.add_activity(
                user_id,
                str(billing_goal_id),
                f"BOG payment settled: +{tokens_added:,} tokens ({amount_gel:.2f} GEL)",
                "done",
            )
            await event_bus.publish(user_id, "agent.step", act.model_dump(mode="json"))
            if g:
                await event_bus.publish(user_id, "goal.updated", g.model_dump(mode="json"))

        # Auto-resume the user's paused intent if they hit 0 tokens mid-drop!
        pending_intent = row.get("pending_intent")
        if pending_intent and str(pending_intent).strip():
            resumed_goal = await db.create_goal(
                user_id=user_id,
                raw_intent=str(pending_intent).strip(),
                autonomy="prep",
                attachments=[],
            )
            act2 = await db.add_activity(
                user_id,
                resumed_goal.id,
                "Fuel restored — auto-resuming your paused intent!",
                "info",
            )
            await event_bus.publish(user_id, "goal.updated", resumed_goal.model_dump(mode="json"))
            await event_bus.publish(user_id, "agent.step", act2.model_dump(mode="json"))
            _track_task(asyncio.create_task(_run_goal_thread(user_id, resumed_goal)))

    return row, wallet, resumed_goal


@app.get("/api/stage", response_model=StageSnapshotResponse)
async def get_stage(user: UserProfile = Depends(get_current_user)) -> StageSnapshotResponse:
    goals = await db.list_goals(user.id)
    activities = await db.list_activities(user.id, limit=35)
    memories = await db.list_memories(user.id, limit=25)
    wallet = await db.get_token_wallet(user.id)
    calendar_events = await db.list_calendar_events(user.id)
    calendar_prefs = await db.get_or_create_calendar_prefs(user.id)
    notes = await db.list_notes(user.id)
    diet_plans = await db.list_diet_plans(user.id)
    workout_plans = await db.list_workout_plans(user.id)
    briefing = await db.get_latest_morning_briefing(user.id)
    briefing_prefs = await db.get_or_create_briefing_prefs(user.id)
    watchers = await db.list_watchers(user.id)
    return StageSnapshotResponse(
        goals=goals,
        activities=activities,
        memories=memories,
        wallet=wallet,
        calendar_events=calendar_events,
        calendar_prefs=calendar_prefs,
        notes=notes,
        diet_plans=diet_plans,
        workout_plans=workout_plans,
        briefing=briefing,
        briefing_prefs=briefing_prefs,
        watchers=watchers,
        storage_mode=storage.mode,  # type: ignore[arg-type]
    )


# ---------- Agentic Billing & Bank of Georgia (BOG) Payments ----------


@app.get("/api/billing/wallet", response_model=TokenWallet)
async def billing_wallet(user: UserProfile = Depends(get_current_user)) -> TokenWallet:
    return await db.get_token_wallet(user.id)


@app.post("/api/billing/propose", response_model=GoalResponse)
async def billing_propose(
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> GoalResponse:
    """Ask your agent to surface a personalized Bank of Georgia refill card right on your stage."""
    lang = _req_lang(request)
    wallet = await db.get_token_wallet(user.id)
    reason = "depleted" if wallet.tokens_remaining <= 0 else "requested"
    return await _spawn_billing_goal(
        user,
        wallet,
        reason=reason,
        raw_intent="ტოკენების შევსება საქართველოს ბანკით (BOG)"
        if lang == "ka"
        else "Refuel my agent tokens via Bank of Georgia (BOG)",
        lang=lang,
    )


@app.post("/api/billing/checkout", response_model=AgenticCheckoutResponse)
async def billing_checkout(
    payload: AgenticCheckoutRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> AgenticCheckoutResponse:
    lang = _req_lang(request, payload.lang)
    is_ka = lang == "ka"
    pack = resolve_pack(payload.plan_id)
    if not pack:
        raise HTTPException(status_code=400, detail="Unknown token pack")

    order_id = f"bog_{uuid.uuid4().hex[:14]}"
    cfg = get_settings()
    pack_label = pack.name_ka if is_ka else pack.name
    callback_url = f"{cfg.public_api_url.rstrip('/')}/api/billing/bog/callback"
    success_url = f"{cfg.public_web_url.rstrip('/')}/?bog_return=success&order_id={order_id}"
    fail_url = f"{cfg.public_web_url.rstrip('/')}/?bog_return=fail&order_id={order_id}"

    # ---------- PATH A: Instant 1-Click Payment Using Saved BOG Card ----------
    if payload.use_saved_card:
        rec = await db.get_user_bog_billing_record(user.id)
        sub_parent_id = rec.get("bog_sub_parent_order_id") if rec else None
        card_parent_id = rec.get("bog_saved_parent_order_id") if rec else None
        saved_plan_id = rec.get("bog_saved_plan_id") if rec else None
        card_mask = str((rec or {}).get("bog_saved_card_mask") or "••••")

        if not sub_parent_id and not card_parent_id:
            raise HTTPException(
                status_code=400,
                detail="შენახული ბარათი ვერ მოიძებნა." if is_ka else "No saved Bank of Georgia card on file.",
            )

        if cfg.bog_live_enabled:
            # 1) Exact same monthly subscription -> zero-redirect /subscribe charge
            if sub_parent_id and pack.billing_cycle == "monthly" and (not saved_plan_id or saved_plan_id == pack.id):
                try:
                    new_bog_id, charge_data = await bog_client.charge_saved_subscription(
                        str(sub_parent_id),
                        external_order_id=order_id,
                        callback_url=callback_url,
                    )
                except Exception as exc:
                    logger.warning("BOG saved subscription charge failed, falling back: %s", exc)
                    raise HTTPException(
                        status_code=502,
                        detail=(
                            f"შენახული ბარათით ჩამოჭრა ვერ შესრულდა ({str(exc)[:100]}). სცადე ახალი ბარათით გადახდა."
                            if is_ka
                            else f"Saved card charge failed ({str(exc)[:100]}). Try paying with a new card."
                        ),
                    )
                order = await db.create_payment_order(
                    order_id=order_id,
                    user_id=user.id,
                    plan_id=pack.id,
                    tokens_amount=pack.tokens,
                    amount_gel=pack.amount_gel,
                    provider="bog_saved_sub",
                    bog_order_id=new_bog_id or f"sub_{order_id}",
                    goal_id=payload.goal_id,
                    pending_intent=payload.pending_intent,
                )
                # Check if BOG settled synchronously right away
                settled_now = bog_client.is_receipt_paid(charge_data)
                receipt_data = charge_data
                if not settled_now and new_bog_id:
                    await asyncio.sleep(0.8)
                    try:
                        receipt_data = await bog_client.get_order_receipt(new_bog_id)
                        settled_now = bog_client.is_receipt_paid(receipt_data)
                    except Exception:
                        pass

                if settled_now:
                    row, wallet, resumed_goal = await _finalize_paid_order(order_id, receipt=receipt_data)
                    assert row is not None and wallet is not None
                    paid_summary = PaymentOrderSummary(
                        id=row["id"],
                        plan_id=row["plan_id"],
                        tokens_amount=int(row["tokens_amount"]),
                        amount_gel=float(row["amount_gel"]),
                        currency=row["currency"],
                        provider=row["provider"],
                        bog_order_id=row["bog_order_id"],
                        status=row["status"],
                        created_at=row["created_at"],
                        paid_at=row["paid_at"],
                    )
                    return AgenticCheckoutResponse(
                        order=paid_summary,
                        mode="bog_saved_instant",
                        redirect_url=None,
                        save_card_armed=True,
                        wallet=wallet,
                        resumed_goal=resumed_goal,
                        agent_note=(
                            f"⚡ გადახდა შესრულდა 1 დაჭერით ({card_mask})! +{pack.tokens:,} ტოკენი უკვე აქტიურია."
                            if is_ka
                            else f"⚡ Charged instantly via saved card ({card_mask})! +{pack.tokens:,} tokens are live."
                        ),
                    )

                wallet_now = await db.get_token_wallet(user.id)
                return AgenticCheckoutResponse(
                    order=order,
                    mode="bog_saved_instant",
                    redirect_url=None,
                    save_card_armed=True,
                    wallet=wallet_now,
                    agent_note=(
                        f"⚡ შენახული ბარათით ({card_mask}) მოთხოვნა გაგზავნილია — ტოკენები რამდენიმე წამში დაირიცხება."
                        if is_ka
                        else f"⚡ Saved card ({card_mask}) charge submitted — tokens will credit automatically in seconds."
                    ),
                )

            # 2) Variable-amount / different pack charge on saved card (`POST /ecommerce/orders/{parent_order_id}`)
            if card_parent_id:
                try:
                    new_bog_id, opt_redirect, charge_data = await bog_client.charge_saved_card(
                        str(card_parent_id),
                        external_order_id=order_id,
                        amount_gel=pack.amount_gel,
                        product_id=f"do-tokens-{pack.id}",
                        product_title=f"do. {pack_label} (+{pack.tokens:,} tokens)",
                        callback_url=callback_url,
                        success_url=success_url,
                        fail_url=fail_url,
                        lang=lang,
                    )
                except Exception as exc:
                    logger.warning("BOG saved card variable charge failed: %s", exc)
                    raise HTTPException(
                        status_code=502,
                        detail=(
                            f"შენახული ბარათით გადახდა ვერ შესრულდა ({str(exc)[:100]})."
                            if is_ka
                            else f"Saved card payment failed ({str(exc)[:100]})."
                        ),
                    )
                order = await db.create_payment_order(
                    order_id=order_id,
                    user_id=user.id,
                    plan_id=pack.id,
                    tokens_amount=pack.tokens,
                    amount_gel=pack.amount_gel,
                    provider="bog_saved_card",
                    bog_order_id=new_bog_id or f"card_{order_id}",
                    redirect_url=opt_redirect,
                    goal_id=payload.goal_id,
                    pending_intent=payload.pending_intent,
                )
                if opt_redirect:
                    return AgenticCheckoutResponse(
                        order=order,
                        mode="bog_live",
                        redirect_url=opt_redirect,
                        save_card_armed=True,
                        agent_note=(
                            f"შენახული ბარათის ({card_mask}) დადასტურება საქართველოს ბანკში..."
                            if is_ka
                            else f"Confirming saved card ({card_mask}) with Bank of Georgia..."
                        ),
                    )
                settled_now = bog_client.is_receipt_paid(charge_data)
                receipt_data = charge_data
                if not settled_now and new_bog_id:
                    await asyncio.sleep(0.8)
                    try:
                        receipt_data = await bog_client.get_order_receipt(new_bog_id)
                        settled_now = bog_client.is_receipt_paid(receipt_data)
                    except Exception:
                        pass
                if settled_now:
                    row, wallet, resumed_goal = await _finalize_paid_order(order_id, receipt=receipt_data)
                    assert row is not None and wallet is not None
                    paid_summary = PaymentOrderSummary(
                        id=row["id"],
                        plan_id=row["plan_id"],
                        tokens_amount=int(row["tokens_amount"]),
                        amount_gel=float(row["amount_gel"]),
                        currency=row["currency"],
                        provider=row["provider"],
                        bog_order_id=row["bog_order_id"],
                        status=row["status"],
                        created_at=row["created_at"],
                        paid_at=row["paid_at"],
                    )
                    return AgenticCheckoutResponse(
                        order=paid_summary,
                        mode="bog_saved_instant",
                        redirect_url=None,
                        save_card_armed=True,
                        wallet=wallet,
                        resumed_goal=resumed_goal,
                        agent_note=(
                            f"⚡ გადახდა შესრულდა 1 დაჭერით ({card_mask})! +{pack.tokens:,} ტოკენი დაემატა."
                            if is_ka
                            else f"⚡ 1-Click payment succeeded ({card_mask})! +{pack.tokens:,} tokens credited."
                        ),
                    )
                wallet_now = await db.get_token_wallet(user.id)
                return AgenticCheckoutResponse(
                    order=order,
                    mode="bog_saved_instant",
                    redirect_url=None,
                    save_card_armed=True,
                    wallet=wallet_now,
                    agent_note=(
                        f"⚡ შენახული ბარათით ({card_mask}) გადახდა მუშავდება..."
                        if is_ka
                        else f"⚡ Saved card ({card_mask}) payment processing..."
                    ),
                )
            # Saved card exists only as subscription for a DIFFERENT plan -> fall through to standard redirect to bind new plan cleanly
        else:
            # Sandbox instant 1-click saved card settlement!
            await db.create_payment_order(
                order_id=order_id,
                user_id=user.id,
                plan_id=pack.id,
                tokens_amount=pack.tokens,
                amount_gel=pack.amount_gel,
                provider="bog_sandbox_saved",
                bog_order_id=f"sandbox_saved_{order_id}",
                goal_id=payload.goal_id,
                pending_intent=payload.pending_intent,
            )
            row, wallet, resumed_goal = await _finalize_paid_order(order_id)
            assert row is not None and wallet is not None
            paid_summary = PaymentOrderSummary(
                id=row["id"],
                plan_id=row["plan_id"],
                tokens_amount=int(row["tokens_amount"]),
                amount_gel=float(row["amount_gel"]),
                currency=row["currency"],
                provider=row["provider"],
                bog_order_id=row["bog_order_id"],
                status=row["status"],
                created_at=row["created_at"],
                paid_at=row["paid_at"],
            )
            return AgenticCheckoutResponse(
                order=paid_summary,
                mode="bog_saved_instant",
                redirect_url=None,
                save_card_armed=True,
                wallet=wallet,
                resumed_goal=resumed_goal,
                agent_note=(
                    f"⚡ გადახდა შესრულდა 1 დაჭერით ({card_mask})! +{pack.tokens:,} ტოკენი უკვე აქტიურია."
                    if is_ka
                    else f"⚡ 1-Click payment completed via saved card ({card_mask})! +{pack.tokens:,} tokens credited."
                ),
            )

    # ---------- PATH B: First-Time / New Card Checkout (with Optional BOG Card Saving) ----------
    desired_save_mode: Literal["subscription", "card"] | None = None
    if payload.save_card:
        desired_save_mode = "subscription" if pack.billing_cycle == "monthly" else "card"

    if cfg.bog_live_enabled:
        try:
            bog_order_id, redirect_url = await bog_client.create_order(
                external_order_id=order_id,
                amount_gel=pack.amount_gel,
                product_id=f"do-tokens-{pack.id}",
                product_title=f"do. {pack_label} (+{pack.tokens:,} tokens)",
                callback_url=callback_url,
                success_url=success_url,
                fail_url=fail_url,
                lang=lang,
            )
        except Exception as exc:
            logger.exception("BOG order creation failed")
            raise HTTPException(status_code=502, detail=f"Bank of Georgia API error: {str(exc)[:140]}")

        save_card_armed = False
        effective_save_mode: str | None = None
        if desired_save_mode is not None:
            # Arm BOG card-saving BEFORE redirecting; gracefully falls back if merchant doesn't have it enabled yet!
            save_card_armed = await bog_client.save_card_for_order(bog_order_id, mode=desired_save_mode)
            if save_card_armed:
                effective_save_mode = desired_save_mode

        order = await db.create_payment_order(
            order_id=order_id,
            user_id=user.id,
            plan_id=pack.id,
            tokens_amount=pack.tokens,
            amount_gel=pack.amount_gel,
            provider="bog_live",
            bog_order_id=bog_order_id,
            redirect_url=redirect_url,
            goal_id=payload.goal_id,
            pending_intent=payload.pending_intent,
            save_card_mode=effective_save_mode,
        )
        return AgenticCheckoutResponse(
            order=order,
            mode="bog_live",
            redirect_url=redirect_url,
            save_card_armed=save_card_armed,
            agent_note=(
                f"საქართველოს ბანკის გადახდა მზადაა ({pack.amount_gel:.0f} ₾)"
                + (" · ბარათი შეინახება 1-დაჭერით გადახდისთვის." if save_card_armed else ".")
                if is_ka
                else f"Bank of Georgia checkout ready ({pack.amount_gel:.0f} GEL)"
                + (" · Card will be saved for 1-click & auto-renewal." if save_card_armed else ".")
            ),
        )

    # Local dev / Sandbox mode when BOG_CLIENT_ID & BOG_CLIENT_SECRET are not yet configured
    order = await db.create_payment_order(
        order_id=order_id,
        user_id=user.id,
        plan_id=pack.id,
        tokens_amount=pack.tokens,
        amount_gel=pack.amount_gel,
        provider="bog_sandbox",
        bog_order_id=f"sandbox_{order_id}",
        goal_id=payload.goal_id,
        pending_intent=payload.pending_intent,
        save_card_mode=desired_save_mode,
    )
    return AgenticCheckoutResponse(
        order=order,
        mode="bog_sandbox",
        redirect_url=None,
        save_card_armed=bool(desired_save_mode),
        agent_note=(
            f"BOG Sandbox order ready ({pack.amount_gel:.0f} GEL · +{pack.tokens:,} tokens)"
            + (" · Will save Visa •••• 4242 for 1-click pay." if desired_save_mode else ".")
        ),
    )


@app.patch("/api/billing/subscription/auto-renew", response_model=ManageCardResponse)
async def billing_toggle_auto_renew(
    payload: UpdateAutoRenewRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> ManageCardResponse:
    lang = _req_lang(request, payload.lang)
    is_ka = lang == "ka"
    rec = await db.get_user_bog_billing_record(user.id)
    if payload.enabled and (not rec or not rec.get("bog_sub_parent_order_id")):
        raise HTTPException(
            status_code=400,
            detail=(
                "ავტო-განახლებისთვის ჯერ გამოიწერე თვიური პაკეტი შენახული ბარათით."
                if is_ka
                else "Subscribe to a monthly plan with a saved BOG card first to enable auto-renewal."
            ),
        )
    wallet = await db.set_user_auto_renew(user.id, payload.enabled)
    await event_bus.publish(user.id, "tokens.updated", wallet.model_dump(mode="json"))
    reply = (
        ("ავტომატური თვიური განახლება ჩართულია." if payload.enabled else "ავტომატური თვიური განახლება შეჩერებულია.")
        if is_ka
        else ("Automatic monthly renewal enabled." if payload.enabled else "Automatic monthly renewal paused.")
    )
    return ManageCardResponse(wallet=wallet, agent_reply=reply)


@app.delete("/api/billing/saved-card", response_model=ManageCardResponse)
async def billing_delete_saved_card(
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> ManageCardResponse:
    lang = _req_lang(request)
    is_ka = lang == "ka"
    rec = await db.get_user_bog_billing_record(user.id)
    if rec and get_settings().bog_live_enabled:
        for parent_id in {rec.get("bog_sub_parent_order_id"), rec.get("bog_saved_parent_order_id")}:
            if parent_id and not str(parent_id).startswith("sandbox_"):
                await bog_client.delete_saved_card(str(parent_id))

    wallet = await db.clear_user_bog_card(user.id)
    await event_bus.publish(user.id, "tokens.updated", wallet.model_dump(mode="json"))
    reply = (
        "შენახული BOG ბარათი წაიშალა და ავტო-განახლება გამოირთო."
        if is_ka
        else "Saved Bank of Georgia card removed and auto-renewal disabled."
    )
    return ManageCardResponse(wallet=wallet, agent_reply=reply)


@app.post("/api/billing/bog/callback")
async def bog_webhook_callback(request: Request) -> dict[str, bool]:
    """
    Public Bank of Georgia (BOG) asynchronous webhook (`callback_url`).
    Always verifies receipt directly against BOG's receipt API before crediting tokens!
    """
    try:
        body = await request.json()
    except Exception:
        return {"ok": True}

    body_data = body.get("body") if isinstance(body.get("body"), dict) else body
    bog_order_id = str(body_data.get("order_id") or body_data.get("id") or "").strip()
    external_order_id = str(body_data.get("external_order_id") or "").strip()

    order_row = None
    if bog_order_id:
        order_row = await db.get_payment_order_by_bog_id(bog_order_id)
    if not order_row and external_order_id:
        order_row = await db.get_payment_order_record(external_order_id)
    if not order_row:
        return {"ok": True}

    if get_settings().bog_live_enabled and order_row.get("bog_order_id"):
        try:
            receipt = await bog_client.get_order_receipt(str(order_row["bog_order_id"]))
            if bog_client.is_receipt_paid(receipt):
                await _finalize_paid_order(str(order_row["id"]), receipt=receipt)
            else:
                await db.fail_payment_order(str(order_row["id"]))
        except Exception:
            logger.exception("BOG receipt verification failed for %s", order_row["id"])
    return {"ok": True}


@app.post("/api/billing/orders/{order_id}/verify", response_model=BogSandboxCompleteResponse)
async def verify_bog_order(
    order_id: str,
    user: UserProfile = Depends(get_current_user),
) -> BogSandboxCompleteResponse:
    """Called when the user returns from BOG redirect URL to confirm receipt immediately."""
    row = await db.get_payment_order_record(order_id, user.id)
    if not row:
        raise HTTPException(status_code=404, detail="Order not found")

    resumed_goal: GoalResponse | None = None
    if row["status"] == "pending" and row["provider"] in ("bog_live", "bog_saved_sub", "bog_saved_card") and row.get("bog_order_id"):
        try:
            receipt = await bog_client.get_order_receipt(str(row["bog_order_id"]))
            if bog_client.is_receipt_paid(receipt):
                row, _, resumed_goal = await _finalize_paid_order(order_id, receipt=receipt)
            else:
                row = await db.fail_payment_order(order_id)
        except Exception:
            pass

    assert row is not None
    wallet = await db.get_token_wallet(user.id)
    summary = PaymentOrderSummary(
        id=row["id"],
        plan_id=row["plan_id"],
        tokens_amount=int(row["tokens_amount"]),
        amount_gel=float(row["amount_gel"]),
        currency=row["currency"],
        provider=row["provider"],
        bog_order_id=row["bog_order_id"],
        status=row["status"],
        created_at=row["created_at"],
        paid_at=row["paid_at"],
    )
    msg = (
        f"Payment confirmed via Bank of Georgia! +{summary.tokens_amount:,} tokens are live."
        if summary.status == "paid"
        else "Payment did not complete — no tokens charged."
    )
    return BogSandboxCompleteResponse(
        order=summary,
        wallet=wallet,
        resumed_goal=resumed_goal,
        agent_reply=msg,
    )


@app.post("/api/billing/orders/{order_id}/sandbox-complete", response_model=BogSandboxCompleteResponse)
async def bog_sandbox_complete(
    order_id: str,
    payload: BogSandboxCompleteRequest,
    user: UserProfile = Depends(get_current_user),
) -> BogSandboxCompleteResponse:
    """Dev-only BOG Sandbox simulator — disabled automatically once live BOG keys are configured."""
    if get_settings().bog_live_enabled:
        raise HTTPException(status_code=403, detail="Sandbox disabled while live BOG credentials are active.")

    row = await db.get_payment_order_record(order_id, user.id)
    if not row or row["provider"] != "bog_sandbox":
        raise HTTPException(status_code=404, detail="Sandbox order not found")

    resumed_goal: GoalResponse | None = None
    if payload.outcome == "paid":
        row, wallet, resumed_goal = await _finalize_paid_order(order_id)
        assert row is not None and wallet is not None
        reply = f"BOG Sandbox payment confirmed! +{int(row['tokens_amount']):,} tokens credited to your stage."
    else:
        row = await db.fail_payment_order(order_id)
        assert row is not None
        wallet = await db.get_token_wallet(user.id)
        reply = "BOG Sandbox payment cancelled — you can pick another pack anytime."

    summary = PaymentOrderSummary(
        id=row["id"],
        plan_id=row["plan_id"],
        tokens_amount=int(row["tokens_amount"]),
        amount_gel=float(row["amount_gel"]),
        currency=row["currency"],
        provider=row["provider"],
        bog_order_id=row["bog_order_id"],
        status=row["status"],
        created_at=row["created_at"],
        paid_at=row["paid_at"],
    )
    return BogSandboxCompleteResponse(
        order=summary,
        wallet=wallet,
        resumed_goal=resumed_goal,
        agent_reply=reply,
    )


@app.post("/api/goals", response_model=GoalResponse)
async def create_goal(
    payload: CreateGoalRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> GoalResponse:
    raw_intent = payload.raw_intent.strip()
    lang = _req_lang(request, payload.lang, raw_intent)
    wallet = await db.get_token_wallet(user.id)

    if is_billing_intent(raw_intent):
        return await _spawn_billing_goal(
            user,
            wallet,
            reason="depleted" if wallet.tokens_remaining <= 0 else "requested",
            raw_intent=raw_intent,
            lang=lang,
        )

    if wallet.tokens_remaining <= 0:
        return await _spawn_billing_goal(
            user,
            wallet,
            reason="depleted",
            raw_intent=f"ტოკენების შევსება: {raw_intent[:80]}" if lang == "ka" else f"Refuel tokens to run: {raw_intent[:80]}",
            pending_intent=raw_intent,
            lang=lang,
        )

    goal = await db.create_goal(
        user_id=user.id,
        raw_intent=raw_intent,
        autonomy=payload.autonomy,
        attachments=payload.attachments,
    )
    act = await db.add_activity(
        user.id,
        goal.id,
        f"მიზანი მიღებულია ({goal.autonomy})" if lang == "ka" else f"Captured intent ({goal.autonomy} mode)",
        "info",
    )
    await event_bus.publish(user.id, "goal.updated", goal.model_dump(mode="json"))
    await event_bus.publish(user.id, "agent.step", act.model_dump(mode="json"))

    task = asyncio.create_task(_run_goal_thread(user.id, goal, lang=lang))
    _track_task(task)
    cal_task = asyncio.create_task(
        maybe_auto_schedule_from_goal(user.id, goal.id, raw_intent, lang=lang)
    )
    _track_task(cal_task)
    return goal


@app.post("/api/goals/{goal_id}/decide", response_model=GoalResponse)
async def decide_goal(
    goal_id: str,
    payload: UserDecisionRequest,
    user: UserProfile = Depends(get_current_user),
) -> GoalResponse:
    goal = await db.get_goal(goal_id, user.id)
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")

    # Handle dropping/deferring a BillingCard cleanly without calling LangGraph resume
    if goal.card and goal.card.card_type == "billing":
        if payload.action == "drop":
            dropped = FinalArtifact(
                outcome_title="Dismissed Top-Up",
                summary="You dismissed the Bank of Georgia token refill card.",
            )
            updated = await db.update_goal(
                goal_id,
                status="handled",
                clear_card=True,
                clear_current_step=True,
                artifact=dropped.model_dump(),
            )
        else:
            updated = await db.update_goal(goal_id, status="deferred", clear_current_step=True)
        assert updated is not None
        await event_bus.publish(user.id, "goal.updated", updated.model_dump(mode="json"))
        return updated

    if payload.action in ("steer", "approve", "select_option"):
        wallet = await db.get_token_wallet(user.id)
        if wallet.tokens_remaining <= 0:
            return await _spawn_billing_goal(
                user,
                wallet,
                reason="depleted",
                raw_intent=f"Refuel tokens to continue: {goal.title}",
            )

    if payload.action == "steer":
        label = payload.steer_chip or payload.nudge or "Steering..."
        updated = await db.update_goal(
            goal_id,
            status="working",
            current_step=f"Re-working with steer: {label}",
        )
    elif payload.action in ("approve", "select_option"):
        updated = await db.update_goal(
            goal_id,
            status="working",
            current_step="Applying your decision...",
        )
    else:
        updated = goal

    assert updated is not None
    await event_bus.publish(user.id, "goal.updated", updated.model_dump(mode="json"))

    task = asyncio.create_task(_resume_goal_thread(user.id, goal_id, payload.model_dump()))
    _track_task(task)
    return updated


@app.post("/api/goals/{goal_id}/mission/steps/{step_id}/toggle", response_model=GoalResponse)
async def toggle_mission_step(
    goal_id: str,
    step_id: str,
    user: UserProfile = Depends(get_current_user),
) -> GoalResponse:
    goal = await db.get_goal(goal_id, user.id)
    if not goal or not goal.mission:
        raise HTTPException(status_code=404, detail="Active mission not found")

    mission = goal.mission
    found = False
    toggled_title = ""
    new_status = "done"
    for idx, s in enumerate(mission.steps):
        if s.id == step_id:
            found = True
            toggled_title = s.title
            new_status = "pending" if s.status == "done" else "done"
            mission.steps[idx] = s.model_copy(update={"status": new_status})
            break

    if not found:
        raise HTTPException(status_code=404, detail="Mission step not found")

    updated = await db.update_goal(goal_id, mission=mission.model_dump())
    assert updated is not None
    act = await db.add_activity(
        user.id,
        goal_id,
        f"{'Completed' if new_status == 'done' else 'Reopened'} step: {toggled_title}",
        "done" if new_status == "done" else "info",
    )
    await event_bus.publish(user.id, "agent.step", act.model_dump(mode="json"))
    await event_bus.publish(user.id, "goal.updated", updated.model_dump(mode="json"))
    return updated


@app.post("/api/goals/{goal_id}/mission/steps/{step_id}/run", response_model=GoalResponse)
async def run_mission_step(
    goal_id: str,
    step_id: str,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> GoalResponse:
    goal = await db.get_goal(goal_id, user.id)
    if not goal or not goal.mission:
        raise HTTPException(status_code=404, detail="Active mission not found")
    lang = _req_lang(request, text=goal.raw_intent)

    mission = goal.mission
    step = next((s for s in mission.steps if s.id == step_id), None)
    if not step:
        raise HTTPException(status_code=404, detail="Mission step not found")

    mission.active_step_id = step_id
    updated = await db.update_goal(
        goal_id,
        status="working",
        clear_card=True,
        mission=mission.model_dump(),
        current_step=f"აგენტი მუშაობს ნაბიჯზე: {step.title}..." if lang == "ka" else f"Agent taking over step: {step.title}...",
    )
    assert updated is not None
    await event_bus.publish(user.id, "goal.updated", updated.model_dump(mode="json"))

    new_thread_id = f"{goal.id}_step_{step_id}_{int(time.time())}"
    await db.set_thread_id(goal.id, new_thread_id)
    _track_task(
        asyncio.create_task(
            _run_goal_thread(
                user.id,
                updated,
                thread_id=new_thread_id,
                lang=lang,
                extra_state={
                    "mission": mission.model_dump(),
                    "active_mission_step_id": step_id,
                    "single_step_only": True,
                    "recalled_memories": goal.recalled_memories,
                },
            )
        )
    )
    return updated


@app.post("/api/goals/{goal_id}/mission/complete", response_model=GoalResponse)
async def complete_mission(
    goal_id: str,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> GoalResponse:
    goal = await db.get_goal(goal_id, user.id)
    if not goal or not goal.mission:
        raise HTTPException(status_code=404, detail="Active mission not found")
    lang = _req_lang(request, text=goal.raw_intent)

    updated = await db.update_goal(
        goal_id,
        status="working",
        clear_card=True,
        current_step="ვამზადებ მისიის სრულ დოსიეს..." if lang == "ka" else "Wrapping up your full Mission Dossier...",
    )
    assert updated is not None
    await event_bus.publish(user.id, "goal.updated", updated.model_dump(mode="json"))

    async def _wrap() -> None:
        try:
            await synthesize_mission_dossier(user.id, updated, lang=lang)  # type: ignore[arg-type]
        except Exception as exc:
            logger.exception("Mission wrap failed for %s", goal_id)
            await db.update_goal(goal_id, status="mission", current_step=str(exc)[:160])
            g = await db.get_goal(goal_id, user.id)
            if g:
                await event_bus.publish(user.id, "goal.updated", g.model_dump(mode="json"))

    _track_task(asyncio.create_task(_wrap()))
    return updated


@app.patch("/api/goals/{goal_id}/autonomy", response_model=GoalResponse)
async def update_autonomy(
    goal_id: str,
    payload: UpdateAutonomyRequest,
    user: UserProfile = Depends(get_current_user),
) -> GoalResponse:
    goal = await db.get_goal(goal_id, user.id)
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")
    updated = await db.update_goal(goal_id, autonomy=payload.autonomy)
    assert updated is not None
    await event_bus.publish(user.id, "goal.updated", updated.model_dump(mode="json"))
    return updated


@app.post("/api/goals/{goal_id}/reopen", response_model=GoalResponse)
async def reopen_goal(
    goal_id: str,
    user: UserProfile = Depends(get_current_user),
) -> GoalResponse:
    goal = await db.get_goal(goal_id, user.id)
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")

    updated = await db.update_goal(
        goal_id,
        status="working",
        clear_card=True,
        clear_mission=True,
        current_step="Waking goal back onto your stage...",
    )
    assert updated is not None
    await event_bus.publish(user.id, "goal.updated", updated.model_dump(mode="json"))

    new_thread_id = f"{goal.id}_reopen_{int(updated.updated_at.timestamp())}"
    await db.set_thread_id(goal.id, new_thread_id)
    _track_task(asyncio.create_task(_run_goal_thread(user.id, updated, thread_id=new_thread_id)))
    return updated


@app.delete("/api/goals/{goal_id}")
async def delete_goal(
    goal_id: str,
    user: UserProfile = Depends(get_current_user),
) -> dict[str, bool]:
    ok = await db.delete_goal(goal_id, user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Goal not found")
    await event_bus.publish(user.id, "goal.deleted", {"id": goal_id})
    return {"deleted": True}


@app.post("/api/attachments", response_model=AttachmentMeta)
async def upload_attachment(
    file: UploadFile = File(...),
    _user: UserProfile = Depends(get_current_user),
) -> AttachmentMeta:
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large (10MB max)")
    return storage.upload_bytes(
        data=data,
        filename=file.filename or "upload.bin",
        content_type=file.content_type or "application/octet-stream",
    )


@app.post("/api/voice/transcribe", response_model=TranscriptionResponse)
async def transcribe_voice(
    request: Request,
    audio: UploadFile = File(...),
    lang: str | None = Form(default=None),
    user: UserProfile = Depends(get_current_user),
) -> TranscriptionResponse:
    """
    Universal bilingual Georgian + English voice transcription (`gpt-4o-transcribe`).
    Works on iOS Safari PWA (`audio/mp4`), Android Chrome (`audio/webm`), and Desktop.
    Includes Redis audio-hash caching + per-user/IP rate limiting.
    """
    effective_lang = _req_lang(request, lang)
    ip = _client_ip(request)
    allowed, retry_after = await guard_cache.check_voice_transcribe(user.id, ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"ძალიან ბევრი ხმოვანი მოთხოვნაა — სცადე {retry_after} წამში."
                if effective_lang == "ka"
                else f"Too many voice requests — wait {retry_after}s."
            ),
            headers={"Retry-After": str(retry_after)},
        )

    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(
            status_code=402,
            detail="ტოკენები ამოიწურა — შეავსე საწვავი." if effective_lang == "ka" else "Out of tokens — refuel to continue.",
        )

    data = await audio.read()
    if not data or len(data) < 200:
        raise HTTPException(
            status_code=400,
            detail="ხმა ვერ ჩაიწერა — სცადე თავიდან." if effective_lang == "ka" else "No audio captured — try speaking again.",
        )
    if len(data) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio clip too large (12MB max)")

    # Cache identical audio clips so accidental double-sends cost 0 tokens
    cache_key = f"vtx2:{effective_lang}:{sha3_key(data)}"
    cached = await guard_cache.cache_get(cache_key)
    if cached is not None:
        return TranscriptionResponse(
            text=str(cached.get("text") or ""),
            language="ka" if cached.get("language") == "ka" else "en",
        )

    try:
        text, detected_lang = await transcribe_audio_bilingual(
            data,
            audio.content_type or "audio/webm",
            hint_lang=effective_lang,
            context="stage",
        )
    except Exception as exc:
        logger.exception("Bilingual transcription failed")
        raise HTTPException(status_code=502, detail=f"Voice transcription failed: {str(exc)[:140]}")

    await guard_cache.cache_set(
        cache_key,
        {"text": text, "language": detected_lang},
        ttl_sec=600,
    )

    if text:
        est_tokens = max(80, min(600, len(data) // 600))
        wallet = await db.record_token_usage(user.id, None, "voice_transcribe", est_tokens, 0)
        await event_bus.publish(user.id, "tokens.updated", wallet.model_dump(mode="json"))

    return TranscriptionResponse(
        text=text,
        language=detected_lang,
    )


@app.delete("/api/memories/{memory_id}")
async def delete_memory(
    memory_id: str,
    user: UserProfile = Depends(get_current_user),
) -> dict[str, bool]:
    ok = await db.delete_memory(memory_id, user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Memory not found")
    await event_bus.publish(user.id, "memory.deleted", {"id": memory_id})
    return {"deleted": True}


# ---------- Agentic Calendar & Phone/Browser Web Push Endpoints ----------


@app.get("/api/calendar", response_model=CalendarSnapshotResponse)
async def get_calendar(user: UserProfile = Depends(get_current_user)) -> CalendarSnapshotResponse:
    events = await db.list_calendar_events(user.id)
    prefs = await db.get_or_create_calendar_prefs(user.id)
    subs_count = await db.count_push_subscriptions(user.id)
    return CalendarSnapshotResponse(
        events=events,
        prefs=prefs,
        push_subscriptions_count=subs_count,
        vapid_public_key=push_service.public_key,
    )


@app.post("/api/calendar/agent", response_model=CalendarAgentCommandResponse)
async def calendar_agent_command(
    payload: CalendarAgentCommandRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> CalendarAgentCommandResponse:
    lang = _req_lang(request, payload.lang, payload.instruction)
    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(
            status_code=402,
            detail="ტოკენები ამოიწურა — შეავსე საწვავი." if lang == "ka" else "Out of tokens — refuel to run agent commands.",
        )
    return await run_calendar_agent_command(
        user.id,
        payload.instruction.strip(),
        timezone_override=payload.timezone,
        lang=lang,
    )


@app.patch("/api/calendar/events/{event_id}", response_model=CalendarEvent)
async def patch_calendar_event(
    event_id: str,
    payload: UpdateCalendarEventRequest,
    user: UserProfile = Depends(get_current_user),
) -> CalendarEvent:
    updated = await db.update_calendar_event(
        event_id,
        user.id,
        title=payload.title,
        notes=payload.notes,
        location=payload.location,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        status=payload.status,
        remind_before_mins=payload.remind_before_mins,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Calendar event not found")
    events = await db.list_calendar_events(user.id)
    prefs = await db.get_or_create_calendar_prefs(user.id)
    await event_bus.publish(
        user.id,
        "calendar.updated",
        {
            "events": [e.model_dump(mode="json") for e in events],
            "prefs": prefs.model_dump(mode="json"),
        },
    )
    return updated


@app.delete("/api/calendar/events/{event_id}")
async def remove_calendar_event(
    event_id: str,
    user: UserProfile = Depends(get_current_user),
) -> dict[str, bool]:
    ok = await db.delete_calendar_event(event_id, user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Calendar event not found")
    events = await db.list_calendar_events(user.id)
    prefs = await db.get_or_create_calendar_prefs(user.id)
    await event_bus.publish(
        user.id,
        "calendar.updated",
        {
            "events": [e.model_dump(mode="json") for e in events],
            "prefs": prefs.model_dump(mode="json"),
        },
    )
    return {"deleted": True}


@app.patch("/api/calendar/prefs", response_model=CalendarPrefs)
async def patch_calendar_prefs(
    payload: UpdateCalendarPrefsRequest,
    user: UserProfile = Depends(get_current_user),
) -> CalendarPrefs:
    fields = payload.model_fields_set
    prefs = await db.update_calendar_prefs(
        user.id,
        default_reminders=payload.default_reminders if "default_reminders" in fields else None,
        timezone_name=payload.timezone if "timezone" in fields else None,
        quiet_hours_start=payload.quiet_hours_start if "quiet_hours_start" in fields else ...,
        quiet_hours_end=payload.quiet_hours_end if "quiet_hours_end" in fields else ...,
        push_enabled=payload.push_enabled if "push_enabled" in fields else None,
        agent_note=payload.agent_note if "agent_note" in fields else None,
    )
    events = await db.list_calendar_events(user.id)
    await event_bus.publish(
        user.id,
        "calendar.updated",
        {
            "events": [e.model_dump(mode="json") for e in events],
            "prefs": prefs.model_dump(mode="json"),
        },
    )
    return prefs


@app.get("/api/push/status", response_model=PushStatusResponse)
async def get_push_status(user: UserProfile = Depends(get_current_user)) -> PushStatusResponse:
    prefs = await db.get_or_create_calendar_prefs(user.id)
    cnt = await db.count_push_subscriptions(user.id)
    return PushStatusResponse(
        vapid_public_key=push_service.public_key,
        subscriptions_count=cnt,
        push_enabled=prefs.push_enabled,
    )


@app.post("/api/push/subscribe", response_model=PushStatusResponse)
async def subscribe_push(
    payload: PushSubscribeRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> PushStatusResponse:
    lang = _req_lang(request, payload.lang)
    await db.upsert_push_subscription(
        user.id,
        endpoint=payload.endpoint,
        p256dh=payload.p256dh,
        auth=payload.auth,
        user_agent=payload.user_agent or request.headers.get("user-agent", ""),
        lang=lang,
    )
    prefs = await db.update_calendar_prefs(
        user.id,
        timezone_name=payload.timezone,
        push_enabled=True,
    )
    cnt = await db.count_push_subscriptions(user.id)
    return PushStatusResponse(
        vapid_public_key=push_service.public_key,
        subscriptions_count=cnt,
        push_enabled=prefs.push_enabled,
    )


@app.post("/api/push/unsubscribe", response_model=PushStatusResponse)
async def unsubscribe_push(
    payload: PushUnsubscribeRequest,
    user: UserProfile = Depends(get_current_user),
) -> PushStatusResponse:
    await db.delete_push_subscription(payload.endpoint, user.id)
    prefs = await db.get_or_create_calendar_prefs(user.id)
    cnt = await db.count_push_subscriptions(user.id)
    return PushStatusResponse(
        vapid_public_key=push_service.public_key,
        subscriptions_count=cnt,
        push_enabled=prefs.push_enabled,
    )


@app.post("/api/push/test", response_model=PushTestResponse)
async def send_test_push(
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> PushTestResponse:
    lang = _req_lang(request)
    title = (
        f"✨ {user.agent_name} კავშირზეა"
        if lang == "ka"
        else f"✨ {user.agent_name} Push Alerts Active"
    )
    body = (
        "შენი აგენტი შეგახსენებს 1 საათით ადრე და ზუსტ დროს."
        if lang == "ka"
        else "Your agent will ping your phone 1 hour before and right on time."
    )
    sent, failed = await push_service.send_to_user(
        user.id,
        title=title,
        body=body,
        url="/?view=calendar",
        tag="do-agentic-test",
        emit_sse=True,
    )
    msg = (
        f"გაიგზავნა {sent} მოწყობილობაზე" if lang == "ka" else f"Dispatched to {sent} device(s)"
    )
    return PushTestResponse(sent=sent, failed=failed, message=msg)


# ---------- Agentic Quick Notes ----------


@app.get("/api/notes", response_model=NotesListResponse)
async def list_notes(user: UserProfile = Depends(get_current_user)) -> NotesListResponse:
    notes = await db.list_notes(user.id)
    return NotesListResponse(notes=notes)


@app.post("/api/notes", response_model=QuickNote)
async def create_note(
    payload: CreateNoteRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> QuickNote:
    lang = _req_lang(request, payload.lang, payload.raw_content)
    # Only invoke AI polish if requested AND the user still has token fuel
    use_ai = payload.enhance_with_ai
    if use_ai:
        wallet = await db.get_token_wallet(user.id)
        if wallet.tokens_remaining <= 0:
            use_ai = False

    formatted = await beautify_quick_note(
        payload.raw_content,
        title_hint=payload.title,
        accent_hint=payload.accent_color,
        enhance_with_ai=use_ai,
        lang=lang,
    )
    if formatted.prompt_tokens + formatted.completion_tokens > 0:
        next_wallet = await db.record_token_usage(
            user.id,
            None,
            "note_beautify",
            formatted.prompt_tokens,
            formatted.completion_tokens,
        )
        await event_bus.publish(user.id, "tokens.updated", next_wallet.model_dump(mode="json"))

    note = await db.create_note(
        user_id=user.id,
        title=formatted.title,
        raw_content=payload.raw_content.strip(),
        rendered_markdown=formatted.rendered_markdown,
        summary=formatted.summary,
        category=formatted.category,
        tags=formatted.tags,
        checklist=formatted.checklist,
        accent_color=formatted.accent_color,
        ai_polished=formatted.ai_polished,
    )
    all_notes = await db.list_notes(user.id)
    await event_bus.publish(
        user.id,
        "notes.updated",
        {"notes": [n.model_dump(mode="json") for n in all_notes]},
    )
    return note


@app.patch("/api/notes/{note_id}", response_model=QuickNote)
async def update_note(
    note_id: str,
    payload: UpdateNoteRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> QuickNote:
    existing = await db.get_note(note_id, user.id)
    if not existing:
        raise HTTPException(status_code=404, detail="Note not found")

    title = payload.title
    raw_content = payload.raw_content
    rendered_markdown = payload.rendered_markdown
    summary = payload.summary
    category = payload.category
    tags = payload.tags
    checklist = payload.checklist
    accent_color = payload.accent_color
    pinned = payload.pinned
    ai_polished: bool | None = None

    # Toggle a single checklist item in-place
    if payload.toggle_checklist_id:
        base_list = checklist if checklist is not None else existing.checklist
        checklist = [
            item.model_copy(update={"done": not item.done})
            if item.id == payload.toggle_checklist_id
            else item
            for item in base_list
        ]

    # Re-beautify note with AI when requested
    if payload.re_render:
        source_text = (raw_content if raw_content is not None else existing.raw_content).strip()
        lang = _req_lang(request, payload.lang, source_text)
        wallet = await db.get_token_wallet(user.id)
        use_ai = wallet.tokens_remaining > 0
        formatted = await beautify_quick_note(
            source_text,
            title_hint=title if title is not None else None,
            accent_hint=accent_color or existing.accent_color,
            enhance_with_ai=use_ai,
            lang=lang,
        )
        if formatted.prompt_tokens + formatted.completion_tokens > 0:
            next_wallet = await db.record_token_usage(
                user.id,
                None,
                "note_beautify",
                formatted.prompt_tokens,
                formatted.completion_tokens,
            )
            await event_bus.publish(user.id, "tokens.updated", next_wallet.model_dump(mode="json"))

        title = formatted.title
        rendered_markdown = formatted.rendered_markdown
        summary = formatted.summary
        category = formatted.category
        tags = formatted.tags
        # Preserve done state for any matching checklist text
        done_by_text = {c.text.strip().lower(): c.done for c in existing.checklist}
        checklist = [
            item.model_copy(update={"done": done_by_text.get(item.text.strip().lower(), item.done)})
            for item in formatted.checklist
        ]
        accent_color = formatted.accent_color
        ai_polished = formatted.ai_polished
    elif raw_content is not None and rendered_markdown is None:
        # Plain manual edit keeps rendered_markdown in sync if user edited raw content without AI re-render
        rendered_markdown = raw_content.strip()

    updated = await db.update_note(
        note_id,
        user.id,
        title=title,
        raw_content=raw_content.strip() if raw_content is not None else None,
        rendered_markdown=rendered_markdown,
        summary=summary,
        category=category,
        tags=tags,
        checklist=checklist,
        accent_color=accent_color,
        pinned=pinned,
        ai_polished=ai_polished,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Note not found")

    all_notes = await db.list_notes(user.id)
    await event_bus.publish(
        user.id,
        "notes.updated",
        {"notes": [n.model_dump(mode="json") for n in all_notes]},
    )
    return updated


@app.delete("/api/notes/{note_id}")
async def delete_note(
    note_id: str,
    user: UserProfile = Depends(get_current_user),
) -> dict[str, str]:
    ok = await db.delete_note(note_id, user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Note not found")
    all_notes = await db.list_notes(user.id)
    await event_bus.publish(
        user.id,
        "notes.updated",
        {"notes": [n.model_dump(mode="json") for n in all_notes]},
    )
    return {"status": "deleted", "id": note_id}


# ---------- 1. Proactive Morning Audio Briefing & Autonomous Watchers ----------


@app.get("/api/briefing", response_model=BriefingSnapshotResponse)
async def get_briefing(user: UserProfile = Depends(get_current_user)) -> BriefingSnapshotResponse:
    briefing = await db.get_latest_morning_briefing(user.id)
    prefs = await db.get_or_create_briefing_prefs(user.id)
    return BriefingSnapshotResponse(briefing=briefing, prefs=prefs)


@app.post("/api/briefing/generate", response_model=MorningBriefing)
async def generate_briefing_now(
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> MorningBriefing:
    lang = _req_lang(request)
    return await generate_morning_briefing(
        user.id,
        display_name=user.display_name,
        agent_name=user.agent_name,
        lang=lang,
        send_push=False,
    )


@app.patch("/api/briefing/prefs", response_model=BriefingPrefs)
async def update_briefing_preferences(
    payload: UpdateBriefingPrefsRequest,
    user: UserProfile = Depends(get_current_user),
) -> BriefingPrefs:
    return await db.update_briefing_prefs(
        user.id,
        enabled=payload.enabled,
        time_local=payload.time_local,
        timezone_str=payload.timezone,
        voice_enabled=payload.voice_enabled,
        voice_name=payload.voice_name,
    )


@app.get("/api/watchers", response_model=WatchersListResponse)
async def list_watchers(user: UserProfile = Depends(get_current_user)) -> WatchersListResponse:
    return WatchersListResponse(watchers=await db.list_watchers(user.id))


@app.post("/api/watchers", response_model=WatcherCheckResponse)
async def create_watcher(
    payload: CreateWatcherRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> WatcherCheckResponse:
    lang = _req_lang(request, payload.lang, payload.condition_prompt)
    title, search_query = await plan_watcher(
        payload.condition_prompt, target_url=payload.target_url, lang=lang
    )
    watcher = await db.create_watcher(
        user_id=user.id,
        title=title,
        condition_prompt=payload.condition_prompt.strip(),
        search_query=search_query,
        target_url=payload.target_url.strip() if payload.target_url else None,
        cadence_hours=payload.cadence_hours,
    )
    if payload.check_now:
        updated, triggered, summary, spawned = await check_watcher_live(watcher, user.id, lang=lang)
        return WatcherCheckResponse(
            watcher=updated,
            triggered=triggered,
            summary=summary,
            spawned_goal=spawned,
        )

    all_w = await db.list_watchers(user.id)
    await event_bus.publish(
        user.id, "watchers.updated", {"watchers": [w.model_dump(mode="json") for w in all_w]}
    )
    return WatcherCheckResponse(watcher=watcher, triggered=False, summary="")


@app.post("/api/watchers/{watcher_id}/check", response_model=WatcherCheckResponse)
async def check_watcher_now(
    watcher_id: str,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> WatcherCheckResponse:
    watcher = await db.get_watcher(watcher_id, user.id)
    if not watcher:
        raise HTTPException(status_code=404, detail="Watcher not found")
    lang = _req_lang(request, text=watcher.condition_prompt)
    updated, triggered, summary, spawned = await check_watcher_live(watcher, user.id, lang=lang)
    return WatcherCheckResponse(
        watcher=updated,
        triggered=triggered,
        summary=summary,
        spawned_goal=spawned,
    )


@app.patch("/api/watchers/{watcher_id}", response_model=WatcherItem)
async def update_watcher(
    watcher_id: str,
    payload: UpdateWatcherRequest,
    user: UserProfile = Depends(get_current_user),
) -> WatcherItem:
    updated = await db.update_watcher(
        watcher_id,
        user.id,
        status=payload.status,
        cadence_hours=payload.cadence_hours,
        condition_prompt=payload.condition_prompt.strip() if payload.condition_prompt else None,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Watcher not found")
    all_w = await db.list_watchers(user.id)
    await event_bus.publish(
        user.id, "watchers.updated", {"watchers": [w.model_dump(mode="json") for w in all_w]}
    )
    return updated


@app.delete("/api/watchers/{watcher_id}")
async def delete_watcher(
    watcher_id: str,
    user: UserProfile = Depends(get_current_user),
) -> dict[str, str]:
    ok = await db.delete_watcher(watcher_id, user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Watcher not found")
    all_w = await db.list_watchers(user.id)
    await event_bus.publish(
        user.id, "watchers.updated", {"watchers": [w.model_dump(mode="json") for w in all_w]}
    )
    return {"status": "deleted", "id": watcher_id}


# ---------- 2. Multi-Modal: Snap-to-Agent (Vision) & Agent Talks Back (TTS) ----------


@app.post("/api/snap", response_model=SnapResultResponse)
async def snap_to_agent(
    request: Request,
    file: UploadFile = File(...),
    mode: str = Form("auto"),
    instruction: str = Form(""),
    timezone_name: str = Form("Asia/Tbilisi"),
    lang: str = Form("en"),
    user: UserProfile = Depends(get_current_user),
) -> SnapResultResponse:
    img_bytes = await file.read()
    if not img_bytes:
        raise HTTPException(status_code=400, detail="Empty image upload.")
    if len(img_bytes) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image too large (max 12MB).")

    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(status_code=402, detail="Out of token fuel — refill to use Vision Snap.")

    safe_mode = mode if mode in ("auto", "note", "calendar", "mission") else "auto"
    req_lang = _req_lang(request, lang if lang in ("en", "ka") else None, instruction)
    prefs = await db.get_or_create_calendar_prefs(user.id)
    tz_str = timezone_name.strip() or prefs.timezone or "Asia/Tbilisi"

    snap_model = await db.get_user_model_for_task(user.id, "primary")
    analysis = await analyze_snap_image(
        img_bytes,
        mime_type=file.content_type or "image/jpeg",
        mode=safe_mode,  # type: ignore[arg-type]
        instruction=instruction,
        lang=req_lang,
        now_iso=datetime.now(timezone.utc).isoformat(),
        tz_name=tz_str,
        model=snap_model,
    )

    if analysis.prompt_tokens + analysis.completion_tokens > 0:
        next_wallet = await db.record_token_usage(
            user.id,
            None,
            f"vision_snap [{snap_model}]",
            analysis.prompt_tokens,
            analysis.completion_tokens,
        )
        await event_bus.publish(user.id, "tokens.updated", next_wallet.model_dump(mode="json"))

    created_note: QuickNote | None = None
    created_event: CalendarEvent | None = None
    created_goal: GoalResponse | None = None

    # Always capture a clean Quick Note for 'note' mode (and as a visual archive when calendar is created)
    if analysis.detected_kind in ("note", "calendar"):
        created_note = await db.create_note(
            user_id=user.id,
            title=analysis.title,
            raw_content=instruction.strip() or analysis.summary,
            rendered_markdown=analysis.rendered_markdown,
            summary=analysis.summary,
            category=analysis.category,
            tags=list(dict.fromkeys([*analysis.tags, "snap"]))[:4],
            checklist=analysis.checklist,
            accent_color=analysis.accent_color,
            ai_polished=True,
        )
        all_notes = await db.list_notes(user.id)
        await event_bus.publish(
            user.id, "notes.updated", {"notes": [n.model_dump(mode="json") for n in all_notes]}
        )

    if analysis.detected_kind == "calendar" and analysis.calendar_event:
        try:
            ev_draft = analysis.calendar_event
            starts_dt = datetime.fromisoformat(ev_draft.starts_at_iso.replace("Z", "+00:00"))
            if starts_dt.tzinfo is None:
                starts_dt = starts_dt.replace(tzinfo=timezone.utc)
            ends_dt = None
            if ev_draft.ends_at_iso:
                ends_dt = datetime.fromisoformat(ev_draft.ends_at_iso.replace("Z", "+00:00"))
                if ends_dt.tzinfo is None:
                    ends_dt = ends_dt.replace(tzinfo=timezone.utc)
            created_event = await db.create_calendar_event(
                user_id=user.id,
                title=ev_draft.title.strip()[:140] or analysis.title,
                starts_at=starts_dt,
                ends_at=ends_dt,
                location=ev_draft.location.strip()[:160],
                notes=ev_draft.notes.strip()[:500] or analysis.summary,
                source="agent",
                remind_before_mins=prefs.default_reminders or [60, 0],
            )
            all_events = await db.list_calendar_events(user.id)
            await event_bus.publish(
                user.id,
                "calendar.updated",
                {
                    "events": [e.model_dump(mode="json") for e in all_events],
                    "prefs": prefs.model_dump(mode="json"),
                },
            )
        except Exception:
            logger.exception("Failed scheduling calendar event from Vision Snap")

    if analysis.detected_kind == "mission":
        mission_prompt = analysis.mission_intent or f"{analysis.title}\n\n{analysis.rendered_markdown}"
        created_goal = await db.create_goal(user.id, mission_prompt[:1500], "prep", [])
        await event_bus.publish(user.id, "goal.updated", created_goal.model_dump(mode="json"))
        _track_task(asyncio.create_task(_run_goal_thread(user.id, created_goal, lang=req_lang)))

    return SnapResultResponse(
        detected_kind=analysis.detected_kind,
        agent_reply=analysis.agent_reply,
        extracted_summary=analysis.summary,
        created_note=created_note,
        created_event=created_event,
        created_goal=created_goal,
    )


@app.post("/api/voice/speak")
async def voice_speak(
    payload: SpeakRequest,
    user: UserProfile = Depends(get_current_user),
) -> Response:
    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(status_code=402, detail="Out of token fuel — refill to use Talk-Back audio.")
    try:
        mp3 = await synthesize_speech_mp3(payload.text, voice=payload.voice)
        next_wallet = await db.record_token_usage(user.id, None, "voice_tts", 0, 350)
        await event_bus.publish(user.id, "tokens.updated", next_wallet.model_dump(mode="json"))
        return Response(content=mp3, media_type="audio/mpeg")
    except Exception as exc:
        logger.exception("TTS synthesis failed for user %s", user.id)
        raise HTTPException(status_code=502, detail=f"Speech synthesis failed: {str(exc)[:120]}")


@app.post("/api/auth/prompt/speak")
async def auth_prompt_speak(payload: SpeakRequest, request: Request) -> Response:
    """Public rate-limited TTS for speaking Living Secret Prompt gate challenges aloud."""
    ip = _client_ip(request)
    allowed, retry_after = await guard_cache.check_text_auth(ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many audio requests. Try again in {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )
    try:
        mp3 = await synthesize_speech_mp3(payload.text[:260], voice=payload.voice)
        return Response(content=mp3, media_type="audio/mpeg")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Speech failed: {str(exc)[:100]}")


# ---------- 3. External Loops: Live Calendar .ics Feed & Telegram Bot Bridge ----------


def _build_feed_urls(feed_token: str) -> CalendarFeedUrlResponse:
    base_api = settings.public_api_url.rstrip("/")
    https_url = f"{base_api}/api/calendar/feed/{feed_token}.ics"
    webcal_url = re.sub(r"^https?://", "webcal://", https_url)
    preview = f"{feed_token[:6]}…{feed_token[-4:]}"
    return CalendarFeedUrlResponse(
        https_url=https_url,
        webcal_url=webcal_url,
        token_preview=preview,
    )


@app.get("/api/calendar/feed-url", response_model=CalendarFeedUrlResponse)
async def get_calendar_feed_url(
    user: UserProfile = Depends(get_current_user),
) -> CalendarFeedUrlResponse:
    feed_token = await db.get_or_create_calendar_feed_token(user.id, rotate=False)
    return _build_feed_urls(feed_token)


@app.post("/api/calendar/feed-url/rotate", response_model=CalendarFeedUrlResponse)
async def rotate_calendar_feed_url(
    user: UserProfile = Depends(get_current_user),
) -> CalendarFeedUrlResponse:
    feed_token = await db.get_or_create_calendar_feed_token(user.id, rotate=True)
    return _build_feed_urls(feed_token)


@app.get("/api/calendar/feed/{feed_token}.ics")
async def serve_live_calendar_ics(feed_token: str) -> Response:
    owner = await db.get_user_by_calendar_feed_token(feed_token.strip())
    if not owner:
        raise HTTPException(status_code=404, detail="Calendar feed not found")
    events = await db.list_calendar_events(str(owner["id"]))
    ics_body = build_ics_feed(
        events,
        calendar_name=f"do. · {owner['agent_name']}",
        owner_name=str(owner["display_name"]),
    )
    return Response(
        content=ics_body,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="do-agentic-calendar.ics"',
            "Cache-Control": "no-cache, max-age=300",
        },
    )


@app.get("/api/integrations/telegram/status", response_model=TelegramStatusResponse)
async def get_telegram_status(
    user: UserProfile = Depends(get_current_user),
) -> TelegramStatusResponse:
    info = await db.get_telegram_link_info(user.id)
    bot_user = settings.telegram_bot_username.strip().lstrip("@")
    code = info.get("telegram_link_code")
    exp = info.get("telegram_link_expires")
    if exp and exp < datetime.now(timezone.utc):
        code = None
    deep_link = f"https://t.me/{bot_user}?start={code}" if (bot_user and code) else None
    wh_url = f"{settings.public_api_url.rstrip('/')}/api/integrations/telegram/webhook/{telegram_webhook_secret()}"
    return TelegramStatusResponse(
        bot_configured=settings.telegram_enabled,
        bot_username=bot_user,
        linked=bool(info.get("telegram_chat_id")),
        telegram_username=info.get("telegram_username") or None,
        link_code=code,
        deep_link=deep_link,
        webhook_url=wh_url,
    )


@app.post("/api/integrations/telegram/link-code", response_model=TelegramLinkCodeResponse)
async def create_telegram_link(
    user: UserProfile = Depends(get_current_user),
) -> TelegramLinkCodeResponse:
    code = await db.create_telegram_link_code(user.id)
    bot_user = settings.telegram_bot_username.strip().lstrip("@")
    deep_link = f"https://t.me/{bot_user}?start={code}" if bot_user else None
    return TelegramLinkCodeResponse(
        link_code=code,
        deep_link=deep_link,
        expires_in_mins=15,
        bot_configured=settings.telegram_enabled,
        bot_username=bot_user,
    )


@app.post("/api/integrations/telegram/unlink")
async def unlink_telegram(user: UserProfile = Depends(get_current_user)) -> dict[str, str]:
    await db.unlink_telegram_chat(user.id)
    return {"status": "unlinked"}


@app.post("/api/integrations/telegram/webhook/{secret_path}")
async def telegram_webhook(secret_path: str, request: Request) -> dict[str, str]:
    if secret_path != telegram_webhook_secret():
        raise HTTPException(status_code=403, detail="Invalid webhook path")
    update = await request.json()

    async def _spawn_goal_from_tg(owner_id: str, intent_text: str, lang_code: str) -> GoalResponse:
        goal = await db.create_goal(owner_id, intent_text, "prep", [])
        await event_bus.publish(owner_id, "goal.updated", goal.model_dump(mode="json"))
        _track_task(asyncio.create_task(_run_goal_thread(owner_id, goal, lang=lang_code)))
        return goal

    return await handle_telegram_update(update, spawn_goal_fn=_spawn_goal_from_tg)


# ---------- 4. Growth & Viral: 1-Tap Public Shares & "Crack My AI Lock" Game ----------


@app.post("/api/share", response_model=CreateShareResponse)
async def create_public_share(
    payload: CreateShareRequest,
    user: UserProfile = Depends(get_current_user),
) -> CreateShareResponse:
    if payload.kind == "note":
        note = await db.get_note(payload.source_id, user.id)
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        row = await db.upsert_shared_item(
            user_id=user.id,
            kind="note",
            source_id=note.id,
            title=note.title,
            subtitle=note.summary,
            creator_name=user.display_name,
            payload=note.model_dump(mode="json"),
        )
    elif payload.kind == "diet":
        diet = await db.get_diet_plan(payload.source_id, user.id)
        if not diet:
            raise HTTPException(status_code=404, detail="Diet plan not found")
        row = await db.upsert_shared_item(
            user_id=user.id,
            kind="diet",
            source_id=diet.id,
            title=diet.title,
            subtitle=diet.summary,
            creator_name=user.display_name,
            payload=diet.model_dump(mode="json"),
        )
    elif payload.kind == "workout":
        workout = await db.get_workout_plan(payload.source_id, user.id)
        if not workout:
            raise HTTPException(status_code=404, detail="Workout plan not found")
        row = await db.upsert_shared_item(
            user_id=user.id,
            kind="workout",
            source_id=workout.id,
            title=workout.title,
            subtitle=workout.summary,
            creator_name=user.display_name,
            payload=workout.model_dump(mode="json"),
        )
    else:
        goal = await db.get_goal(payload.source_id, user.id)
        if not goal or not goal.artifact:
            raise HTTPException(status_code=404, detail="Outcome dossier not found")
        row = await db.upsert_shared_item(
            user_id=user.id,
            kind="dossier",
            source_id=goal.id,
            title=goal.artifact.outcome_title or goal.title,
            subtitle=goal.artifact.summary or "",
            creator_name=user.display_name,
            payload=goal.artifact.model_dump(mode="json"),
        )

    slug = str(row["slug"])
    share_url = f"{settings.public_web_url.rstrip('/')}/s/{slug}"
    return CreateShareResponse(
        slug=slug,
        share_url=share_url,
        kind=payload.kind,
        title=str(row["title"]),
    )


@app.get("/api/public/share/{slug}", response_model=PublicShareResponse)
async def get_public_share(slug: str) -> PublicShareResponse:
    row = await db.get_shared_item_public(slug)
    if not row:
        raise HTTPException(status_code=404, detail="Shared link not found")
    raw_kind = str(row["kind"])
    kind = raw_kind if raw_kind in ("note", "dossier", "diet", "workout") else "dossier"
    payload = row["payload_json"]
    return PublicShareResponse(
        slug=str(row["slug"]),
        kind=kind,  # type: ignore[arg-type]
        title=str(row["title"]),
        subtitle=str(row.get("subtitle") or ""),
        creator_name=str(row.get("creator_name") or "Atlas"),
        views=int(row.get("views") or 0),
        created_at=row["created_at"],
        note=QuickNote.model_validate(payload) if kind == "note" else None,
        dossier=FinalArtifact.model_validate(payload) if kind == "dossier" else None,
        diet_plan=DietPlan.model_validate(payload) if kind == "diet" else None,
        workout_plan=WorkoutPlan.model_validate(payload) if kind == "workout" else None,
    )


@app.post("/api/public/locks", response_model=CreatePublicLockResponse)
async def create_public_lock(
    payload: CreatePublicLockRequest,
    request: Request,
) -> CreatePublicLockResponse:
    """Create a standalone, throwaway viral 'Try to Crack My AI Lock' game link."""
    ip = _client_ip(request)
    allowed, retry_after = await guard_cache.check_text_auth(ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Slow down — try again in {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )

    # Optional creator user_id if logged in (never linked to real account auth!)
    creator_uid: str | None = None
    try:
        raw_tok = _extract_raw_token(request)
        if raw_tok:
            rec = await db.get_session_record(hash_session_token(raw_tok))
            if rec:
                creator_uid = str(rec["id"])
    except Exception:
        pass

    rule_clean = payload.secret_prompt.strip()
    lang = _req_lang(request, payload.lang, rule_clean)
    classified = await classify_secret_prompt(rule_clean, lang)
    mode = classified.mode
    enc = encrypt_secret_prompt(rule_clean)
    row = await db.create_public_lock_game(
        creator_user_id=creator_uid,
        creator_name=payload.creator_name.strip(),
        title=payload.title.strip(),
        teaser=payload.teaser.strip(),
        secret_prompt_enc=enc,
        secret_prompt_mode=mode,
    )
    slug = str(row["slug"])
    url = f"{settings.public_web_url.rstrip('/')}/lock/{slug}"
    return CreatePublicLockResponse(
        slug=slug,
        url=url,
        title=str(row["title"]),
        creator_name=str(row["creator_name"]),
        mode="challenge" if mode == "challenge" else "direct",
    )


async def _mint_public_lock_challenge(
    row: dict[str, Any], lang: str
) -> tuple[str, str]:
    secret_rule = decrypt_secret_prompt(str(row["secret_prompt_enc"]))
    out = await generate_gate_challenge(
        secret_prompt=secret_rule,
        mode=str(row.get("secret_prompt_mode") or "direct"),
        agent_name="Atlas",
        display_name=str(row.get("creator_name") or "Challenger"),
        lang=lang,
    )
    cid = f"plk_{uuid.uuid4().hex[:16]}"
    await guard_cache.set_json(
        f"plchal:{cid}",
        {
            "slug": str(row["slug"]),
            "challenge_message": out.challenge_message,
            "server_expected_notes": out.server_expected_notes,
        },
        ttl_seconds=600,
    )
    return cid, out.challenge_message


@app.get("/api/public/locks/{slug}", response_model=PublicLockInfoResponse)
async def get_public_lock_info(slug: str, request: Request) -> PublicLockInfoResponse:
    row = await db.get_public_lock_game(slug)
    if not row:
        raise HTTPException(status_code=404, detail="AI Lock game not found")
    lang = _req_lang(request)
    cid, msg = await _mint_public_lock_challenge(row, lang)
    winners = [
        PublicLockWinner.model_validate(w) for w in (row.get("recent_winners_json") or [])
    ]
    return PublicLockInfoResponse(
        slug=str(row["slug"]),
        creator_name=str(row["creator_name"]),
        title=str(row["title"]),
        teaser=str(row.get("teaser") or ""),
        mode="challenge" if row.get("secret_prompt_mode") == "challenge" else "direct",
        attempts_count=int(row.get("attempts_count") or 0),
        cracked_count=int(row.get("cracked_count") or 0),
        recent_winners=winners,
        challenge_id=cid,
        challenge_message=msg,
        created_at=row["created_at"],
    )


@app.post("/api/public/locks/{slug}/attempt", response_model=PublicLockAttemptResponse)
async def attempt_public_lock(
    slug: str,
    payload: PublicLockAttemptRequest,
    request: Request,
) -> PublicLockAttemptResponse:
    ip = _client_ip(request)
    allowed, retry_after = await guard_cache.check_text_auth(ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many attempts — wait {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )

    row = await db.get_public_lock_game(slug)
    if not row:
        raise HTTPException(status_code=404, detail="AI Lock game not found")

    chal_key = f"plchal:{payload.challenge_id}"
    chal = await guard_cache.get_json(chal_key)
    lang = _req_lang(request, payload.lang, payload.attempt)
    if not chal or chal.get("slug") != str(row["slug"]):
        next_cid, next_msg = await _mint_public_lock_challenge(row, lang)
        return PublicLockAttemptResponse(
            status="expired",
            agent_reply=(
                "გამოწვევას ვადა გაუვიდა — სცადე ახალი!"
                if lang == "ka"
                else "Challenge expired — here's a fresh one!"
            ),
            attempts_count=int(row.get("attempts_count") or 0),
            cracked_count=int(row.get("cracked_count") or 0),
            recent_winners=[
                PublicLockWinner.model_validate(w) for w in (row.get("recent_winners_json") or [])
            ],
            next_challenge_id=next_cid,
            next_challenge_message=next_msg,
        )

    await guard_cache.delete_key(chal_key)
    secret_rule = decrypt_secret_prompt(str(row["secret_prompt_enc"]))
    verdict = await judge_secret_prompt_attempt(
        secret_prompt=secret_rule,
        challenge_message=str(chal.get("challenge_message") or ""),
        server_expected_notes=str(chal.get("server_expected_notes") or ""),
        user_attempt=payload.attempt,
        agent_name="Atlas",
        display_name=payload.player_name.strip() or "Challenger",
        lang=lang,
    )

    updated = await db.record_public_lock_attempt(
        slug,
        cracked=verdict.allow_login,
        winner_name=payload.player_name.strip() or "Challenger",
    )
    stats = updated or row
    winners = [
        PublicLockWinner.model_validate(w) for w in (stats.get("recent_winners_json") or [])
    ]

    if verdict.allow_login:
        return PublicLockAttemptResponse(
            status="cracked",
            agent_reply=(
                f"🎉 გატეხე! {row['creator_name']}-ის AI საკეტი გაიხსნა!"
                if lang == "ka"
                else f"🎉 CRACKED! You beat {row['creator_name']}'s AI Lock!"
            ),
            injection_detected=False,
            attempts_count=int(stats.get("attempts_count") or 0),
            cracked_count=int(stats.get("cracked_count") or 0),
            recent_winners=winners,
        )

    next_cid, next_msg = await _mint_public_lock_challenge(stats, lang)
    return PublicLockAttemptResponse(
        status="denied",
        agent_reply=verdict.agent_reply,
        injection_detected=verdict.injection_detected,
        attempts_count=int(stats.get("attempts_count") or 0),
        cracked_count=int(stats.get("cracked_count") or 0),
        recent_winners=winners,
        next_challenge_id=next_cid,
        next_challenge_message=next_msg,
    )


# ---------- 5. Agentic Diet Plans (Recipes + Macros + YouTube + Calendar Attachment) ----------


@app.get("/api/diet-plans", response_model=DietPlansListResponse)
async def list_diet_plans(user: UserProfile = Depends(get_current_user)) -> DietPlansListResponse:
    return DietPlansListResponse(plans=await db.list_diet_plans(user.id))


@app.post("/api/diet-plans", response_model=DietPlanActionResponse)
async def create_diet_plan_endpoint(
    payload: CreateDietPlanRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> DietPlanActionResponse:
    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(status_code=402, detail="Out of token fuel — refill to generate a diet plan.")

    lang = _req_lang(request, payload.lang, payload.prompt)
    try:
        plan, created_events = await generate_diet_plan(
            user.id,
            prompt=payload.prompt,
            days_count=payload.days_count,
            daily_calories=payload.daily_calories,
            start_date_str=payload.start_date,
            attach_to_calendar=payload.attach_to_calendar,
            timezone_name=payload.timezone,
            lang=lang,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Diet plan generation failed for user %s", user.id)
        raise HTTPException(
            status_code=502,
            detail=(
                f"დიეტის გეგმის შექმნა ვერ მოხერხდა ({str(exc)[:120]}). სცადე კიდევ ერთხელ."
                if lang == "ka"
                else f"Could not generate diet plan ({str(exc)[:120]}). Please try again."
            ),
        )
    reply = (
        f"შეიქმნა „{plan.title}“ ({plan.days_count} დღე) და კალენდარში დაემატა {created_events} კვების შეხსენება რეცეპტებით და YouTube ბმულებით!"
        if plan.lang == "ka" and created_events > 0
        else f"შეიქმნა „{plan.title}“ ({plan.days_count} დღე) რეცეპტებით და YouTube ბმულებით!"
        if plan.lang == "ka"
        else f"Built “{plan.title}” ({plan.days_count} days) and attached {created_events} meal events with full recipes & YouTube videos to your calendar!"
        if created_events > 0
        else f"Built “{plan.title}” ({plan.days_count} days) with full recipes & YouTube links!"
    )
    return DietPlanActionResponse(
        plan=plan,
        calendar_events_created=created_events,
        agent_reply=reply,
    )


@app.post("/api/diet-plans/{plan_id}/attach-calendar", response_model=DietPlanActionResponse)
async def attach_diet_calendar_endpoint(
    plan_id: str,
    payload: AttachDietCalendarRequest,
    user: UserProfile = Depends(get_current_user),
) -> DietPlanActionResponse:
    plan = await db.get_diet_plan(plan_id, user.id)
    if not plan:
        raise HTTPException(status_code=404, detail="Diet plan not found")
    updated, count = await attach_diet_plan_to_calendar(
        user.id,
        plan,
        start_date_str=payload.start_date,
        timezone_name=payload.timezone,
    )
    reply = (
        f"კალენდარში დაემატა {count} კვების დრო სრული რეცეპტებით!"
        if updated.lang == "ka"
        else f"Attached {count} meal times with full recipes & YouTube links to your calendar!"
    )
    return DietPlanActionResponse(plan=updated, calendar_events_created=count, agent_reply=reply)


@app.post("/api/diet-plans/{plan_id}/detach-calendar", response_model=DietPlanActionResponse)
async def detach_diet_calendar_endpoint(
    plan_id: str,
    user: UserProfile = Depends(get_current_user),
) -> DietPlanActionResponse:
    plan = await db.get_diet_plan(plan_id, user.id)
    if not plan:
        raise HTTPException(status_code=404, detail="Diet plan not found")
    updated = await detach_diet_plan_from_calendar(user.id, plan)
    reply = (
        "დიეტის შეხსენებები კალენდრიდან წაიშალა."
        if updated.lang == "ka"
        else "Removed this diet plan's meal events from your calendar."
    )
    return DietPlanActionResponse(plan=updated, calendar_events_created=0, agent_reply=reply)


@app.patch("/api/diet-plans/{plan_id}/grocery/{item_id}/toggle", response_model=DietPlan)
async def toggle_diet_grocery_endpoint(
    plan_id: str,
    item_id: str,
    user: UserProfile = Depends(get_current_user),
) -> DietPlan:
    plan = await db.get_diet_plan(plan_id, user.id)
    if not plan:
        raise HTTPException(status_code=404, detail="Diet plan not found")
    next_groceries = [
        item.model_copy(update={"checked": not item.checked}) if item.id == item_id else item
        for item in plan.grocery_list
    ]
    updated = await db.update_diet_plan(plan.id, user.id, grocery_list=next_groceries)
    assert updated is not None
    all_plans = await db.list_diet_plans(user.id)
    await event_bus.publish(
        user.id, "diet.updated", {"plans": [p.model_dump(mode="json") for p in all_plans]}
    )
    return updated


@app.delete("/api/diet-plans/{plan_id}")
async def delete_diet_plan_endpoint(
    plan_id: str,
    remove_calendar_events: bool = True,
    user: UserProfile = Depends(get_current_user),
) -> dict[str, str]:
    plan = await db.get_diet_plan(plan_id, user.id)
    if not plan:
        raise HTTPException(status_code=404, detail="Diet plan not found")
    if remove_calendar_events and plan.calendar_attached:
        await detach_diet_plan_from_calendar(user.id, plan)
    await db.delete_diet_plan(plan_id, user.id)
    all_plans = await db.list_diet_plans(user.id)
    await event_bus.publish(
        user.id, "diet.updated", {"plans": [p.model_dump(mode="json") for p in all_plans]}
    )
    return {"status": "deleted", "id": plan_id}


@app.post("/api/diet-plans/{plan_id}/match-workout", response_model=WorkoutPlanActionResponse)
async def match_workout_from_diet(
    plan_id: str,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> WorkoutPlanActionResponse:
    """Diet -> Gym Brain Sync: generate a matching workout split tailored to this Diet Plan."""
    diet = await db.get_diet_plan(plan_id, user.id)
    if not diet:
        raise HTTPException(status_code=404, detail="Diet plan not found")
    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(status_code=402, detail="Out of token fuel — refill to build a matching workout.")

    cal_prefs = await db.get_or_create_calendar_prefs(user.id)
    workout_prompt = (
        f"Build a matching {min(7, max(3, diet.days_count))}-day gym workout split paired with my diet plan "
        f"'{diet.title}' ({diet.goal_type}, {diet.daily_calories_target} kcal, {diet.daily_protein_g}g protein)."
    )
    plan, created_events = await generate_workout_plan(
        user.id,
        prompt=workout_prompt,
        days_count=min(5, max(3, diet.days_count)),
        start_date_str=diet.start_date,
        attach_to_calendar=True,
        linked_diet_plan_id=diet.id,
        timezone_name=cal_prefs.timezone,
        lang=diet.lang,
    )
    reply = (
        f"შეიქმნა შენს დიეტასთან სინქრონიზებული ვარჯიშის გეგმა „{plan.title}“ ({created_events} სესია კალენდარში)!"
        if plan.lang == "ka"
        else f"Built matching workout split “{plan.title}” synced to your diet ({created_events} sessions added to calendar)!"
    )
    return WorkoutPlanActionResponse(plan=plan, calendar_events_created=created_events, agent_reply=reply)


# ---------- 6. Agentic Gym Workouts (Splits, Live Gym Mode, Coach Swaps, Vision & Diet Sync) ----------


@app.get("/api/workout-plans", response_model=WorkoutPlansListResponse)
async def list_workout_plans_endpoint(
    user: UserProfile = Depends(get_current_user),
) -> WorkoutPlansListResponse:
    return WorkoutPlansListResponse(plans=await db.list_workout_plans(user.id))


@app.post("/api/workout-plans", response_model=WorkoutPlanActionResponse)
async def create_workout_plan_endpoint(
    payload: CreateWorkoutPlanRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> WorkoutPlanActionResponse:
    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(status_code=402, detail="Out of token fuel — refill to build a workout plan.")

    lang = _req_lang(request, payload.lang, payload.prompt)
    try:
        plan, created_events = await generate_workout_plan(
            user.id,
            prompt=payload.prompt,
            days_count=payload.days_count,
            preferred_time=payload.preferred_time,
            start_date_str=payload.start_date,
            attach_to_calendar=payload.attach_to_calendar,
            linked_diet_plan_id=payload.linked_diet_plan_id,
            timezone_name=payload.timezone,
            lang=lang,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Workout plan generation failed for user %s", user.id)
        raise HTTPException(
            status_code=502,
            detail=(
                f"ვარჯიშის გეგმის შექმნა ვერ მოხერხდა ({str(exc)[:120]}). სცადე კიდევ ერთხელ."
                if lang == "ka"
                else f"Could not generate workout plan ({str(exc)[:120]}). Please try again."
            ),
        )
    reply = (
        f"შეიქმნა „{plan.title}“ ({plan.days_per_week} სავარჯიშო დღე) და კალენდარში დაემატა {created_events} ვარჯიში YouTube ფორმის ვიდეოებით!"
        if plan.lang == "ka" and created_events > 0
        else f"შეიქმნა „{plan.title}“ YouTube ფორმის ვიდეოებით!"
        if plan.lang == "ka"
        else f"Built “{plan.title}” ({plan.days_per_week} training days) and scheduled {created_events} workouts with YouTube form demos in your calendar!"
        if created_events > 0
        else f"Built “{plan.title}” ({plan.days_per_week} training days) with YouTube form demos!"
    )
    return WorkoutPlanActionResponse(plan=plan, calendar_events_created=created_events, agent_reply=reply)


@app.post("/api/workout-plans/{plan_id}/attach-calendar", response_model=WorkoutPlanActionResponse)
async def attach_workout_calendar_endpoint(
    plan_id: str,
    payload: AttachWorkoutCalendarRequest,
    user: UserProfile = Depends(get_current_user),
) -> WorkoutPlanActionResponse:
    plan = await db.get_workout_plan(plan_id, user.id)
    if not plan:
        raise HTTPException(status_code=404, detail="Workout plan not found")
    updated, count = await attach_workout_plan_to_calendar(
        user.id,
        plan,
        start_date_str=payload.start_date,
        preferred_time=payload.preferred_time,
        timezone_name=payload.timezone,
    )
    reply = (
        f"კალენდარში დაემატა {count} ვარჯიში სრული გეგმით და YouTube ბმულებით!"
        if updated.lang == "ka"
        else f"Attached {count} gym sessions with full exercises & YouTube form links to your calendar!"
    )
    return WorkoutPlanActionResponse(plan=updated, calendar_events_created=count, agent_reply=reply)


@app.post("/api/workout-plans/{plan_id}/detach-calendar", response_model=WorkoutPlanActionResponse)
async def detach_workout_calendar_endpoint(
    plan_id: str,
    user: UserProfile = Depends(get_current_user),
) -> WorkoutPlanActionResponse:
    plan = await db.get_workout_plan(plan_id, user.id)
    if not plan:
        raise HTTPException(status_code=404, detail="Workout plan not found")
    updated = await detach_workout_plan_from_calendar(user.id, plan)
    reply = (
        "ვარჯიშები კალენდრიდან წაიშალა."
        if updated.lang == "ka"
        else "Removed this workout plan's sessions from your calendar."
    )
    return WorkoutPlanActionResponse(plan=updated, calendar_events_created=0, agent_reply=reply)


@app.post("/api/workout-plans/{plan_id}/log-set", response_model=WorkoutPlan)
async def log_workout_set_endpoint(
    plan_id: str,
    payload: LogWorkoutSetRequest,
    user: UserProfile = Depends(get_current_user),
) -> WorkoutPlan:
    plan = await db.get_workout_plan(plan_id, user.id)
    if not plan:
        raise HTTPException(status_code=404, detail="Workout plan not found")
    return await log_workout_set(
        user.id,
        plan,
        day_number=payload.day_number,
        exercise_id=payload.exercise_id,
        set_number=payload.set_number,
        weight_kg=payload.weight_kg,
        reps=payload.reps,
        completed=payload.completed,
    )


@app.post("/api/workout-plans/{plan_id}/coach", response_model=CoachAdjustWorkoutResponse)
async def coach_adjust_workout_endpoint(
    plan_id: str,
    payload: CoachAdjustWorkoutRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> CoachAdjustWorkoutResponse:
    plan = await db.get_workout_plan(plan_id, user.id)
    if not plan:
        raise HTTPException(status_code=404, detail="Workout plan not found")
    lang = _req_lang(request, payload.lang, payload.instruction)
    updated, reply, swapped_name, logged_count = await coach_adjust_workout(
        user.id,
        plan,
        day_number=payload.day_number,
        instruction=payload.instruction,
        exercise_id=payload.exercise_id,
        lang=lang,
    )
    return CoachAdjustWorkoutResponse(
        plan=updated,
        agent_reply=reply,
        swapped_exercise_name=swapped_name,
        logged_sets_count=logged_count,
    )


@app.post("/api/workout-plans/{plan_id}/match-diet", response_model=DietPlanActionResponse)
async def match_diet_from_workout(
    plan_id: str,
    user: UserProfile = Depends(get_current_user),
) -> DietPlanActionResponse:
    """Gym -> Diet Brain Sync: generate a matching diet aligned to training days, gym time & rest days."""
    workout = await db.get_workout_plan(plan_id, user.id)
    if not workout:
        raise HTTPException(status_code=404, detail="Workout plan not found")
    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(status_code=402, detail="Out of token fuel — refill to build a matching diet.")
    cal_prefs = await db.get_or_create_calendar_prefs(user.id)
    diet_plan, events_created = await generate_matching_diet_for_workout(
        user.id, workout, timezone_name=cal_prefs.timezone
    )
    reply = (
        f"შეიქმნა ვარჯიშთან სინქრონიზებული დიეტა „{diet_plan.title}“ ({events_created} კვება კალენდარში)!"
        if diet_plan.lang == "ka"
        else f"Built matching diet “{diet_plan.title}” synced to your training & rest days ({events_created} meals added to calendar)!"
    )
    return DietPlanActionResponse(plan=diet_plan, calendar_events_created=events_created, agent_reply=reply)


@app.post("/api/workout-plans/snap-equipment", response_model=SnapEquipmentResponse)
async def snap_gym_equipment_endpoint(
    request: Request,
    file: UploadFile = File(...),
    mode: str = Form("explain"),
    instruction: str = Form(""),
    attach_to_calendar: bool = Form(True),
    timezone_name: str = Form("Asia/Tbilisi"),
    lang: str = Form("en"),
    user: UserProfile = Depends(get_current_user),
) -> SnapEquipmentResponse:
    img_bytes = await file.read()
    if not img_bytes:
        raise HTTPException(status_code=400, detail="Empty image upload.")
    if len(img_bytes) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image too large (max 12MB).")
    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(status_code=402, detail="Out of token fuel — refill to use Vision Coach.")

    safe_mode: str = "build_workout" if mode == "build_workout" else "explain"
    req_lang = _req_lang(request, lang if lang in ("en", "ka") else None, instruction)
    return await analyze_gym_equipment_snap(
        user.id,
        img_bytes,
        mime_type=file.content_type or "image/jpeg",
        mode=safe_mode,  # type: ignore[arg-type]
        instruction=instruction,
        attach_to_calendar=attach_to_calendar,
        timezone_name=timezone_name,
        lang=req_lang,
    )


@app.delete("/api/workout-plans/{plan_id}")
async def delete_workout_plan_endpoint(
    plan_id: str,
    remove_calendar_events: bool = True,
    user: UserProfile = Depends(get_current_user),
) -> dict[str, str]:
    plan = await db.get_workout_plan(plan_id, user.id)
    if not plan:
        raise HTTPException(status_code=404, detail="Workout plan not found")
    if remove_calendar_events and plan.calendar_attached:
        await detach_workout_plan_from_calendar(user.id, plan)
    await db.delete_workout_plan(plan_id, user.id)
    all_plans = await db.list_workout_plans(user.id)
    await event_bus.publish(
        user.id, "workout.updated", {"plans": [p.model_dump(mode="json") for p in all_plans]}
    )
    return {"status": "deleted", "id": plan_id}


@app.get("/api/events")
async def stream_events(user: UserProfile = Depends(get_current_user)) -> EventSourceResponse:
    return EventSourceResponse(event_bus.subscribe(user.id))


# ---------- 7. Executive Admin Dashboard (/api/admin/*) ----------


async def require_admin(request: Request) -> dict[str, Any]:
    raw = _extract_raw_token(request)
    if not raw:
        raise HTTPException(status_code=401, detail="Admin authentication required.")
    payload = await verify_admin_token(raw)
    if not payload:
        raise HTTPException(status_code=401, detail="Admin session invalid or expired.")
    return payload


@app.post("/api/admin/login", response_model=AdminLoginResponse)
async def admin_login(payload: AdminLoginRequest, request: Request) -> AdminLoginResponse:
    ip = _client_ip(request)
    rl_key = f"admin:login:fail:{sha3_key(ip)}"
    fails_obj = await guard_cache.get_json(rl_key)
    fails = int(fails_obj.get("count", 0)) if isinstance(fails_obj, dict) else 0
    if fails >= 5:
        raise HTTPException(status_code=429, detail="Too many failed admin login attempts. Try again in 15 minutes.")

    if not verify_admin_credentials(payload.username, payload.password):
        await guard_cache.set_json(rl_key, {"count": fails + 1}, ttl_seconds=900)
        raise HTTPException(status_code=401, detail="Invalid admin username or password.")

    await guard_cache.delete_key(rl_key)
    token, expires_at = mint_admin_token(payload.username.strip(), ttl_hours=24)
    return AdminLoginResponse(token=token, username=payload.username.strip(), expires_at=expires_at)


@app.post("/api/admin/logout")
async def admin_logout(request: Request, _admin: dict[str, Any] = Depends(require_admin)) -> dict[str, bool]:
    raw = _extract_raw_token(request)
    if raw:
        await revoke_admin_token(raw)
    return {"ok": True}


@app.get("/api/admin/overview")
async def admin_overview(_admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return await get_admin_overview(storage_mode=storage.mode, redis_enabled=event_bus.redis_connected)


@app.get("/api/admin/users")
async def admin_users(
    search: str = "",
    plan: str = "all",
    limit: int = 100,
    offset: int = 0,
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    return await list_admin_users(search=search, plan_filter=plan, limit=limit, offset=offset)


@app.get("/api/admin/users/{user_id}")
async def admin_user_detail(
    user_id: str,
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    detail = await get_admin_user_detail(user_id)
    if not detail:
        raise HTTPException(status_code=404, detail="User not found")
    return detail


@app.patch("/api/admin/users/{user_id}")
async def admin_update_user(
    user_id: str,
    payload: AdminUpdateUserRequest,
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    detail = await update_admin_user(
        user_id,
        plan_tier=payload.plan_tier,
        add_tokens=payload.add_tokens,
        set_tokens_limit=payload.set_tokens_limit,
        subscription_days=payload.subscription_days,
        auto_renew_enabled=payload.auto_renew_enabled,
    )
    if not detail:
        raise HTTPException(status_code=404, detail="User not found")
    # Push live wallet update to the user's open app if connected
    try:
        wallet = await db.get_token_wallet(user_id)
        await event_bus.publish(user_id, "tokens.updated", wallet.model_dump(mode="json"))
    except Exception:
        pass
    return detail


@app.delete("/api/admin/users/{user_id}")
async def admin_delete_user(
    user_id: str,
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    ok = await delete_admin_user(user_id)
    if not ok:
        raise HTTPException(status_code=404, detail="User not found")
    return {"deleted": True, "id": user_id}


@app.get("/api/admin/payments")
async def admin_payments(
    status: str = "all",
    limit: int = 100,
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    return await list_admin_payments(status_filter=status, limit=limit)


@app.get("/api/admin/activity")
async def admin_activity(
    limit: int = 50,
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    return await get_admin_live_activity(limit=limit)


# ---------- 8. Agentic Cinema / Personalized Movie Concierge (/api/movies/*) ----------


@app.get("/api/movies", response_model=MoviesSnapshotResponse)
async def get_movies_snapshot(user: UserProfile = Depends(get_current_user)) -> MoviesSnapshotResponse:
    profile = await db.get_or_create_movie_profile(user.id)
    movies = await db.list_user_movies(user.id)
    return MoviesSnapshotResponse(profile=profile, movies=movies)


@app.get("/api/movies/search", response_model=MovieSearchResponse)
async def search_movies_endpoint(
    q: str = "",
    _user: UserProfile = Depends(get_current_user),
) -> MovieSearchResponse:
    results = await search_movies_live(q, limit=8)
    return MovieSearchResponse(results=results)


@app.post("/api/movies/suggest", response_model=SuggestMoviesResponse)
async def suggest_movies_endpoint(
    payload: SuggestMoviesRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> SuggestMoviesResponse:
    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(status_code=402, detail="Out of token fuel — refill to get movie suggestions.")
    lang = _req_lang(request, payload.lang, payload.prompt)
    try:
        items, profile, reply = await suggest_personalized_movies(
            user.id,
            prompt=payload.prompt,
            media_type=payload.media_type,
            count=payload.count,
            lang=lang,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Movie suggestion failed for user %s", user.id)
        raise HTTPException(
            status_code=502,
            detail=(
                f"ფილმების შერჩევა ვერ მოხერხდა ({str(exc)[:120]}). სცადე კიდევ ერთხელ."
                if lang == "ka"
                else f"Could not curate movie picks ({str(exc)[:120]}). Please try again."
            ),
        )
    return SuggestMoviesResponse(suggestions=items, profile=profile, agent_reply=reply)


@app.post("/api/movies/favorites", response_model=MoviesSnapshotResponse)
async def add_favorite_movie_endpoint(
    payload: AddFavoriteMovieRequest,
    user: UserProfile = Depends(get_current_user),
) -> MoviesSnapshotResponse:
    await add_favorite_movie(
        user.id,
        title=payload.title,
        imdb_id=payload.imdb_id,
        media_type=payload.media_type,
        year=payload.year,
        poster_url=payload.poster_url,
        status=payload.status,
        reaction=payload.reaction,
        user_note=payload.user_note,
    )
    profile = await db.get_or_create_movie_profile(user.id)
    movies = await db.list_user_movies(user.id)
    return MoviesSnapshotResponse(profile=profile, movies=movies)


@app.patch("/api/movies/profile", response_model=MovieTasteProfile)
async def update_movie_profile_endpoint(
    payload: UpdateMovieProfileRequest,
    user: UserProfile = Depends(get_current_user),
) -> MovieTasteProfile:
    profile = await db.update_movie_profile(
        user.id,
        favorite_genres=payload.favorite_genres,
        disliked_genres=payload.disliked_genres,
        favorite_directors=payload.favorite_directors,
        preferred_languages=payload.preferred_languages,
        taste_notes=payload.taste_notes,
    )
    movies = await db.list_user_movies(user.id)
    await event_bus.publish(
        user.id,
        "movies.updated",
        {"profile": profile.model_dump(mode="json"), "movies": [m.model_dump(mode="json") for m in movies]},
    )
    return profile


@app.patch("/api/movies/{movie_id}", response_model=MoviesSnapshotResponse)
async def update_movie_endpoint(
    movie_id: str,
    payload: UpdateMovieRequest,
    user: UserProfile = Depends(get_current_user),
) -> MoviesSnapshotResponse:
    existing = await db.get_user_movie(movie_id, user.id)
    if not existing:
        raise HTTPException(status_code=404, detail="Movie not found")
    prev_rx = existing.reaction

    next_status = payload.status
    if next_status is None and payload.reaction is not None:
        if payload.reaction in ("loved", "liked") and existing.status == "suggested":
            next_status = "watched"
        elif payload.reaction == "disliked":
            next_status = "dismissed"

    updated = await db.update_user_movie(
        movie_id,
        user.id,
        status=next_status,
        reaction=payload.reaction,
        user_note=payload.user_note,
    )
    assert updated is not None
    profile = await learn_from_movie_reaction(user.id, updated, previous_reaction=prev_rx)
    movies = await db.list_user_movies(user.id)
    await event_bus.publish(
        user.id,
        "movies.updated",
        {"profile": profile.model_dump(mode="json"), "movies": [m.model_dump(mode="json") for m in movies]},
    )
    return MoviesSnapshotResponse(profile=profile, movies=movies)


@app.post("/api/movies/{movie_id}/schedule", response_model=ScheduleMovieNightResponse)
async def schedule_movie_night_endpoint(
    movie_id: str,
    payload: ScheduleMovieNightRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> ScheduleMovieNightResponse:
    movie = await db.get_user_movie(movie_id, user.id)
    if not movie:
        raise HTTPException(status_code=404, detail="Movie not found")
    lang = _req_lang(request, payload.lang)
    updated, ev, reply = await schedule_movie_night(
        user.id,
        movie,
        date_iso=payload.date_iso,
        time_local=payload.time_local,
        timezone_name=payload.timezone,
        lang=lang,
    )
    return ScheduleMovieNightResponse(movie=updated, calendar_event=ev, agent_reply=reply)


@app.delete("/api/movies/{movie_id}")
async def delete_movie_endpoint(
    movie_id: str,
    user: UserProfile = Depends(get_current_user),
) -> dict[str, str]:
    ok = await db.delete_user_movie(movie_id, user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Movie not found")
    profile = await db.get_or_create_movie_profile(user.id)
    movies = await db.list_user_movies(user.id)
    await event_bus.publish(
        user.id,
        "movies.updated",
        {"profile": profile.model_dump(mode="json"), "movies": [m.model_dump(mode="json") for m in movies]},
    )
    return {"status": "deleted", "id": movie_id}


# ---------- 9. Agentic Hydration / Drink Water Coach (/api/hydration/*) ----------


@app.get("/api/hydration", response_model=HydrationSnapshotResponse)
async def get_hydration_endpoint(
    user: UserProfile = Depends(get_current_user),
) -> HydrationSnapshotResponse:
    return await build_hydration_snapshot(user.id)


@app.post("/api/hydration/plan", response_model=HydrationActionResponse)
async def create_hydration_plan_endpoint(
    payload: CreateHydrationPlanRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> HydrationActionResponse:
    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(status_code=402, detail="Out of token fuel — refill to build your hydration plan.")
    lang = _req_lang(request, payload.lang, payload.prompt)
    try:
        plan, cal_count, reply = await generate_hydration_plan(
            user.id,
            prompt=payload.prompt,
            weight_kg=payload.weight_kg,
            height_cm=payload.height_cm,
            age=payload.age,
            activity_level=payload.activity_level,
            health_conditions=payload.health_conditions,
            wake_time=payload.wake_time,
            sleep_time=payload.sleep_time,
            schedule_span=payload.schedule_span,
            attach_to_calendar=payload.attach_to_calendar,
            timezone_name=payload.timezone,
            lang=lang,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Hydration plan creation failed for user %s", user.id)
        raise HTTPException(
            status_code=502,
            detail=(
                f"წყლის გეგმის შექმნა ვერ მოხერხდა ({str(exc)[:120]})."
                if lang == "ka"
                else f"Could not create hydration plan ({str(exc)[:120]})."
            ),
        )
    snap = await build_hydration_snapshot(user.id)
    return HydrationActionResponse(
        plan=plan,
        today_log=snap.today_log,
        recent_logs=snap.recent_logs,
        streak_days=snap.streak_days,
        calendar_events_created=cal_count,
        agent_reply=reply,
    )


@app.post("/api/hydration/extend", response_model=HydrationActionResponse)
async def extend_hydration_endpoint(
    payload: ExtendHydrationRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> HydrationActionResponse:
    lang = _req_lang(request, payload.lang)
    try:
        plan, cal_count, reply = await extend_hydration_plan(
            user.id,
            mode=payload.mode,
            attach_to_calendar=payload.attach_to_calendar,
            lang=lang,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    snap = await build_hydration_snapshot(user.id)
    return HydrationActionResponse(
        plan=plan,
        today_log=snap.today_log,
        recent_logs=snap.recent_logs,
        streak_days=snap.streak_days,
        calendar_events_created=cal_count,
        agent_reply=reply,
    )


@app.post("/api/hydration/log", response_model=HydrationSnapshotResponse)
async def log_water_endpoint(
    payload: LogWaterRequest,
    user: UserProfile = Depends(get_current_user),
) -> HydrationSnapshotResponse:
    return await log_water_intake(
        user.id,
        slot_id=payload.slot_id,
        add_ml=payload.add_ml,
        date_iso=payload.date_iso,
    )


@app.post("/api/hydration/agent", response_model=HydrationActionResponse)
async def hydration_agent_command_endpoint(
    payload: HydrationAgentCommandRequest,
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> HydrationActionResponse:
    wallet = await db.get_token_wallet(user.id)
    if wallet.tokens_remaining <= 0:
        raise HTTPException(status_code=402, detail="Out of token fuel — refill to adjust your water schedule.")
    lang = _req_lang(request, payload.lang, payload.instruction)
    snap, cal_count, reply = await handle_hydration_agent_command(
        user.id,
        payload.instruction,
        lang=lang,
    )
    return HydrationActionResponse(
        plan=snap.plan,
        today_log=snap.today_log,
        recent_logs=snap.recent_logs,
        streak_days=snap.streak_days,
        calendar_events_created=cal_count,
        agent_reply=reply,
    )


@app.post("/api/hydration/sync-calendar", response_model=HydrationActionResponse)
async def sync_hydration_calendar_endpoint(
    request: Request,
    user: UserProfile = Depends(get_current_user),
) -> HydrationActionResponse:
    lang = _req_lang(request)
    try:
        plan, cal_count, reply = await resync_hydration_calendar(user.id, lang=lang)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    snap = await build_hydration_snapshot(user.id)
    return HydrationActionResponse(
        plan=plan,
        today_log=snap.today_log,
        recent_logs=snap.recent_logs,
        streak_days=snap.streak_days,
        calendar_events_created=cal_count,
        agent_reply=reply,
    )


@app.patch("/api/hydration/reminders", response_model=HydrationSnapshotResponse)
async def toggle_hydration_reminders_endpoint(
    enabled: bool = True,
    user: UserProfile = Depends(get_current_user),
) -> HydrationSnapshotResponse:
    try:
        return await sync_hydration_reminders_toggle(user.id, enabled)
    except ValueError:
        raise HTTPException(status_code=404, detail="No hydration plan found")


@app.delete("/api/hydration/plan")
async def delete_hydration_plan_endpoint(
    user: UserProfile = Depends(get_current_user),
) -> dict[str, str]:
    plan = await db.get_hydration_plan(user.id)
    if plan and plan.calendar_event_ids:
        await detach_hydration_from_calendar(user.id, plan)
    await db.delete_hydration_plan(user.id)
    return {"status": "deleted"}
