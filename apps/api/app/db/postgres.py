import asyncio
import json
import logging
import math
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import TypeAdapter

logger = logging.getLogger("do-agentic.db")

from app.config import get_settings
from app.llm import ModelTask, resolve_model_for_tier, resolve_tier_spec
from app.schemas.models import (
    ActivityEvent,
    AttachmentMeta,
    AutonomyLevel,
    BriefingPrefs,
    CalendarEvent,
    CalendarPrefs,
    DecisionCardPayload,
    DietDay,
    DietGoalType,
    DietGroceryItem,
    DietPlan,
    FinalArtifact,
    GoalResponse,
    GoalStatus,
    HydrationDayLog,
    HydrationPlan,
    HydrationSlot,
    MemoryItem,
    MissionState,
    MorningBriefing,
    MovieItem,
    MovieTasteProfile,
    NoteAccent,
    NoteCategory,
    NoteChecklistItem,
    PaymentOrderSummary,
    PublicLockWinner,
    QuickNote,
    SavedCardInfo,
    TokenUsageEntry,
    TokenWallet,
    UserProfile,
    WatcherItem,
    WatcherStatus,
    WorkoutDay,
    WorkoutGoalType,
    WorkoutPlan,
)

_card_adapter = TypeAdapter(DecisionCardPayload)


def _format_vector(embedding: list[float]) -> str:
    return "[" + ",".join(f"{x:.8f}" for x in embedding) + "]"


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na > 0 and nb > 0 else 0.0


class Database:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.pool: AsyncConnectionPool | None = None
        self.has_pgvector: bool = False
        self._recover_lock = asyncio.Lock()
        self._last_recover_at: float = 0.0

    def _build_pool(self) -> AsyncConnectionPool:
        return AsyncConnectionPool(
            conninfo=self.settings.normalized_database_url,
            min_size=1,
            max_size=6,
            open=False,
            check=AsyncConnectionPool.check_connection,
            max_idle=120.0,
            max_lifetime=1200.0,
            reconnect_timeout=600.0,
            timeout=12.0,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
                "connect_timeout": 10,
                "keepalives": 1,
                "keepalives_idle": 30,
                "keepalives_interval": 10,
                "keepalives_count": 3,
            },
        )

    async def open(self) -> None:
        self.pool = self._build_pool()
        await self.pool.open()
        await self.init_schema()

    async def recover_pool(self) -> None:
        """Self-heal a wedged or exhausted connection pool (e.g. after a Postgres restart)."""
        async with self._recover_lock:
            now = time.monotonic()
            if now - self._last_recover_at < 5.0:
                return
            self._last_recover_at = now
            logger.warning("Recovering PostgreSQL connection pool after timeout / disconnect")
            old_pool = self.pool
            new_pool = self._build_pool()
            try:
                await new_pool.open(wait=True, timeout=15.0)
                self.pool = new_pool
                logger.info("PostgreSQL connection pool recovered cleanly")
            except Exception as exc:
                logger.error("PostgreSQL pool recovery attempt failed: %s", exc)
                try:
                    await new_pool.close()
                except Exception:
                    pass
                return
            if old_pool is not None:
                try:
                    await old_pool.close(timeout=5.0)
                except Exception:
                    pass

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None

    async def init_schema(self) -> None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            try:
                await conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")
                self.has_pgvector = True
            except Exception:
                self.has_pgvector = False
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL DEFAULT 'Director',
                    agent_name TEXT NOT NULL DEFAULT 'Atlas',
                    code_lookup TEXT UNIQUE NOT NULL,
                    code_hash TEXT NOT NULL,
                    plan_tier TEXT NOT NULL DEFAULT 'free',
                    tokens_limit BIGINT NOT NULL DEFAULT 50000,
                    tokens_used BIGINT NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS plan_tier TEXT NOT NULL DEFAULT 'free';")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS tokens_limit BIGINT NOT NULL DEFAULT 50000;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS tokens_used BIGINT NOT NULL DEFAULT 0;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS subscription_status TEXT NOT NULL DEFAULT 'none';")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS subscription_expires_at TIMESTAMPTZ;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS bog_saved_parent_order_id TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS bog_sub_parent_order_id TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS bog_saved_card_brand TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS bog_saved_card_mask TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS bog_saved_card_expiry TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS bog_saved_card_mode TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS bog_saved_plan_id TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS auto_renew_enabled BOOLEAN NOT NULL DEFAULT FALSE;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_renewal_attempt_at TIMESTAMPTZ;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_renewal_error TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS voiceprint_json JSONB;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS handle TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS secret_prompt_enc TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS secret_prompt_mode TEXT NOT NULL DEFAULT 'direct';")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS calendar_feed_token TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS telegram_chat_id BIGINT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS telegram_username TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS telegram_link_code TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS telegram_link_expires TIMESTAMPTZ;")
            await conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_handle ON users (handle) WHERE handle IS NOT NULL;"
            )
            await conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_cal_feed_token ON users (calendar_feed_token) WHERE calendar_feed_token IS NOT NULL;"
            )
            await conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_tg_chat ON users (telegram_chat_id) WHERE telegram_chat_id IS NOT NULL;"
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS token_ledger (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    goal_id TEXT,
                    operation TEXT NOT NULL,
                    prompt_tokens INT NOT NULL DEFAULT 0,
                    completion_tokens INT NOT NULL DEFAULT 0,
                    total_tokens INT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_ledger_user_created ON token_ledger (user_id, created_at DESC);"
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS payment_orders (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    plan_id TEXT NOT NULL,
                    tokens_amount BIGINT NOT NULL,
                    amount_gel NUMERIC(10, 2) NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'GEL',
                    provider TEXT NOT NULL,
                    bog_order_id TEXT,
                    redirect_url TEXT,
                    goal_id TEXT,
                    pending_intent TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    paid_at TIMESTAMPTZ
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_orders_user_created ON payment_orders (user_id, created_at DESC);"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_orders_bog_id ON payment_orders (bog_order_id);"
            )
            await conn.execute("ALTER TABLE payment_orders ADD COLUMN IF NOT EXISTS save_card_mode TEXT;")
            await conn.execute(
                "ALTER TABLE payment_orders ADD COLUMN IF NOT EXISTS is_auto_renewal BOOLEAN NOT NULL DEFAULT FALSE;"
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pq_keys (
                    key_id TEXT PRIMARY KEY,
                    algorithm TEXT NOT NULL,
                    public_key BYTEA NOT NULL,
                    secret_key BYTEA NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    expires_at TIMESTAMPTZ NOT NULL,
                    expires_epoch BIGINT,
                    pq_signature BYTEA,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS expires_epoch BIGINT;")
            await conn.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS pq_signature BYTEA;")
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS goals (
                    id TEXT PRIMARY KEY,
                    user_id TEXT,
                    thread_id TEXT NOT NULL,
                    raw_intent TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'working',
                    autonomy TEXT NOT NULL DEFAULT 'prep',
                    current_step TEXT,
                    card_json JSONB,
                    mission_json JSONB,
                    artifact_json JSONB,
                    attachments_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    recalled_memories_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute("ALTER TABLE goals ADD COLUMN IF NOT EXISTS mission_json JSONB;")
            await conn.execute("ALTER TABLE goals ADD COLUMN IF NOT EXISTS user_id TEXT;")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_goals_user ON goals (user_id, updated_at DESC);")

            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS activity_events (
                    id TEXT PRIMARY KEY,
                    user_id TEXT,
                    goal_id TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
                    message TEXT NOT NULL,
                    step_type TEXT NOT NULL DEFAULT 'info',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute("ALTER TABLE activity_events ADD COLUMN IF NOT EXISTS user_id TEXT;")
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_activity_user_created ON activity_events (user_id, created_at DESC);"
            )

            if self.has_pgvector:
                await conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS memories (
                        id TEXT PRIMARY KEY,
                        user_id TEXT,
                        content TEXT NOT NULL,
                        category TEXT NOT NULL DEFAULT 'preference',
                        embedding vector(1536) NOT NULL,
                        source_goal_id TEXT REFERENCES goals(id) ON DELETE SET NULL,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """
                )
            else:
                await conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS memories (
                        id TEXT PRIMARY KEY,
                        user_id TEXT,
                        content TEXT NOT NULL,
                        category TEXT NOT NULL DEFAULT 'preference',
                        embedding DOUBLE PRECISION[] NOT NULL,
                        source_goal_id TEXT REFERENCES goals(id) ON DELETE SET NULL,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """
                )
            await conn.execute("ALTER TABLE memories ADD COLUMN IF NOT EXISTS user_id TEXT;")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_memories_user ON memories (user_id);")

            # Web Push VAPID keys + device subscriptions + Agentic Calendar
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS vapid_keys (
                    key_id TEXT PRIMARY KEY,
                    public_key TEXT NOT NULL,
                    private_pem TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS push_subscriptions (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    endpoint TEXT NOT NULL UNIQUE,
                    p256dh TEXT NOT NULL,
                    auth TEXT NOT NULL,
                    user_agent TEXT NOT NULL DEFAULT '',
                    lang TEXT NOT NULL DEFAULT 'en',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_push_subs_user ON push_subscriptions (user_id);"
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_calendar_prefs (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    default_reminders INTEGER[] NOT NULL DEFAULT '{60,0}',
                    timezone TEXT NOT NULL DEFAULT 'Asia/Tbilisi',
                    quiet_hours_start INT,
                    quiet_hours_end INT,
                    push_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                    agent_note TEXT NOT NULL DEFAULT '',
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS calendar_events (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    goal_id TEXT REFERENCES goals(id) ON DELETE SET NULL,
                    title TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    location TEXT NOT NULL DEFAULT '',
                    starts_at TIMESTAMPTZ NOT NULL,
                    ends_at TIMESTAMPTZ,
                    all_day BOOLEAN NOT NULL DEFAULT FALSE,
                    status TEXT NOT NULL DEFAULT 'scheduled',
                    source TEXT NOT NULL DEFAULT 'agent',
                    remind_before_mins INTEGER[] NOT NULL DEFAULT '{60,0}',
                    sent_reminders INTEGER[] NOT NULL DEFAULT '{}',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cal_events_user_start ON calendar_events (user_id, starts_at ASC);"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cal_events_scheduled ON calendar_events (status, starts_at ASC);"
            )

            # Quick Notes (per-user, nicely AI-rendered & persisted in Postgres)
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS quick_notes (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    raw_content TEXT NOT NULL,
                    rendered_markdown TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'note',
                    tags TEXT[] NOT NULL DEFAULT '{}',
                    checklist_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    accent_color TEXT NOT NULL DEFAULT 'amber',
                    pinned BOOLEAN NOT NULL DEFAULT FALSE,
                    ai_polished BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_quick_notes_user_updated ON quick_notes (user_id, pinned DESC, updated_at DESC);"
            )

            # Proactive Morning Briefings
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_briefing_prefs (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    enabled BOOLEAN NOT NULL DEFAULT TRUE,
                    time_local TEXT NOT NULL DEFAULT '08:30',
                    timezone TEXT NOT NULL DEFAULT 'Asia/Tbilisi',
                    voice_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                    voice_name TEXT NOT NULL DEFAULT 'nova',
                    last_sent_date TEXT,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS morning_briefings (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    briefing_date TEXT NOT NULL,
                    headline TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    highlights_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    action_focus TEXT NOT NULL DEFAULT '',
                    spoken_script TEXT NOT NULL DEFAULT '',
                    lang TEXT NOT NULL DEFAULT 'en',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_briefings_user_created ON morning_briefings (user_id, created_at DESC);"
            )

            # Autonomous Background Watchers
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS watchers (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    condition_prompt TEXT NOT NULL,
                    search_query TEXT NOT NULL DEFAULT '',
                    target_url TEXT,
                    cadence_hours INT NOT NULL DEFAULT 24,
                    status TEXT NOT NULL DEFAULT 'active',
                    last_checked_at TIMESTAMPTZ,
                    last_result_summary TEXT NOT NULL DEFAULT '',
                    triggered_at TIMESTAMPTZ,
                    triggered_goal_id TEXT,
                    check_count INT NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_watchers_user_status ON watchers (user_id, updated_at DESC);"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_watchers_active_checked ON watchers (status, last_checked_at ASC);"
            )

            # 1-Tap Shareable Dossiers & Notes (Public read-only snapshots)
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS shared_items (
                    slug TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    kind TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    subtitle TEXT NOT NULL DEFAULT '',
                    creator_name TEXT NOT NULL DEFAULT 'Atlas',
                    payload_json JSONB NOT NULL,
                    views INT NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_shared_user_source ON shared_items (user_id, kind, source_id);"
            )

            # Viral "Crack My AI Lock" Public Throwaway Challenges (100% isolated from real accounts!)
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public_lock_games (
                    slug TEXT PRIMARY KEY,
                    creator_user_id TEXT,
                    creator_name TEXT NOT NULL,
                    title TEXT NOT NULL,
                    teaser TEXT NOT NULL DEFAULT '',
                    secret_prompt_enc TEXT NOT NULL,
                    secret_prompt_mode TEXT NOT NULL DEFAULT 'direct',
                    attempts_count INT NOT NULL DEFAULT 0,
                    cracked_count INT NOT NULL DEFAULT 0,
                    recent_winners_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )

            # Agentic Diet Plans (Full recipes, macros, YouTube links & calendar sync)
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS diet_plans (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    raw_prompt TEXT NOT NULL DEFAULT '',
                    goal_type TEXT NOT NULL DEFAULT 'balanced',
                    days_count INT NOT NULL DEFAULT 3,
                    start_date TEXT NOT NULL,
                    daily_calories_target INT NOT NULL DEFAULT 2000,
                    daily_protein_g INT NOT NULL DEFAULT 120,
                    daily_carbs_g INT NOT NULL DEFAULT 200,
                    daily_fat_g INT NOT NULL DEFAULT 65,
                    hydration_tip TEXT NOT NULL DEFAULT '',
                    days_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    grocery_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    calendar_attached BOOLEAN NOT NULL DEFAULT FALSE,
                    calendar_events_count INT NOT NULL DEFAULT 0,
                    linked_workout_plan_id TEXT,
                    lang TEXT NOT NULL DEFAULT 'en',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute("ALTER TABLE diet_plans ADD COLUMN IF NOT EXISTS linked_workout_plan_id TEXT;")
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_diet_plans_user_updated ON diet_plans (user_id, updated_at DESC);"
            )

            # Agentic Gym Workout Plans (Splits, YouTube form, Progressive Overload & Calendar Sync)
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS workout_plans (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    raw_prompt TEXT NOT NULL DEFAULT '',
                    goal_type TEXT NOT NULL DEFAULT 'hypertrophy',
                    days_per_week INT NOT NULL DEFAULT 4,
                    total_days INT NOT NULL DEFAULT 7,
                    default_time_local TEXT NOT NULL DEFAULT '18:30',
                    start_date TEXT NOT NULL,
                    experience_level TEXT NOT NULL DEFAULT 'intermediate',
                    equipment_notes TEXT NOT NULL DEFAULT '',
                    progression_rule TEXT NOT NULL DEFAULT '',
                    days_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    calendar_attached BOOLEAN NOT NULL DEFAULT FALSE,
                    calendar_events_count INT NOT NULL DEFAULT 0,
                    linked_diet_plan_id TEXT,
                    lang TEXT NOT NULL DEFAULT 'en',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_workout_plans_user_updated ON workout_plans (user_id, updated_at DESC);"
            )

            # Agentic Cinema / Personalized Movie Concierge (Taste DNA + Library + Recommendations)
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_movie_profile (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    favorite_genres TEXT[] NOT NULL DEFAULT '{}',
                    disliked_genres TEXT[] NOT NULL DEFAULT '{}',
                    favorite_directors TEXT[] NOT NULL DEFAULT '{}',
                    preferred_languages TEXT[] NOT NULL DEFAULT '{}',
                    preferred_moods TEXT[] NOT NULL DEFAULT '{}',
                    taste_summary TEXT NOT NULL DEFAULT '',
                    taste_notes TEXT NOT NULL DEFAULT '',
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_movies (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    imdb_id TEXT,
                    title TEXT NOT NULL,
                    media_type TEXT NOT NULL DEFAULT 'movie',
                    year INT,
                    runtime_mins INT,
                    imdb_rating REAL,
                    genres TEXT[] NOT NULL DEFAULT '{}',
                    director TEXT NOT NULL DEFAULT '',
                    cast_list TEXT[] NOT NULL DEFAULT '{}',
                    poster_url TEXT NOT NULL DEFAULT '',
                    trailer_url TEXT NOT NULL DEFAULT '',
                    imdb_url TEXT NOT NULL DEFAULT '',
                    watch_url TEXT NOT NULL DEFAULT '',
                    overview TEXT NOT NULL DEFAULT '',
                    why_for_you TEXT NOT NULL DEFAULT '',
                    match_score INT NOT NULL DEFAULT 88,
                    status TEXT NOT NULL DEFAULT 'suggested',
                    reaction TEXT NOT NULL DEFAULT 'none',
                    user_note TEXT NOT NULL DEFAULT '',
                    calendar_event_id TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_user_movies_user_updated ON user_movies (user_id, updated_at DESC);"
            )
            await conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_user_movies_user_imdb ON user_movies (user_id, imdb_id) WHERE imdb_id IS NOT NULL;"
            )

            # Agentic Hydration / Drink Water Coach (Plans + Daily Logs)
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS hydration_plans (
                    id TEXT PRIMARY KEY,
                    user_id TEXT UNIQUE NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    raw_profile_prompt TEXT NOT NULL DEFAULT '',
                    weight_kg REAL,
                    height_cm REAL,
                    age INT,
                    activity_level TEXT NOT NULL DEFAULT 'moderate',
                    health_conditions TEXT NOT NULL DEFAULT '',
                    wake_time TEXT NOT NULL DEFAULT '07:30',
                    sleep_time TEXT NOT NULL DEFAULT '23:00',
                    daily_target_ml INT NOT NULL DEFAULT 2500,
                    calculation_rationale TEXT NOT NULL DEFAULT '',
                    medical_safety_note TEXT NOT NULL DEFAULT '',
                    slots_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    schedule_span TEXT NOT NULL DEFAULT 'month',
                    start_date TEXT NOT NULL,
                    active_until TEXT NOT NULL,
                    timezone TEXT NOT NULL DEFAULT 'Asia/Tbilisi',
                    push_reminders_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                    calendar_attached BOOLEAN NOT NULL DEFAULT FALSE,
                    calendar_events_count INT NOT NULL DEFAULT 0,
                    calendar_event_ids TEXT[] NOT NULL DEFAULT '{}',
                    lang TEXT NOT NULL DEFAULT 'en',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS hydration_logs (
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    date_iso TEXT NOT NULL,
                    total_ml INT NOT NULL DEFAULT 0,
                    target_ml INT NOT NULL DEFAULT 2500,
                    completed_slot_ids TEXT[] NOT NULL DEFAULT '{}',
                    extra_ml INT NOT NULL DEFAULT 0,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (user_id, date_iso)
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_hydration_logs_user_date ON hydration_logs (user_id, date_iso DESC);"
            )

    # ---------- Users & Sessions ----------

    @staticmethod
    def _row_to_user(row: dict[str, Any]) -> UserProfile:
        vp = row.get("voiceprint_json") or {}
        samples = vp.get("samples", []) if isinstance(vp, dict) else []
        mode = row.get("secret_prompt_mode") or "direct"
        return UserProfile(
            id=row["id"],
            display_name=row["display_name"],
            agent_name=row["agent_name"],
            handle=row.get("handle"),
            has_secret_prompt=bool(row.get("secret_prompt_enc")),
            secret_prompt_mode="challenge" if mode == "challenge" else "direct",
            voice_enrolled=len(samples) > 0,
            voice_samples=len(samples),
            created_at=row["created_at"],
        )

    async def get_user_voiceprint_samples(self, user_id: str) -> list[list[float]]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute("SELECT voiceprint_json FROM users WHERE id = %s;", (user_id,))
            row = await cur.fetchone()
            if not row or not row.get("voiceprint_json"):
                return []
            vp = row["voiceprint_json"]
            if isinstance(vp, dict) and isinstance(vp.get("samples"), list):
                return [list(s) for s in vp["samples"] if isinstance(s, list) and s]
            return []

    async def add_user_voiceprint_sample(
        self,
        user_id: str,
        vector: list[float],
        max_samples: int = 5,
    ) -> int:
        assert self.pool is not None
        existing = await self.get_user_voiceprint_samples(user_id)
        updated = (existing + [vector])[-max_samples:]
        payload = {"samples": updated, "version": "mfcc35-v1"}
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE users SET voiceprint_json = %s::jsonb WHERE id = %s;",
                (json.dumps(payload), user_id),
            )
        return len(updated)

    async def clear_user_voiceprint(self, user_id: str) -> None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE users SET voiceprint_json = NULL WHERE id = %s;",
                (user_id,),
            )

    async def create_user(
        self,
        display_name: str,
        agent_name: str,
        code_lookup: str,
        code_hash: str,
        *,
        handle: str | None = None,
        secret_prompt_enc: str | None = None,
        secret_prompt_mode: str = "direct",
    ) -> UserProfile:
        assert self.pool is not None
        user_id = f"usr_{uuid.uuid4().hex[:12]}"
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO users (
                    id, display_name, agent_name, code_lookup, code_hash,
                    handle, secret_prompt_enc, secret_prompt_mode
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *;
                """,
                (
                    user_id,
                    display_name,
                    agent_name,
                    code_lookup,
                    code_hash,
                    handle,
                    secret_prompt_enc,
                    secret_prompt_mode,
                ),
            )
            row = await cur.fetchone()
        assert row is not None
        return self._row_to_user(row)

    async def get_user_record_by_handle(self, handle: str) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute("SELECT * FROM users WHERE handle = %s;", (handle,))
            return await cur.fetchone()

    async def update_user_secret_prompt(
        self,
        user_id: str,
        *,
        secret_prompt_enc: str,
        secret_prompt_mode: str = "direct",
        handle: str | None = None,
    ) -> UserProfile | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            if handle is not None:
                cur = await conn.execute(
                    """
                    UPDATE users
                    SET secret_prompt_enc = %s,
                        secret_prompt_mode = %s,
                        handle = %s,
                        last_seen_at = NOW()
                    WHERE id = %s
                    RETURNING *;
                    """,
                    (secret_prompt_enc, secret_prompt_mode, handle, user_id),
                )
            else:
                cur = await conn.execute(
                    """
                    UPDATE users
                    SET secret_prompt_enc = %s,
                        secret_prompt_mode = %s,
                        last_seen_at = NOW()
                    WHERE id = %s
                    RETURNING *;
                    """,
                    (secret_prompt_enc, secret_prompt_mode, user_id),
                )
            row = await cur.fetchone()
            return self._row_to_user(row) if row else None

    async def get_user_record_by_code_lookup(self, code_lookup: str) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute("SELECT * FROM users WHERE code_lookup = %s;", (code_lookup,))
            return await cur.fetchone()

    async def update_user_code(self, user_id: str, code_lookup: str, code_hash: str) -> bool:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "UPDATE users SET code_lookup = %s, code_hash = %s WHERE id = %s;",
                (code_lookup, code_hash, user_id),
            )
            return cur.rowcount > 0

    async def get_or_create_pq_keypair(
        self,
        key_id: str,
        algorithm: str,
        generator_fn: Any,
    ) -> tuple[bytes, bytes]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT public_key, secret_key FROM pq_keys WHERE key_id = %s;",
                (key_id,),
            )
            row = await cur.fetchone()
            if row:
                return bytes(row["public_key"]), bytes(row["secret_key"])
            pk, sk = generator_fn()
            await conn.execute(
                """
                INSERT INTO pq_keys (key_id, algorithm, public_key, secret_key)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (key_id) DO NOTHING;
                """,
                (key_id, algorithm, pk, sk),
            )
            cur2 = await conn.execute(
                "SELECT public_key, secret_key FROM pq_keys WHERE key_id = %s;",
                (key_id,),
            )
            row2 = await cur2.fetchone()
            assert row2 is not None
            return bytes(row2["public_key"]), bytes(row2["secret_key"])

    async def create_session(
        self,
        user_id: str,
        token_hash: str,
        *,
        expires_at: datetime,
        expires_epoch: int,
        pq_signature: bytes,
    ) -> None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO sessions (token_hash, user_id, expires_at, expires_epoch, pq_signature)
                VALUES (%s, %s, %s, %s, %s);
                """,
                (token_hash, user_id, expires_at, expires_epoch, pq_signature),
            )
            await conn.execute("UPDATE users SET last_seen_at = NOW() WHERE id = %s;", (user_id,))

    async def get_session_record(self, token_hash: str) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT u.*, s.token_hash, s.expires_epoch, s.pq_signature
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = %s AND s.expires_at > NOW();
                """,
                (token_hash,),
            )
            return await cur.fetchone()

    async def delete_session(self, token_hash: str) -> None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            await conn.execute("DELETE FROM sessions WHERE token_hash = %s;", (token_hash,))

    # ---------- Goals ----------

    @staticmethod
    def _row_to_goal(row: dict[str, Any]) -> GoalResponse:
        card = None
        if row.get("card_json"):
            try:
                card = _card_adapter.validate_python(row["card_json"])
            except Exception:
                card = None

        mission = None
        if row.get("mission_json"):
            try:
                mission = MissionState.model_validate(row["mission_json"])
            except Exception:
                mission = None

        artifact = None
        if row.get("artifact_json"):
            try:
                artifact = FinalArtifact.model_validate(row["artifact_json"])
            except Exception:
                artifact = None

        attachments = [
            AttachmentMeta.model_validate(a) for a in (row.get("attachments_json") or [])
        ]
        recalled = list(row.get("recalled_memories_json") or [])

        return GoalResponse(
            id=row["id"],
            raw_intent=row["raw_intent"],
            title=row["title"],
            status=row["status"],
            autonomy=row["autonomy"],
            current_step=row.get("current_step"),
            card=card,
            mission=mission,
            artifact=artifact,
            attachments=attachments,
            recalled_memories=recalled,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def create_goal(
        self,
        user_id: str,
        raw_intent: str,
        autonomy: AutonomyLevel,
        attachments: list[AttachmentMeta],
    ) -> GoalResponse:
        assert self.pool is not None
        goal_id = f"goal_{uuid.uuid4().hex[:12]}"
        initial_title = raw_intent.strip().splitlines()[0][:64]
        now = datetime.now(timezone.utc)
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO goals (
                    id, user_id, thread_id, raw_intent, title, status, autonomy, current_step,
                    attachments_json, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, 'working', %s, %s, %s::jsonb, %s, %s)
                RETURNING *;
                """,
                (
                    goal_id,
                    user_id,
                    goal_id,
                    raw_intent,
                    initial_title,
                    autonomy,
                    "Understanding intent & checking memory...",
                    json.dumps([a.model_dump() for a in attachments]),
                    now,
                    now,
                ),
            )
            row = await cur.fetchone()
        assert row is not None
        return self._row_to_goal(row)

    async def get_goal(self, goal_id: str, user_id: str | None = None) -> GoalResponse | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            if user_id is not None:
                cur = await conn.execute(
                    "SELECT * FROM goals WHERE id = %s AND user_id = %s;",
                    (goal_id, user_id),
                )
            else:
                cur = await conn.execute("SELECT * FROM goals WHERE id = %s;", (goal_id,))
            row = await cur.fetchone()
        return self._row_to_goal(row) if row else None

    async def get_goal_owner(self, goal_id: str) -> str | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute("SELECT user_id FROM goals WHERE id = %s;", (goal_id,))
            row = await cur.fetchone()
        return row["user_id"] if row else None

    async def list_goals(self, user_id: str) -> list[GoalResponse]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM goals WHERE user_id = %s ORDER BY updated_at DESC;",
                (user_id,),
            )
            rows = await cur.fetchall()
        return [self._row_to_goal(r) for r in rows]

    async def list_orphaned_working_goals(self) -> list[tuple[GoalResponse, str]]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM goals WHERE status = 'working' AND user_id IS NOT NULL;"
            )
            rows = await cur.fetchall()
        return [(self._row_to_goal(r), str(r["user_id"])) for r in rows]

    async def update_goal(
        self,
        goal_id: str,
        *,
        title: str | None = None,
        status: GoalStatus | None = None,
        autonomy: AutonomyLevel | None = None,
        current_step: str | None = None,
        clear_current_step: bool = False,
        card: dict[str, Any] | None = None,
        clear_card: bool = False,
        mission: dict[str, Any] | None = None,
        clear_mission: bool = False,
        artifact: dict[str, Any] | None = None,
        recalled_memories: list[str] | None = None,
    ) -> GoalResponse | None:
        assert self.pool is not None
        fields: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []

        if title is not None:
            fields.append("title = %s")
            params.append(title)
        if status is not None:
            fields.append("status = %s")
            params.append(status)
        if autonomy is not None:
            fields.append("autonomy = %s")
            params.append(autonomy)
        if clear_current_step:
            fields.append("current_step = NULL")
        elif current_step is not None:
            fields.append("current_step = %s")
            params.append(current_step)
        if clear_card:
            fields.append("card_json = NULL")
        elif card is not None:
            fields.append("card_json = %s::jsonb")
            params.append(json.dumps(card))
        if clear_mission:
            fields.append("mission_json = NULL")
        elif mission is not None:
            fields.append("mission_json = %s::jsonb")
            params.append(json.dumps(mission))
        if artifact is not None:
            fields.append("artifact_json = %s::jsonb")
            params.append(json.dumps(artifact))
        if recalled_memories is not None:
            fields.append("recalled_memories_json = %s::jsonb")
            params.append(json.dumps(recalled_memories))

        params.append(goal_id)
        sql = f"UPDATE goals SET {', '.join(fields)} WHERE id = %s RETURNING *;"
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, tuple(params))
            row = await cur.fetchone()
        return self._row_to_goal(row) if row else None

    async def get_thread_id(self, goal_id: str) -> str:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute("SELECT thread_id FROM goals WHERE id = %s;", (goal_id,))
            row = await cur.fetchone()
        return str(row["thread_id"]) if row else goal_id

    async def set_thread_id(self, goal_id: str, thread_id: str) -> None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE goals SET thread_id = %s, updated_at = NOW() WHERE id = %s;",
                (thread_id, goal_id),
            )

    async def delete_goal(self, goal_id: str, user_id: str) -> bool:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM goals WHERE id = %s AND user_id = %s;",
                (goal_id, user_id),
            )
            return cur.rowcount > 0

    # ---------- Activities ----------

    async def add_activity(
        self,
        user_id: str,
        goal_id: str,
        message: str,
        step_type: str = "info",
    ) -> ActivityEvent:
        assert self.pool is not None
        act_id = f"act_{uuid.uuid4().hex[:12]}"
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO activity_events (id, user_id, goal_id, message, step_type)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id, goal_id, message, step_type, created_at;
                """,
                (act_id, user_id, goal_id, message, step_type),
            )
            row = await cur.fetchone()
        assert row is not None
        return ActivityEvent.model_validate(row)

    async def list_activities(self, user_id: str, limit: int = 35) -> list[ActivityEvent]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT id, goal_id, message, step_type, created_at
                FROM activity_events
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT %s;
                """,
                (user_id, limit),
            )
            rows = await cur.fetchall()
        return [ActivityEvent.model_validate(r) for r in rows]

    # ---------- Semantic Vector Memory (pgvector, strictly per-user!) ----------

    async def save_memory(
        self,
        user_id: str,
        content: str,
        embedding: list[float],
        category: str = "preference",
        source_goal_id: str | None = None,
    ) -> MemoryItem:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            if self.has_pgvector:
                vec = _format_vector(embedding)
                dup_cur = await conn.execute(
                    """
                    SELECT id, content, category, source_goal_id, created_at,
                           1 - (embedding <=> %s::vector) AS similarity
                    FROM memories
                    WHERE user_id = %s
                    ORDER BY embedding <=> %s::vector
                    LIMIT 1;
                    """,
                    (vec, user_id, vec),
                )
                existing = await dup_cur.fetchone()
                if existing and float(existing["similarity"]) > 0.90:
                    return MemoryItem(
                        id=existing["id"],
                        content=existing["content"],
                        category=existing["category"],
                        source_goal_id=existing["source_goal_id"],
                        created_at=existing["created_at"],
                    )

                mem_id = f"mem_{uuid.uuid4().hex[:12]}"
                cur = await conn.execute(
                    """
                    INSERT INTO memories (id, user_id, content, category, embedding, source_goal_id)
                    VALUES (%s, %s, %s, %s, %s::vector, %s)
                    RETURNING id, content, category, source_goal_id, created_at;
                    """,
                    (mem_id, user_id, content, category, vec, source_goal_id),
                )
                row = await cur.fetchone()
            else:
                cur_all = await conn.execute(
                    """
                    SELECT id, content, category, source_goal_id, created_at, embedding
                    FROM memories
                    WHERE user_id = %s;
                    """,
                    (user_id,),
                )
                for ex in await cur_all.fetchall():
                    if _cosine_similarity(embedding, list(ex["embedding"])) > 0.90:
                        return MemoryItem(
                            id=ex["id"],
                            content=ex["content"],
                            category=ex["category"],
                            source_goal_id=ex["source_goal_id"],
                            created_at=ex["created_at"],
                        )
                mem_id = f"mem_{uuid.uuid4().hex[:12]}"
                cur = await conn.execute(
                    """
                    INSERT INTO memories (id, user_id, content, category, embedding, source_goal_id)
                    VALUES (%s, %s, %s, %s, %s::double precision[], %s)
                    RETURNING id, content, category, source_goal_id, created_at;
                    """,
                    (mem_id, user_id, content, category, embedding, source_goal_id),
                )
                row = await cur.fetchone()
        assert row is not None
        return MemoryItem.model_validate(row)

    async def recall_memories(
        self,
        user_id: str,
        embedding: list[float],
        limit: int = 5,
        min_similarity: float = 0.25,
    ) -> list[MemoryItem]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            if self.has_pgvector:
                vec = _format_vector(embedding)
                cur = await conn.execute(
                    """
                    SELECT id, content, category, source_goal_id, created_at,
                           1 - (embedding <=> %s::vector) AS similarity
                    FROM memories
                    WHERE user_id = %s
                      AND 1 - (embedding <=> %s::vector) >= %s
                    ORDER BY embedding <=> %s::vector
                    LIMIT %s;
                    """,
                    (vec, user_id, vec, min_similarity, vec, limit),
                )
                rows = await cur.fetchall()
                return [
                    MemoryItem(
                        id=r["id"],
                        content=r["content"],
                        category=r["category"],
                        source_goal_id=r["source_goal_id"],
                        created_at=r["created_at"],
                    )
                    for r in rows
                ]

            cur = await conn.execute(
                """
                SELECT id, content, category, source_goal_id, created_at, embedding
                FROM memories
                WHERE user_id = %s;
                """,
                (user_id,),
            )
            scored: list[tuple[float, dict[str, Any]]] = []
            for r in await cur.fetchall():
                sim = _cosine_similarity(embedding, list(r["embedding"]))
                if sim >= min_similarity:
                    scored.append((sim, r))
            scored.sort(key=lambda pair: pair[0], reverse=True)
            return [
                MemoryItem(
                    id=r["id"],
                    content=r["content"],
                    category=r["category"],
                    source_goal_id=r["source_goal_id"],
                    created_at=r["created_at"],
                )
                for _, r in scored[:limit]
            ]

    async def list_memories(self, user_id: str, limit: int = 25) -> list[MemoryItem]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT id, content, category, source_goal_id, created_at
                FROM memories
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT %s;
                """,
                (user_id, limit),
            )
            rows = await cur.fetchall()
        return [MemoryItem.model_validate(r) for r in rows]

    async def delete_memory(self, memory_id: str, user_id: str) -> bool:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM memories WHERE id = %s AND user_id = %s;",
                (memory_id, user_id),
            )
            return cur.rowcount > 0

    # ---------- Token Metering & Bank of Georgia (BOG) Orders ----------

    async def get_token_wallet(self, user_id: str) -> TokenWallet:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            u_cur = await conn.execute(
                """
                SELECT plan_tier, tokens_limit, tokens_used, subscription_status, subscription_expires_at,
                       bog_saved_parent_order_id, bog_sub_parent_order_id, bog_saved_card_brand,
                       bog_saved_card_mask, bog_saved_card_expiry, bog_saved_card_mode,
                       bog_saved_plan_id, auto_renew_enabled, last_renewal_error
                FROM users WHERE id = %s;
                """,
                (user_id,),
            )
            urow = await u_cur.fetchone()
            plan_tier = str(urow["plan_tier"]) if urow else "free"
            tokens_limit = int(urow["tokens_limit"]) if urow else 50_000
            tokens_used = int(urow["tokens_used"]) if urow else 0
            sub_status_raw = str(urow.get("subscription_status") or "none") if urow else "none"
            sub_exp = urow.get("subscription_expires_at") if urow else None
            if sub_exp and sub_exp < datetime.now(timezone.utc):
                sub_status = "expired"
            elif sub_status_raw in ("active", "expired"):
                sub_status = sub_status_raw
            else:
                sub_status = "none"

            saved_card: SavedCardInfo | None = None
            auto_renew_enabled = bool(urow.get("auto_renew_enabled")) if urow else False
            if urow and (urow.get("bog_sub_parent_order_id") or urow.get("bog_saved_parent_order_id")):
                mode_raw = str(urow.get("bog_saved_card_mode") or "")
                mode_val = "subscription" if (mode_raw == "subscription" or urow.get("bog_sub_parent_order_id")) else "card"
                saved_card = SavedCardInfo(
                    brand=str(urow.get("bog_saved_card_brand") or "BOG Card"),
                    mask=str(urow.get("bog_saved_card_mask") or "••••"),
                    expiry=urow.get("bog_saved_card_expiry"),
                    mode=mode_val,  # type: ignore[arg-type]
                    saved_plan_id=urow.get("bog_saved_plan_id"),
                    auto_renew_enabled=auto_renew_enabled,
                    last_renewal_error=urow.get("last_renewal_error"),
                )

            l_cur = await conn.execute(
                """
                SELECT id, goal_id, operation, prompt_tokens, completion_tokens, total_tokens, created_at
                FROM token_ledger
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT 20;
                """,
                (user_id,),
            )
            lrows = await l_cur.fetchall()

            o_cur = await conn.execute(
                """
                SELECT id, plan_id, tokens_amount, amount_gel, currency, provider, bog_order_id,
                       status, created_at, paid_at
                FROM payment_orders
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT 15;
                """,
                (user_id,),
            )
            orows = await o_cur.fetchall()

        remaining = max(0, tokens_limit - tokens_used)
        pct_used = round(min(100.0, (tokens_used / max(1, tokens_limit)) * 100.0), 1)
        tier_spec = resolve_tier_spec(plan_tier, sub_status)
        return TokenWallet(
            plan_tier=plan_tier,
            active_model=tier_spec.primary_model,
            active_model_label=f"{tier_spec.badge_emoji} {tier_spec.label}",
            bulk_model=tier_spec.bulk_model,
            tokens_limit=tokens_limit,
            tokens_used=tokens_used,
            tokens_remaining=remaining,
            pct_used=pct_used,
            bog_mode="live" if self.settings.bog_live_enabled else "sandbox",
            subscription_status=sub_status,  # type: ignore[arg-type]
            subscription_expires_at=sub_exp,
            saved_card=saved_card,
            auto_renew_enabled=auto_renew_enabled and (saved_card is not None),
            recent_usage=[TokenUsageEntry.model_validate(r) for r in lrows],
            orders=[
                PaymentOrderSummary(
                    id=r["id"],
                    plan_id=r["plan_id"],
                    tokens_amount=int(r["tokens_amount"]),
                    amount_gel=float(r["amount_gel"]),
                    currency=r["currency"],
                    provider=r["provider"],
                    bog_order_id=r["bog_order_id"],
                    status=r["status"],
                    created_at=r["created_at"],
                    paid_at=r["paid_at"],
                )
                for r in orows
            ],
        )

    async def get_user_model_for_task(self, user_id: str, task: ModelTask = "primary") -> str:
        """Resolve the exact OpenAI model for this user's active plan tier & task type."""
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT plan_tier, subscription_status, subscription_expires_at FROM users WHERE id = %s;",
                (user_id,),
            )
            row = await cur.fetchone()
        if not row:
            return resolve_model_for_tier("free", "none", task=task)
        plan_tier = str(row.get("plan_tier") or "free")
        sub_status = str(row.get("subscription_status") or "none")
        sub_exp = row.get("subscription_expires_at")
        if sub_exp and sub_exp < datetime.now(timezone.utc):
            sub_status = "expired"
        return resolve_model_for_tier(plan_tier, sub_status, task=task)

    async def get_user_bog_billing_record(self, user_id: str) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT id, display_name, agent_name, plan_tier, subscription_status, subscription_expires_at,
                       bog_saved_parent_order_id, bog_sub_parent_order_id, bog_saved_card_brand,
                       bog_saved_card_mask, bog_saved_card_expiry, bog_saved_card_mode,
                       bog_saved_plan_id, auto_renew_enabled, last_renewal_attempt_at, last_renewal_error
                FROM users
                WHERE id = %s;
                """,
                (user_id,),
            )
            return await cur.fetchone()

    async def save_user_bog_card(
        self,
        user_id: str,
        *,
        parent_order_id: str,
        mode: str,
        plan_id: str | None = None,
        card_brand: str = "BOG Card",
        card_mask: str = "••••",
        card_expiry: str | None = None,
        enable_auto_renew: bool | None = None,
    ) -> None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            if mode == "subscription":
                auto_flag = True if enable_auto_renew is None else bool(enable_auto_renew)
                await conn.execute(
                    """
                    UPDATE users
                    SET bog_sub_parent_order_id = %s,
                        bog_saved_card_brand = %s,
                        bog_saved_card_mask = %s,
                        bog_saved_card_expiry = COALESCE(%s, bog_saved_card_expiry),
                        bog_saved_card_mode = 'subscription',
                        bog_saved_plan_id = COALESCE(%s, bog_saved_plan_id),
                        auto_renew_enabled = %s,
                        last_renewal_error = NULL
                    WHERE id = %s;
                    """,
                    (parent_order_id, card_brand, card_mask, card_expiry, plan_id, auto_flag, user_id),
                )
            else:
                await conn.execute(
                    """
                    UPDATE users
                    SET bog_saved_parent_order_id = %s,
                        bog_saved_card_brand = %s,
                        bog_saved_card_mask = %s,
                        bog_saved_card_expiry = COALESCE(%s, bog_saved_card_expiry),
                        bog_saved_card_mode = COALESCE(bog_saved_card_mode, 'card'),
                        last_renewal_error = NULL
                    WHERE id = %s;
                    """,
                    (parent_order_id, card_brand, card_mask, card_expiry, user_id),
                )

    async def set_user_auto_renew(self, user_id: str, enabled: bool) -> TokenWallet:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            await conn.execute(
                """
                UPDATE users
                SET auto_renew_enabled = %s,
                    last_renewal_error = CASE WHEN %s THEN NULL ELSE last_renewal_error END
                WHERE id = %s;
                """,
                (bool(enabled), bool(enabled), user_id),
            )
        return await self.get_token_wallet(user_id)

    async def clear_user_bog_card(self, user_id: str) -> TokenWallet:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            await conn.execute(
                """
                UPDATE users
                SET bog_saved_parent_order_id = NULL,
                    bog_sub_parent_order_id = NULL,
                    bog_saved_card_brand = NULL,
                    bog_saved_card_mask = NULL,
                    bog_saved_card_expiry = NULL,
                    bog_saved_card_mode = NULL,
                    bog_saved_plan_id = NULL,
                    auto_renew_enabled = FALSE,
                    last_renewal_error = NULL
                WHERE id = %s;
                """,
                (user_id,),
            )
        return await self.get_token_wallet(user_id)

    async def list_due_auto_renewals(self) -> list[dict[str, Any]]:
        """
        Return users whose active monthly subscription expires within 2 hours (or just expired),
        who have auto_renew_enabled = TRUE and a saved BOG subscription parent_order_id,
        and who have not been attempted in the last 12 hours.
        """
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT id, display_name, agent_name, plan_tier, bog_saved_plan_id,
                       bog_sub_parent_order_id, bog_saved_card_brand, bog_saved_card_mask,
                       subscription_expires_at
                FROM users
                WHERE auto_renew_enabled = TRUE
                  AND bog_sub_parent_order_id IS NOT NULL
                  AND subscription_status = 'active'
                  AND subscription_expires_at IS NOT NULL
                  AND subscription_expires_at <= NOW() + INTERVAL '2 hours'
                  AND (last_renewal_attempt_at IS NULL OR last_renewal_attempt_at < NOW() - INTERVAL '12 hours')
                LIMIT 25;
                """
            )
            return list(await cur.fetchall())

    async def mark_renewal_attempt(self, user_id: str, error: str | None = None) -> None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            await conn.execute(
                """
                UPDATE users
                SET last_renewal_attempt_at = NOW(),
                    last_renewal_error = %s
                WHERE id = %s;
                """,
                (error, user_id),
            )

    async def record_token_usage(
        self,
        user_id: str,
        goal_id: str | None,
        operation: str,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> TokenWallet:
        assert self.pool is not None
        total = max(0, int(prompt_tokens) + int(completion_tokens))
        if total > 0:
            entry_id = f"tok_{uuid.uuid4().hex[:12]}"
            async with self.pool.connection() as conn:
                await conn.execute(
                    """
                    INSERT INTO token_ledger (
                        id, user_id, goal_id, operation, prompt_tokens, completion_tokens, total_tokens
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s);
                    """,
                    (entry_id, user_id, goal_id, operation, prompt_tokens, completion_tokens, total),
                )
                await conn.execute(
                    "UPDATE users SET tokens_used = tokens_used + %s WHERE id = %s;",
                    (total, user_id),
                )
        return await self.get_token_wallet(user_id)

    async def create_payment_order(
        self,
        *,
        order_id: str,
        user_id: str,
        plan_id: str,
        tokens_amount: int,
        amount_gel: float,
        provider: str,
        bog_order_id: str | None = None,
        redirect_url: str | None = None,
        goal_id: str | None = None,
        pending_intent: str | None = None,
        save_card_mode: str | None = None,
        is_auto_renewal: bool = False,
    ) -> PaymentOrderSummary:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO payment_orders (
                    id, user_id, plan_id, tokens_amount, amount_gel, currency,
                    provider, bog_order_id, redirect_url, goal_id, pending_intent,
                    save_card_mode, is_auto_renewal, status
                )
                VALUES (%s, %s, %s, %s, %s, 'GEL', %s, %s, %s, %s, %s, %s, %s, 'pending')
                RETURNING id, plan_id, tokens_amount, amount_gel, currency, provider,
                          bog_order_id, status, created_at, paid_at;
                """,
                (
                    order_id,
                    user_id,
                    plan_id,
                    tokens_amount,
                    amount_gel,
                    provider,
                    bog_order_id,
                    redirect_url,
                    goal_id,
                    pending_intent,
                    save_card_mode,
                    bool(is_auto_renewal),
                ),
            )
            r = await cur.fetchone()
        assert r is not None
        return PaymentOrderSummary(
            id=r["id"],
            plan_id=r["plan_id"],
            tokens_amount=int(r["tokens_amount"]),
            amount_gel=float(r["amount_gel"]),
            currency=r["currency"],
            provider=r["provider"],
            bog_order_id=r["bog_order_id"],
            status=r["status"],
            created_at=r["created_at"],
            paid_at=r["paid_at"],
        )

    async def get_payment_order_record(
        self,
        order_id: str,
        user_id: str | None = None,
    ) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            if user_id is not None:
                cur = await conn.execute(
                    "SELECT * FROM payment_orders WHERE id = %s AND user_id = %s;",
                    (order_id, user_id),
                )
            else:
                cur = await conn.execute("SELECT * FROM payment_orders WHERE id = %s;", (order_id,))
            return await cur.fetchone()

    async def get_payment_order_by_bog_id(self, bog_order_id: str) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM payment_orders WHERE bog_order_id = %s;",
                (bog_order_id,),
            )
            return await cur.fetchone()

    async def fulfill_payment_order(self, order_id: str) -> tuple[dict[str, Any] | None, bool]:
        """
        Idempotent fulfillment: credits tokens to user AT MOST ONCE even if BOG retries callbacks.
        Returns (order_row, newly_fulfilled).
        """
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE payment_orders
                SET status = 'paid', paid_at = NOW()
                WHERE id = %s AND status = 'pending'
                RETURNING *;
                """,
                (order_id,),
            )
            row = await cur.fetchone()
            if row:
                pid = str(row["plan_id"])
                is_monthly = pid.endswith("_monthly")
                if is_monthly:
                    await conn.execute(
                        """
                        UPDATE users
                        SET tokens_limit = tokens_limit + %s,
                            plan_tier = %s,
                            subscription_status = 'active',
                            subscription_expires_at = GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) + INTERVAL '30 days'
                        WHERE id = %s;
                        """,
                        (int(row["tokens_amount"]), pid, str(row["user_id"])),
                    )
                else:
                    await conn.execute(
                        """
                        UPDATE users
                        SET tokens_limit = tokens_limit + %s,
                            plan_tier = CASE WHEN subscription_status = 'active' THEN plan_tier ELSE %s END
                        WHERE id = %s;
                        """,
                        (int(row["tokens_amount"]), pid, str(row["user_id"])),
                    )
                return row, True

            cur2 = await conn.execute("SELECT * FROM payment_orders WHERE id = %s;", (order_id,))
            return await cur2.fetchone(), False

    async def fail_payment_order(self, order_id: str) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE payment_orders
                SET status = 'failed'
                WHERE id = %s AND status = 'pending'
                RETURNING *;
                """,
                (order_id,),
            )
            row = await cur.fetchone()
            if row:
                return row
            cur2 = await conn.execute("SELECT * FROM payment_orders WHERE id = %s;", (order_id,))
            return await cur2.fetchone()

    # ---------- VAPID Keys & Web Push Subscriptions ----------

    async def get_or_create_vapid_keys(self, generator: Any) -> tuple[str, str]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute("SELECT public_key, private_pem FROM vapid_keys WHERE key_id = 'primary';")
            row = await cur.fetchone()
            if row:
                return str(row["public_key"]), str(row["private_pem"])
            pub, priv_pem = generator()
            await conn.execute(
                """
                INSERT INTO vapid_keys (key_id, public_key, private_pem)
                VALUES ('primary', %s, %s)
                ON CONFLICT (key_id) DO NOTHING;
                """,
                (pub, priv_pem),
            )
            cur2 = await conn.execute("SELECT public_key, private_pem FROM vapid_keys WHERE key_id = 'primary';")
            row2 = await cur2.fetchone()
            assert row2 is not None
            return str(row2["public_key"]), str(row2["private_pem"])

    async def upsert_push_subscription(
        self,
        user_id: str,
        endpoint: str,
        p256dh: str,
        auth: str,
        user_agent: str = "",
        lang: str = "en",
    ) -> dict[str, Any]:
        assert self.pool is not None
        sub_id = f"sub_{uuid.uuid4().hex[:12]}"
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO push_subscriptions (id, user_id, endpoint, p256dh, auth, user_agent, lang)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (endpoint) DO UPDATE
                SET user_id = EXCLUDED.user_id,
                    p256dh = EXCLUDED.p256dh,
                    auth = EXCLUDED.auth,
                    user_agent = EXCLUDED.user_agent,
                    lang = EXCLUDED.lang,
                    updated_at = NOW()
                RETURNING *;
                """,
                (sub_id, user_id, endpoint, p256dh, auth, user_agent[:240], lang),
            )
            row = await cur.fetchone()
            assert row is not None
            return row

    async def delete_push_subscription(self, endpoint: str, user_id: str | None = None) -> None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            if user_id:
                await conn.execute(
                    "DELETE FROM push_subscriptions WHERE endpoint = %s AND user_id = %s;",
                    (endpoint, user_id),
                )
            else:
                await conn.execute("DELETE FROM push_subscriptions WHERE endpoint = %s;", (endpoint,))

    async def list_push_subscriptions(self, user_id: str) -> list[dict[str, Any]]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM push_subscriptions WHERE user_id = %s ORDER BY updated_at DESC;",
                (user_id,),
            )
            return list(await cur.fetchall())

    async def count_push_subscriptions(self, user_id: str) -> int:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT COUNT(*) AS cnt FROM push_subscriptions WHERE user_id = %s;",
                (user_id,),
            )
            row = await cur.fetchone()
            return int(row["cnt"]) if row else 0

    # ---------- Agentic Calendar & Notification Preferences ----------

    @staticmethod
    def _clean_reminders(vals: list[int] | None) -> list[int]:
        if vals is None:
            return [60, 0]
        cleaned = sorted({max(0, min(10080, int(v))) for v in vals}, reverse=True)
        return cleaned

    @staticmethod
    def _row_to_calendar_prefs(row: dict[str, Any]) -> CalendarPrefs:
        return CalendarPrefs(
            default_reminders=list(row.get("default_reminders") or [60, 0]),
            timezone=str(row.get("timezone") or "Asia/Tbilisi"),
            quiet_hours_start=row.get("quiet_hours_start"),
            quiet_hours_end=row.get("quiet_hours_end"),
            push_enabled=bool(row.get("push_enabled", True)),
            agent_note=str(row.get("agent_note") or ""),
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_calendar_event(row: dict[str, Any]) -> CalendarEvent:
        return CalendarEvent(
            id=row["id"],
            goal_id=row.get("goal_id"),
            title=row["title"],
            notes=str(row.get("notes") or ""),
            location=str(row.get("location") or ""),
            starts_at=row["starts_at"],
            ends_at=row.get("ends_at"),
            all_day=bool(row.get("all_day", False)),
            status=row["status"],
            source=row.get("source") or "agent",
            remind_before_mins=list(row.get("remind_before_mins") if row.get("remind_before_mins") is not None else [60, 0]),
            sent_reminders=list(row.get("sent_reminders") or []),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def get_or_create_calendar_prefs(self, user_id: str) -> CalendarPrefs:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO user_calendar_prefs (user_id)
                VALUES (%s)
                ON CONFLICT (user_id) DO NOTHING;
                """,
                (user_id,),
            )
            cur = await conn.execute(
                "SELECT * FROM user_calendar_prefs WHERE user_id = %s;",
                (user_id,),
            )
            row = await cur.fetchone()
            assert row is not None
            return self._row_to_calendar_prefs(row)

    async def update_calendar_prefs(
        self,
        user_id: str,
        *,
        default_reminders: list[int] | None = None,
        timezone_name: str | None = None,
        quiet_hours_start: Any = ...,
        quiet_hours_end: Any = ...,
        push_enabled: bool | None = None,
        agent_note: str | None = None,
    ) -> CalendarPrefs:
        assert self.pool is not None
        await self.get_or_create_calendar_prefs(user_id)
        sets: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []
        if default_reminders is not None:
            sets.append("default_reminders = %s")
            params.append(self._clean_reminders(default_reminders))
        if timezone_name is not None and timezone_name.strip():
            sets.append("timezone = %s")
            params.append(timezone_name.strip()[:80])
        if quiet_hours_start is not ...:
            sets.append("quiet_hours_start = %s")
            params.append(int(quiet_hours_start) % 24 if quiet_hours_start is not None else None)
        if quiet_hours_end is not ...:
            sets.append("quiet_hours_end = %s")
            params.append(int(quiet_hours_end) % 24 if quiet_hours_end is not None else None)
        if push_enabled is not None:
            sets.append("push_enabled = %s")
            params.append(bool(push_enabled))
        if agent_note is not None:
            sets.append("agent_note = %s")
            params.append(agent_note[:400])
        params.append(user_id)
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                f"UPDATE user_calendar_prefs SET {', '.join(sets)} WHERE user_id = %s RETURNING *;",
                tuple(params),
            )
            row = await cur.fetchone()
            assert row is not None
            return self._row_to_calendar_prefs(row)

    async def create_calendar_event(
        self,
        user_id: str,
        *,
        title: str,
        starts_at: datetime,
        ends_at: datetime | None = None,
        notes: str = "",
        location: str = "",
        all_day: bool = False,
        source: str = "agent",
        goal_id: str | None = None,
        remind_before_mins: list[int] | None = None,
    ) -> CalendarEvent:
        assert self.pool is not None
        prefs = await self.get_or_create_calendar_prefs(user_id)
        reminders = (
            self._clean_reminders(remind_before_mins)
            if remind_before_mins is not None
            else list(prefs.default_reminders)
        )
        ev_id = f"cal_{uuid.uuid4().hex[:12]}"
        if ends_at is None:
            ends_at = starts_at + timedelta(hours=1)
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO calendar_events (
                    id, user_id, goal_id, title, notes, location,
                    starts_at, ends_at, all_day, source, remind_before_mins
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *;
                """,
                (
                    ev_id,
                    user_id,
                    goal_id,
                    title.strip()[:160],
                    notes.strip()[:1000],
                    location.strip()[:200],
                    starts_at,
                    ends_at,
                    all_day,
                    source,
                    reminders,
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            return self._row_to_calendar_event(row)

    async def list_calendar_events(self, user_id: str, limit: int = 1500) -> list[CalendarEvent]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT * FROM calendar_events
                WHERE user_id = %s AND status != 'cancelled'
                ORDER BY starts_at ASC
                LIMIT %s;
                """,
                (user_id, limit),
            )
            rows = await cur.fetchall()
            return [self._row_to_calendar_event(r) for r in rows]

    async def create_calendar_events_bulk(
        self,
        user_id: str,
        items: list[dict[str, Any]],
    ) -> list[str]:
        """Fast single-connection bulk insert for multi-slot schedules (e.g. per-cup hydration)."""
        if not items:
            return []
        assert self.pool is not None
        created_ids: list[str] = []
        rows_to_insert: list[tuple[Any, ...]] = []
        for item in items:
            ev_id = f"cal_{uuid.uuid4().hex[:12]}"
            created_ids.append(ev_id)
            starts_at: datetime = item["starts_at"]
            ends_at: datetime = item.get("ends_at") or (starts_at + timedelta(minutes=15))
            reminders = self._clean_reminders(item.get("remind_before_mins") or [])
            rows_to_insert.append(
                (
                    ev_id,
                    user_id,
                    item.get("goal_id"),
                    str(item.get("title") or "").strip()[:160],
                    str(item.get("notes") or "").strip()[:1000],
                    str(item.get("location") or "").strip()[:200],
                    starts_at,
                    ends_at,
                    bool(item.get("all_day", False)),
                    str(item.get("source") or "agent"),
                    reminders,
                )
            )
        async with self.pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.executemany(
                    """
                    INSERT INTO calendar_events (
                        id, user_id, goal_id, title, notes, location,
                        starts_at, ends_at, all_day, source, remind_before_mins
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    rows_to_insert,
                )
        return created_ids

    async def delete_calendar_events_bulk(self, user_id: str, event_ids: list[str]) -> int:
        if not event_ids:
            return 0
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM calendar_events WHERE user_id = %s AND id = ANY(%s);",
                (user_id, event_ids),
            )
            return int(cur.rowcount or 0)

    async def set_calendar_events_reminders_bulk(
        self,
        user_id: str,
        event_ids: list[str],
        remind_before_mins: list[int],
    ) -> int:
        if not event_ids:
            return 0
        assert self.pool is not None
        cleaned = self._clean_reminders(remind_before_mins)
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE calendar_events
                SET remind_before_mins = %s, updated_at = NOW()
                WHERE user_id = %s AND id = ANY(%s);
                """,
                (cleaned, user_id, event_ids),
            )
            return int(cur.rowcount or 0)

    async def sync_hydration_cup_event_status(
        self,
        user_id: str,
        event_ids: list[str],
        starts_at_utc: datetime,
        *,
        done: bool,
    ) -> None:
        """Mark a specific cup's calendar event done/scheduled when logged in WaterWorkspace."""
        if not event_ids:
            return
        assert self.pool is not None
        lo = starts_at_utc - timedelta(minutes=2)
        hi = starts_at_utc + timedelta(minutes=2)
        next_status = "done" if done else "scheduled"
        async with self.pool.connection() as conn:
            await conn.execute(
                """
                UPDATE calendar_events
                SET status = %s, updated_at = NOW()
                WHERE user_id = %s
                  AND id = ANY(%s)
                  AND starts_at >= %s
                  AND starts_at <= %s;
                """,
                (next_status, user_id, event_ids, lo, hi),
            )

    async def get_latest_calendar_event_start(self, user_id: str, event_ids: list[str]) -> datetime | None:
        if not event_ids:
            return None
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT MAX(starts_at) AS max_start
                FROM calendar_events
                WHERE user_id = %s AND id = ANY(%s);
                """,
                (user_id, event_ids),
            )
            row = await cur.fetchone()
            return row["max_start"] if row and row.get("max_start") else None

    async def get_calendar_event(self, event_id: str, user_id: str) -> CalendarEvent | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM calendar_events WHERE id = %s AND user_id = %s;",
                (event_id, user_id),
            )
            row = await cur.fetchone()
            return self._row_to_calendar_event(row) if row else None

    async def update_calendar_event(
        self,
        event_id: str,
        user_id: str,
        *,
        title: str | None = None,
        notes: str | None = None,
        location: str | None = None,
        starts_at: datetime | None = None,
        ends_at: datetime | None = None,
        status: str | None = None,
        remind_before_mins: list[int] | None = None,
        reset_sent_reminders: bool = False,
    ) -> CalendarEvent | None:
        assert self.pool is not None
        sets: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []
        if title is not None:
            sets.append("title = %s")
            params.append(title.strip()[:160])
        if notes is not None:
            sets.append("notes = %s")
            params.append(notes.strip()[:1000])
        if location is not None:
            sets.append("location = %s")
            params.append(location.strip()[:200])
        if starts_at is not None:
            sets.append("starts_at = %s")
            params.append(starts_at)
            reset_sent_reminders = True
        if ends_at is not None:
            sets.append("ends_at = %s")
            params.append(ends_at)
        if status is not None:
            sets.append("status = %s")
            params.append(status)
        if remind_before_mins is not None:
            sets.append("remind_before_mins = %s")
            params.append(self._clean_reminders(remind_before_mins))
        if reset_sent_reminders:
            sets.append("sent_reminders = '{}'")
        params.extend([event_id, user_id])
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                f"UPDATE calendar_events SET {', '.join(sets)} WHERE id = %s AND user_id = %s RETURNING *;",
                tuple(params),
            )
            row = await cur.fetchone()
            return self._row_to_calendar_event(row) if row else None

    async def delete_calendar_event(self, event_id: str, user_id: str) -> bool:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM calendar_events WHERE id = %s AND user_id = %s;",
                (event_id, user_id),
            )
            return cur.rowcount > 0

    async def list_upcoming_scheduled_events_all_users(self) -> list[dict[str, Any]]:
        """Used by the background reminder scheduler across all users."""
        assert self.pool is not None
        now = datetime.now(timezone.utc)
        window_start = now - timedelta(minutes=20)
        window_end = now + timedelta(days=8)
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT e.*, u.agent_name,
                       COALESCE(p.timezone, 'Asia/Tbilisi') AS user_tz,
                       COALESCE(p.push_enabled, TRUE) AS push_enabled,
                       p.quiet_hours_start,
                       p.quiet_hours_end
                FROM calendar_events e
                JOIN users u ON u.id = e.user_id
                LEFT JOIN user_calendar_prefs p ON p.user_id = e.user_id
                WHERE e.status = 'scheduled'
                  AND COALESCE(array_length(e.remind_before_mins, 1), 0) > 0
                  AND e.starts_at >= %s
                  AND e.starts_at <= %s
                ORDER BY e.starts_at ASC
                LIMIT 2500;
                """,
                (window_start, window_end),
            )
            return list(await cur.fetchall())

    async def claim_event_reminder(self, event_id: str, offset_mins: int) -> bool:
        """
        HA-safe atomic claim so multiple Fly.io machines never send duplicate push reminders.
        Returns True only for the single worker that claims (event_id, offset_mins).
        """
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE calendar_events
                SET sent_reminders = array_append(sent_reminders, %s),
                    updated_at = NOW()
                WHERE id = %s
                  AND status = 'scheduled'
                  AND NOT (%s = ANY(sent_reminders))
                RETURNING id;
                """,
                (offset_mins, event_id, offset_mins),
            )
            return (await cur.fetchone()) is not None

    # ---------- Agentic Quick Notes (strictly per-user!) ----------

    @staticmethod
    def _row_to_note(row: dict[str, Any]) -> QuickNote:
        raw_checklist = row.get("checklist_json") or []
        checklist: list[NoteChecklistItem] = []
        if isinstance(raw_checklist, list):
            for idx, item in enumerate(raw_checklist):
                try:
                    checklist.append(NoteChecklistItem.model_validate(item))
                except Exception:
                    if isinstance(item, dict) and item.get("text"):
                        checklist.append(
                            NoteChecklistItem(
                                id=str(item.get("id") or f"chk_{idx + 1}"),
                                text=str(item["text"]),
                                done=bool(item.get("done", False)),
                            )
                        )
        cat = str(row.get("category") or "note")
        if cat not in ("note", "idea", "meeting", "checklist", "plan", "reference", "journal"):
            cat = "note"
        acc = str(row.get("accent_color") or "amber")
        if acc not in ("amber", "emerald", "violet", "sky", "rose"):
            acc = "amber"
        return QuickNote(
            id=row["id"],
            title=row["title"],
            raw_content=row["raw_content"],
            rendered_markdown=row["rendered_markdown"],
            summary=row.get("summary") or "",
            category=cat,  # type: ignore[arg-type]
            tags=list(row.get("tags") or []),
            checklist=checklist,
            accent_color=acc,  # type: ignore[arg-type]
            pinned=bool(row.get("pinned", False)),
            ai_polished=bool(row.get("ai_polished", True)),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def list_notes(self, user_id: str, limit: int = 80) -> list[QuickNote]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT * FROM quick_notes
                WHERE user_id = %s
                ORDER BY pinned DESC, updated_at DESC
                LIMIT %s;
                """,
                (user_id, limit),
            )
            rows = await cur.fetchall()
        return [self._row_to_note(r) for r in rows]

    async def get_note(self, note_id: str, user_id: str) -> QuickNote | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM quick_notes WHERE id = %s AND user_id = %s;",
                (note_id, user_id),
            )
            row = await cur.fetchone()
        return self._row_to_note(row) if row else None

    async def create_note(
        self,
        *,
        user_id: str,
        title: str,
        raw_content: str,
        rendered_markdown: str,
        summary: str = "",
        category: NoteCategory = "note",
        tags: list[str] | None = None,
        checklist: list[NoteChecklistItem] | None = None,
        accent_color: NoteAccent = "amber",
        pinned: bool = False,
        ai_polished: bool = True,
    ) -> QuickNote:
        assert self.pool is not None
        note_id = f"note_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        checklist_payload = [c.model_dump() for c in (checklist or [])]
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO quick_notes (
                    id, user_id, title, raw_content, rendered_markdown, summary,
                    category, tags, checklist_json, accent_color, pinned, ai_polished,
                    created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s)
                RETURNING *;
                """,
                (
                    note_id,
                    user_id,
                    title,
                    raw_content,
                    rendered_markdown,
                    summary,
                    category,
                    list(tags or []),
                    json.dumps(checklist_payload),
                    accent_color,
                    pinned,
                    ai_polished,
                    now,
                    now,
                ),
            )
            row = await cur.fetchone()
        assert row is not None
        return self._row_to_note(row)

    async def update_note(
        self,
        note_id: str,
        user_id: str,
        *,
        title: str | None = None,
        raw_content: str | None = None,
        rendered_markdown: str | None = None,
        summary: str | None = None,
        category: NoteCategory | None = None,
        tags: list[str] | None = None,
        checklist: list[NoteChecklistItem] | None = None,
        accent_color: NoteAccent | None = None,
        pinned: bool | None = None,
        ai_polished: bool | None = None,
    ) -> QuickNote | None:
        assert self.pool is not None
        fields: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []

        if title is not None:
            fields.append("title = %s")
            params.append(title)
        if raw_content is not None:
            fields.append("raw_content = %s")
            params.append(raw_content)
        if rendered_markdown is not None:
            fields.append("rendered_markdown = %s")
            params.append(rendered_markdown)
        if summary is not None:
            fields.append("summary = %s")
            params.append(summary)
        if category is not None:
            fields.append("category = %s")
            params.append(category)
        if tags is not None:
            fields.append("tags = %s")
            params.append(list(tags))
        if checklist is not None:
            fields.append("checklist_json = %s::jsonb")
            params.append(json.dumps([c.model_dump() for c in checklist]))
        if accent_color is not None:
            fields.append("accent_color = %s")
            params.append(accent_color)
        if pinned is not None:
            fields.append("pinned = %s")
            params.append(pinned)
        if ai_polished is not None:
            fields.append("ai_polished = %s")
            params.append(ai_polished)

        params.extend([note_id, user_id])
        sql = f"UPDATE quick_notes SET {', '.join(fields)} WHERE id = %s AND user_id = %s RETURNING *;"
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, tuple(params))
            row = await cur.fetchone()
        return self._row_to_note(row) if row else None

    async def delete_note(self, note_id: str, user_id: str) -> bool:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM quick_notes WHERE id = %s AND user_id = %s;",
                (note_id, user_id),
            )
            return cur.rowcount > 0

    # ---------- Proactive Morning Briefings ----------

    async def get_or_create_briefing_prefs(self, user_id: str) -> BriefingPrefs:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM user_briefing_prefs WHERE user_id = %s;",
                (user_id,),
            )
            row = await cur.fetchone()
            if not row:
                # Inherit user's calendar timezone if set
                cal_cur = await conn.execute(
                    "SELECT timezone FROM user_calendar_prefs WHERE user_id = %s;",
                    (user_id,),
                )
                cal_row = await cal_cur.fetchone()
                tz = (cal_row["timezone"] if cal_row and cal_row.get("timezone") else "Asia/Tbilisi")
                cur = await conn.execute(
                    """
                    INSERT INTO user_briefing_prefs (user_id, timezone)
                    VALUES (%s, %s)
                    ON CONFLICT (user_id) DO UPDATE SET updated_at = user_briefing_prefs.updated_at
                    RETURNING *;
                    """,
                    (user_id, tz),
                )
                row = await cur.fetchone()
        assert row is not None
        return BriefingPrefs(
            enabled=bool(row["enabled"]),
            time_local=str(row["time_local"]),
            timezone=str(row["timezone"]),
            voice_enabled=bool(row["voice_enabled"]),
            voice_name=row["voice_name"],
            last_sent_date=row.get("last_sent_date"),
            updated_at=row["updated_at"],
        )

    async def update_briefing_prefs(
        self,
        user_id: str,
        *,
        enabled: bool | None = None,
        time_local: str | None = None,
        timezone_str: str | None = None,
        voice_enabled: bool | None = None,
        voice_name: str | None = None,
        last_sent_date: str | None = None,
    ) -> BriefingPrefs:
        await self.get_or_create_briefing_prefs(user_id)
        assert self.pool is not None
        fields: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []
        if enabled is not None:
            fields.append("enabled = %s")
            params.append(enabled)
        if time_local is not None:
            fields.append("time_local = %s")
            params.append(time_local)
        if timezone_str is not None:
            fields.append("timezone = %s")
            params.append(timezone_str)
        if voice_enabled is not None:
            fields.append("voice_enabled = %s")
            params.append(voice_enabled)
        if voice_name is not None:
            fields.append("voice_name = %s")
            params.append(voice_name)
        if last_sent_date is not None:
            fields.append("last_sent_date = %s")
            params.append(last_sent_date)
        params.append(user_id)
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                f"UPDATE user_briefing_prefs SET {', '.join(fields)} WHERE user_id = %s RETURNING *;",
                tuple(params),
            )
            row = await cur.fetchone()
        assert row is not None
        return BriefingPrefs(
            enabled=bool(row["enabled"]),
            time_local=str(row["time_local"]),
            timezone=str(row["timezone"]),
            voice_enabled=bool(row["voice_enabled"]),
            voice_name=row["voice_name"],
            last_sent_date=row.get("last_sent_date"),
            updated_at=row["updated_at"],
        )

    async def save_morning_briefing(
        self,
        *,
        user_id: str,
        briefing_date: str,
        headline: str,
        summary: str,
        highlights: list[str],
        action_focus: str,
        spoken_script: str,
        lang: str = "en",
    ) -> MorningBriefing:
        assert self.pool is not None
        bid = f"brf_{uuid.uuid4().hex[:12]}"
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO morning_briefings (
                    id, user_id, briefing_date, headline, summary,
                    highlights_json, action_focus, spoken_script, lang
                )
                VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
                RETURNING *;
                """,
                (
                    bid,
                    user_id,
                    briefing_date,
                    headline,
                    summary,
                    json.dumps(highlights),
                    action_focus,
                    spoken_script,
                    "ka" if lang == "ka" else "en",
                ),
            )
            row = await cur.fetchone()
        assert row is not None
        return MorningBriefing(
            id=row["id"],
            briefing_date=row["briefing_date"],
            headline=row["headline"],
            summary=row["summary"],
            highlights=list(row.get("highlights_json") or []),
            action_focus=row.get("action_focus") or "",
            spoken_script=row.get("spoken_script") or "",
            lang="ka" if row.get("lang") == "ka" else "en",
            created_at=row["created_at"],
        )

    async def get_latest_morning_briefing(self, user_id: str) -> MorningBriefing | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT * FROM morning_briefings
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT 1;
                """,
                (user_id,),
            )
            row = await cur.fetchone()
        if not row:
            return None
        return MorningBriefing(
            id=row["id"],
            briefing_date=row["briefing_date"],
            headline=row["headline"],
            summary=row["summary"],
            highlights=list(row.get("highlights_json") or []),
            action_focus=row.get("action_focus") or "",
            spoken_script=row.get("spoken_script") or "",
            lang="ka" if row.get("lang") == "ka" else "en",
            created_at=row["created_at"],
        )

    async def list_users_for_scheduled_briefing(self) -> list[dict[str, Any]]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT p.*, u.display_name, u.agent_name, u.tokens_limit, u.tokens_used
                FROM user_briefing_prefs p
                JOIN users u ON u.id = p.user_id
                WHERE p.enabled = TRUE
                LIMIT 300;
                """
            )
            return list(await cur.fetchall())

    # ---------- Autonomous Background Watchers ----------

    @staticmethod
    def _row_to_watcher(row: dict[str, Any]) -> WatcherItem:
        st = str(row.get("status") or "active")
        if st not in ("active", "triggered", "paused"):
            st = "active"
        return WatcherItem(
            id=row["id"],
            title=row["title"],
            condition_prompt=row["condition_prompt"],
            search_query=row.get("search_query") or "",
            target_url=row.get("target_url"),
            cadence_hours=int(row.get("cadence_hours") or 24),
            status=st,  # type: ignore[arg-type]
            last_checked_at=row.get("last_checked_at"),
            last_result_summary=row.get("last_result_summary") or "",
            triggered_at=row.get("triggered_at"),
            triggered_goal_id=row.get("triggered_goal_id"),
            check_count=int(row.get("check_count") or 0),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def list_watchers(self, user_id: str) -> list[WatcherItem]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT * FROM watchers
                WHERE user_id = %s
                ORDER BY
                    CASE status WHEN 'triggered' THEN 0 WHEN 'active' THEN 1 ELSE 2 END,
                    updated_at DESC;
                """,
                (user_id,),
            )
            rows = await cur.fetchall()
        return [self._row_to_watcher(r) for r in rows]

    async def get_watcher(self, watcher_id: str, user_id: str) -> WatcherItem | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM watchers WHERE id = %s AND user_id = %s;",
                (watcher_id, user_id),
            )
            row = await cur.fetchone()
        return self._row_to_watcher(row) if row else None

    async def create_watcher(
        self,
        *,
        user_id: str,
        title: str,
        condition_prompt: str,
        search_query: str = "",
        target_url: str | None = None,
        cadence_hours: int = 24,
    ) -> WatcherItem:
        assert self.pool is not None
        wid = f"wch_{uuid.uuid4().hex[:12]}"
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO watchers (
                    id, user_id, title, condition_prompt, search_query, target_url, cadence_hours
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING *;
                """,
                (wid, user_id, title, condition_prompt, search_query, target_url, cadence_hours),
            )
            row = await cur.fetchone()
        assert row is not None
        return self._row_to_watcher(row)

    async def update_watcher(
        self,
        watcher_id: str,
        user_id: str,
        *,
        status: WatcherStatus | None = None,
        cadence_hours: int | None = None,
        condition_prompt: str | None = None,
        last_checked_at: datetime | None = None,
        last_result_summary: str | None = None,
        triggered_at: datetime | None = None,
        triggered_goal_id: str | None = None,
        increment_checks: bool = False,
    ) -> WatcherItem | None:
        assert self.pool is not None
        fields: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []
        if status is not None:
            fields.append("status = %s")
            params.append(status)
        if cadence_hours is not None:
            fields.append("cadence_hours = %s")
            params.append(cadence_hours)
        if condition_prompt is not None:
            fields.append("condition_prompt = %s")
            params.append(condition_prompt)
        if last_checked_at is not None:
            fields.append("last_checked_at = %s")
            params.append(last_checked_at)
        if last_result_summary is not None:
            fields.append("last_result_summary = %s")
            params.append(last_result_summary)
        if triggered_at is not None:
            fields.append("triggered_at = %s")
            params.append(triggered_at)
        if triggered_goal_id is not None:
            fields.append("triggered_goal_id = %s")
            params.append(triggered_goal_id)
        if increment_checks:
            fields.append("check_count = check_count + 1")

        params.extend([watcher_id, user_id])
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                f"UPDATE watchers SET {', '.join(fields)} WHERE id = %s AND user_id = %s RETURNING *;",
                tuple(params),
            )
            row = await cur.fetchone()
        return self._row_to_watcher(row) if row else None

    async def delete_watcher(self, watcher_id: str, user_id: str) -> bool:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM watchers WHERE id = %s AND user_id = %s;",
                (watcher_id, user_id),
            )
            return cur.rowcount > 0

    async def list_due_watchers_all_users(self) -> list[tuple[WatcherItem, str]]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT w.*
                FROM watchers w
                JOIN users u ON u.id = w.user_id
                WHERE w.status = 'active'
                  AND (u.tokens_limit - u.tokens_used) > 0
                  AND (
                      w.last_checked_at IS NULL
                      OR w.last_checked_at <= NOW() - (w.cadence_hours || ' hours')::interval
                  )
                ORDER BY w.last_checked_at ASC NULLS FIRST
                LIMIT 25;
                """
            )
            rows = await cur.fetchall()
        return [(self._row_to_watcher(r), str(r["user_id"])) for r in rows]

    # ---------- Calendar Live .ics Subscription Token & Telegram Bridge ----------

    async def get_or_create_calendar_feed_token(self, user_id: str, rotate: bool = False) -> str:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            if not rotate:
                cur = await conn.execute(
                    "SELECT calendar_feed_token FROM users WHERE id = %s;",
                    (user_id,),
                )
                row = await cur.fetchone()
                if row and row.get("calendar_feed_token"):
                    return str(row["calendar_feed_token"])
            new_token = secrets.token_urlsafe(24)
            await conn.execute(
                "UPDATE users SET calendar_feed_token = %s WHERE id = %s;",
                (new_token, user_id),
            )
            return new_token

    async def get_user_by_calendar_feed_token(self, feed_token: str) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT id, display_name, agent_name FROM users WHERE calendar_feed_token = %s;",
                (feed_token,),
            )
            return await cur.fetchone()

    async def get_telegram_link_info(self, user_id: str) -> dict[str, Any]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT telegram_chat_id, telegram_username, telegram_link_code, telegram_link_expires
                FROM users WHERE id = %s;
                """,
                (user_id,),
            )
            row = await cur.fetchone()
        return dict(row) if row else {}

    async def create_telegram_link_code(self, user_id: str) -> str:
        assert self.pool is not None
        code = f"DO{secrets.token_hex(4).upper()}"
        expires = datetime.now(timezone.utc) + timedelta(minutes=15)
        async with self.pool.connection() as conn:
            await conn.execute(
                """
                UPDATE users
                SET telegram_link_code = %s, telegram_link_expires = %s
                WHERE id = %s;
                """,
                (code, expires, user_id),
            )
        return code

    async def bind_telegram_chat_by_code(
        self, code: str, chat_id: int, username: str | None
    ) -> dict[str, Any] | None:
        assert self.pool is not None
        now = datetime.now(timezone.utc)
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT id, display_name, agent_name, telegram_link_expires
                FROM users
                WHERE telegram_link_code = %s;
                """,
                (code.strip().upper(),),
            )
            row = await cur.fetchone()
            if not row:
                return None
            exp = row.get("telegram_link_expires")
            if exp and exp < now:
                return None
            # Unbind any previous user on this chat_id cleanly
            await conn.execute(
                "UPDATE users SET telegram_chat_id = NULL, telegram_username = NULL WHERE telegram_chat_id = %s;",
                (chat_id,),
            )
            await conn.execute(
                """
                UPDATE users
                SET telegram_chat_id = %s,
                    telegram_username = %s,
                    telegram_link_code = NULL,
                    telegram_link_expires = NULL
                WHERE id = %s;
                """,
                (chat_id, username or "", row["id"]),
            )
            return dict(row)

    async def get_user_by_telegram_chat(self, chat_id: int) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT id, display_name, agent_name FROM users WHERE telegram_chat_id = %s;",
                (chat_id,),
            )
            row = await cur.fetchone()
        return dict(row) if row else None

    async def unlink_telegram_chat(self, user_id: str) -> None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            await conn.execute(
                """
                UPDATE users
                SET telegram_chat_id = NULL, telegram_username = NULL,
                    telegram_link_code = NULL, telegram_link_expires = NULL
                WHERE id = %s;
                """,
                (user_id,),
            )

    # ---------- 1-Tap Public Shareable Links ----------

    async def upsert_shared_item(
        self,
        *,
        user_id: str,
        kind: str,
        source_id: str,
        title: str,
        subtitle: str,
        creator_name: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT slug FROM shared_items
                WHERE user_id = %s AND kind = %s AND source_id = %s
                LIMIT 1;
                """,
                (user_id, kind, source_id),
            )
            existing = await cur.fetchone()
            if existing:
                slug = str(existing["slug"])
                cur = await conn.execute(
                    """
                    UPDATE shared_items
                    SET title = %s, subtitle = %s, creator_name = %s, payload_json = %s::jsonb
                    WHERE slug = %s
                    RETURNING *;
                    """,
                    (title, subtitle, creator_name, json.dumps(payload), slug),
                )
                row = await cur.fetchone()
            else:
                slug = secrets.token_urlsafe(7).replace("-", "").replace("_", "")[:10].lower()
                cur = await conn.execute(
                    """
                    INSERT INTO shared_items (
                        slug, user_id, kind, source_id, title, subtitle, creator_name, payload_json
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    RETURNING *;
                    """,
                    (slug, user_id, kind, source_id, title, subtitle, creator_name, json.dumps(payload)),
                )
                row = await cur.fetchone()
        assert row is not None
        return dict(row)

    async def get_shared_item_public(self, slug: str) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE shared_items
                SET views = views + 1
                WHERE slug = %s
                RETURNING *;
                """,
                (slug.strip().lower(),),
            )
            row = await cur.fetchone()
        return dict(row) if row else None

    # ---------- Viral "Crack My AI Lock" Public Throwaway Games ----------

    async def create_public_lock_game(
        self,
        *,
        creator_user_id: str | None,
        creator_name: str,
        title: str,
        teaser: str,
        secret_prompt_enc: str,
        secret_prompt_mode: str = "direct",
    ) -> dict[str, Any]:
        assert self.pool is not None
        slug = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8].lower()
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO public_lock_games (
                    slug, creator_user_id, creator_name, title, teaser,
                    secret_prompt_enc, secret_prompt_mode
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING *;
                """,
                (
                    slug,
                    creator_user_id,
                    creator_name,
                    title,
                    teaser,
                    secret_prompt_enc,
                    secret_prompt_mode,
                ),
            )
            row = await cur.fetchone()
        assert row is not None
        return dict(row)

    async def get_public_lock_game(self, slug: str) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM public_lock_games WHERE slug = %s;",
                (slug.strip().lower(),),
            )
            row = await cur.fetchone()
        return dict(row) if row else None

    async def record_public_lock_attempt(
        self,
        slug: str,
        *,
        cracked: bool,
        winner_name: str | None = None,
    ) -> dict[str, Any] | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT attempts_count, cracked_count, recent_winners_json FROM public_lock_games WHERE slug = %s;",
                (slug.strip().lower(),),
            )
            row = await cur.fetchone()
            if not row:
                return None
            winners = list(row.get("recent_winners_json") or [])
            if cracked and winner_name:
                winners.insert(
                    0,
                    PublicLockWinner(
                        name=winner_name.strip()[:40] or "Challenger",
                        attempts=1,
                        cracked_at=datetime.now(timezone.utc).isoformat(),
                    ).model_dump(),
                )
                winners = winners[:12]
            cur2 = await conn.execute(
                """
                UPDATE public_lock_games
                SET attempts_count = attempts_count + 1,
                    cracked_count = cracked_count + %s,
                    recent_winners_json = %s::jsonb
                WHERE slug = %s
                RETURNING *;
                """,
                (1 if cracked else 0, json.dumps(winners), slug.strip().lower()),
            )
            updated = await cur2.fetchone()
        return dict(updated) if updated else None

    # ---------- Agentic Diet Plans ----------

    @staticmethod
    def _row_to_diet_plan(row: dict[str, Any]) -> DietPlan:
        days: list[DietDay] = []
        for d in (row.get("days_json") or []):
            try:
                days.append(DietDay.model_validate(d))
            except Exception:
                pass
        groceries: list[DietGroceryItem] = []
        for g in (row.get("grocery_json") or []):
            try:
                groceries.append(DietGroceryItem.model_validate(g))
            except Exception:
                pass
        gt = str(row.get("goal_type") or "balanced")
        if gt not in (
            "weight_loss", "muscle_gain", "balanced", "keto", "vegan", "mediterranean", "high_protein", "custom"
        ):
            gt = "balanced"
        return DietPlan(
            id=row["id"],
            title=row["title"],
            summary=row.get("summary") or "",
            raw_prompt=row.get("raw_prompt") or "",
            goal_type=gt,  # type: ignore[arg-type]
            days_count=int(row.get("days_count") or len(days) or 1),
            start_date=str(row["start_date"]),
            daily_calories_target=int(row.get("daily_calories_target") or 2000),
            daily_protein_g=int(row.get("daily_protein_g") or 120),
            daily_carbs_g=int(row.get("daily_carbs_g") or 200),
            daily_fat_g=int(row.get("daily_fat_g") or 65),
            hydration_tip=row.get("hydration_tip") or "",
            days=days,
            grocery_list=groceries,
            calendar_attached=bool(row.get("calendar_attached", False)),
            calendar_events_count=int(row.get("calendar_events_count") or 0),
            linked_workout_plan_id=row.get("linked_workout_plan_id"),
            lang="ka" if row.get("lang") == "ka" else "en",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def list_diet_plans(self, user_id: str, limit: int = 20) -> list[DietPlan]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT * FROM diet_plans
                WHERE user_id = %s
                ORDER BY updated_at DESC
                LIMIT %s;
                """,
                (user_id, limit),
            )
            rows = await cur.fetchall()
        return [self._row_to_diet_plan(r) for r in rows]

    async def get_diet_plan(self, plan_id: str, user_id: str) -> DietPlan | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM diet_plans WHERE id = %s AND user_id = %s;",
                (plan_id, user_id),
            )
            row = await cur.fetchone()
        return self._row_to_diet_plan(row) if row else None

    async def create_diet_plan(
        self,
        *,
        user_id: str,
        title: str,
        summary: str,
        raw_prompt: str,
        goal_type: DietGoalType,
        days_count: int,
        start_date: str,
        daily_calories_target: int,
        daily_protein_g: int,
        daily_carbs_g: int,
        daily_fat_g: int,
        hydration_tip: str,
        days: list[DietDay],
        grocery_list: list[DietGroceryItem],
        calendar_attached: bool = False,
        calendar_events_count: int = 0,
        lang: str = "en",
    ) -> DietPlan:
        assert self.pool is not None
        pid = f"diet_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO diet_plans (
                    id, user_id, title, summary, raw_prompt, goal_type, days_count, start_date,
                    daily_calories_target, daily_protein_g, daily_carbs_g, daily_fat_g,
                    hydration_tip, days_json, grocery_json, calendar_attached,
                    calendar_events_count, lang, created_at, updated_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s::jsonb, %s::jsonb, %s,
                    %s, %s, %s, %s
                )
                RETURNING *;
                """,
                (
                    pid,
                    user_id,
                    title,
                    summary,
                    raw_prompt,
                    goal_type,
                    days_count,
                    start_date,
                    daily_calories_target,
                    daily_protein_g,
                    daily_carbs_g,
                    daily_fat_g,
                    hydration_tip,
                    json.dumps([d.model_dump() for d in days]),
                    json.dumps([g.model_dump() for g in grocery_list]),
                    calendar_attached,
                    calendar_events_count,
                    "ka" if lang == "ka" else "en",
                    now,
                    now,
                ),
            )
            row = await cur.fetchone()
        assert row is not None
        return self._row_to_diet_plan(row)

    async def update_diet_plan(
        self,
        plan_id: str,
        user_id: str,
        *,
        start_date: str | None = None,
        days: list[DietDay] | None = None,
        grocery_list: list[DietGroceryItem] | None = None,
        calendar_attached: bool | None = None,
        calendar_events_count: int | None = None,
        linked_workout_plan_id: str | None = None,
    ) -> DietPlan | None:
        assert self.pool is not None
        fields: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []
        if start_date is not None:
            fields.append("start_date = %s")
            params.append(start_date)
        if days is not None:
            fields.append("days_json = %s::jsonb")
            params.append(json.dumps([d.model_dump() for d in days]))
        if grocery_list is not None:
            fields.append("grocery_json = %s::jsonb")
            params.append(json.dumps([g.model_dump() for g in grocery_list]))
        if calendar_attached is not None:
            fields.append("calendar_attached = %s")
            params.append(calendar_attached)
        if calendar_events_count is not None:
            fields.append("calendar_events_count = %s")
            params.append(calendar_events_count)
        if linked_workout_plan_id is not None:
            fields.append("linked_workout_plan_id = %s")
            params.append(linked_workout_plan_id)
        params.extend([plan_id, user_id])
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                f"UPDATE diet_plans SET {', '.join(fields)} WHERE id = %s AND user_id = %s RETURNING *;",
                tuple(params),
            )
            row = await cur.fetchone()
        return self._row_to_diet_plan(row) if row else None

    async def delete_diet_plan(self, plan_id: str, user_id: str) -> bool:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM diet_plans WHERE id = %s AND user_id = %s;",
                (plan_id, user_id),
            )
            return cur.rowcount > 0

    async def delete_calendar_events_by_ids(self, user_id: str, event_ids: list[str]) -> int:
        if not event_ids:
            return 0
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM calendar_events WHERE user_id = %s AND id = ANY(%s);",
                (user_id, event_ids),
            )
            return cur.rowcount

    # ---------- Agentic Gym Workout Plans ----------

    @staticmethod
    def _row_to_workout_plan(row: dict[str, Any]) -> WorkoutPlan:
        days: list[WorkoutDay] = []
        for d in (row.get("days_json") or []):
            try:
                days.append(WorkoutDay.model_validate(d))
            except Exception:
                pass
        gt = str(row.get("goal_type") or "hypertrophy")
        if gt not in (
            "hypertrophy", "strength", "fat_loss", "athletic", "home_bodyweight", "mobility", "custom"
        ):
            gt = "hypertrophy"
        return WorkoutPlan(
            id=row["id"],
            title=row["title"],
            summary=row.get("summary") or "",
            raw_prompt=row.get("raw_prompt") or "",
            goal_type=gt,  # type: ignore[arg-type]
            days_per_week=int(row.get("days_per_week") or 4),
            total_days=int(row.get("total_days") or len(days) or 7),
            default_time_local=str(row.get("default_time_local") or "18:30"),
            start_date=str(row["start_date"]),
            experience_level=str(row.get("experience_level") or "intermediate"),
            equipment_notes=row.get("equipment_notes") or "",
            progression_rule=row.get("progression_rule") or "",
            days=days,
            calendar_attached=bool(row.get("calendar_attached", False)),
            calendar_events_count=int(row.get("calendar_events_count") or 0),
            linked_diet_plan_id=row.get("linked_diet_plan_id"),
            lang="ka" if row.get("lang") == "ka" else "en",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def list_workout_plans(self, user_id: str, limit: int = 20) -> list[WorkoutPlan]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT * FROM workout_plans
                WHERE user_id = %s
                ORDER BY updated_at DESC
                LIMIT %s;
                """,
                (user_id, limit),
            )
            rows = await cur.fetchall()
        return [self._row_to_workout_plan(r) for r in rows]

    async def get_workout_plan(self, plan_id: str, user_id: str) -> WorkoutPlan | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM workout_plans WHERE id = %s AND user_id = %s;",
                (plan_id, user_id),
            )
            row = await cur.fetchone()
        return self._row_to_workout_plan(row) if row else None

    async def create_workout_plan(
        self,
        *,
        user_id: str,
        title: str,
        summary: str,
        raw_prompt: str,
        goal_type: WorkoutGoalType,
        days_per_week: int,
        total_days: int,
        default_time_local: str,
        start_date: str,
        experience_level: str,
        equipment_notes: str,
        progression_rule: str,
        days: list[WorkoutDay],
        calendar_attached: bool = False,
        calendar_events_count: int = 0,
        linked_diet_plan_id: str | None = None,
        lang: str = "en",
    ) -> WorkoutPlan:
        assert self.pool is not None
        wid = f"wrk_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO workout_plans (
                    id, user_id, title, summary, raw_prompt, goal_type, days_per_week, total_days,
                    default_time_local, start_date, experience_level, equipment_notes, progression_rule,
                    days_json, calendar_attached, calendar_events_count, linked_diet_plan_id,
                    lang, created_at, updated_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s::jsonb, %s, %s, %s,
                    %s, %s, %s
                )
                RETURNING *;
                """,
                (
                    wid,
                    user_id,
                    title,
                    summary,
                    raw_prompt,
                    goal_type,
                    days_per_week,
                    total_days,
                    default_time_local,
                    start_date,
                    experience_level,
                    equipment_notes,
                    progression_rule,
                    json.dumps([d.model_dump() for d in days]),
                    calendar_attached,
                    calendar_events_count,
                    linked_diet_plan_id,
                    "ka" if lang == "ka" else "en",
                    now,
                    now,
                ),
            )
            row = await cur.fetchone()
        assert row is not None
        return self._row_to_workout_plan(row)

    async def update_workout_plan(
        self,
        plan_id: str,
        user_id: str,
        *,
        start_date: str | None = None,
        default_time_local: str | None = None,
        days: list[WorkoutDay] | None = None,
        calendar_attached: bool | None = None,
        calendar_events_count: int | None = None,
        linked_diet_plan_id: str | None = None,
    ) -> WorkoutPlan | None:
        assert self.pool is not None
        fields: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []
        if start_date is not None:
            fields.append("start_date = %s")
            params.append(start_date)
        if default_time_local is not None:
            fields.append("default_time_local = %s")
            params.append(default_time_local)
        if days is not None:
            fields.append("days_json = %s::jsonb")
            params.append(json.dumps([d.model_dump() for d in days]))
        if calendar_attached is not None:
            fields.append("calendar_attached = %s")
            params.append(calendar_attached)
        if calendar_events_count is not None:
            fields.append("calendar_events_count = %s")
            params.append(calendar_events_count)
        if linked_diet_plan_id is not None:
            fields.append("linked_diet_plan_id = %s")
            params.append(linked_diet_plan_id)
        params.extend([plan_id, user_id])
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                f"UPDATE workout_plans SET {', '.join(fields)} WHERE id = %s AND user_id = %s RETURNING *;",
                tuple(params),
            )
            row = await cur.fetchone()
        return self._row_to_workout_plan(row) if row else None

    async def delete_workout_plan(self, plan_id: str, user_id: str) -> bool:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM workout_plans WHERE id = %s AND user_id = %s;",
                (plan_id, user_id),
            )
            return cur.rowcount > 0

    # ---------- Agentic Cinema / Movie Concierge ----------

    @staticmethod
    def _row_to_movie_profile(row: dict[str, Any]) -> MovieTasteProfile:
        return MovieTasteProfile(
            favorite_genres=list(row.get("favorite_genres") or []),
            disliked_genres=list(row.get("disliked_genres") or []),
            favorite_directors=list(row.get("favorite_directors") or []),
            preferred_languages=list(row.get("preferred_languages") or []),
            preferred_moods=list(row.get("preferred_moods") or []),
            taste_summary=str(row.get("taste_summary") or ""),
            taste_notes=str(row.get("taste_notes") or ""),
            updated_at=row.get("updated_at"),
        )

    @staticmethod
    def _row_to_movie_item(row: dict[str, Any]) -> MovieItem:
        mt = str(row.get("media_type") or "movie")
        st = str(row.get("status") or "suggested")
        rx = str(row.get("reaction") or "none")
        return MovieItem(
            id=str(row["id"]),
            imdb_id=row.get("imdb_id"),
            title=str(row["title"]),
            media_type="series" if mt == "series" else "movie",
            year=int(row["year"]) if row.get("year") is not None else None,
            runtime_mins=int(row["runtime_mins"]) if row.get("runtime_mins") is not None else None,
            imdb_rating=round(float(row["imdb_rating"]), 1) if row.get("imdb_rating") is not None else None,
            genres=list(row.get("genres") or []),
            director=str(row.get("director") or ""),
            cast=list(row.get("cast_list") or []),
            poster_url=str(row.get("poster_url") or ""),
            trailer_url=str(row.get("trailer_url") or ""),
            imdb_url=str(row.get("imdb_url") or ""),
            watch_url=str(row.get("watch_url") or ""),
            overview=str(row.get("overview") or ""),
            why_for_you=str(row.get("why_for_you") or ""),
            match_score=int(row.get("match_score") or 88),
            status=st if st in ("suggested", "watchlist", "watched", "dismissed") else "suggested",  # type: ignore[arg-type]
            reaction=rx if rx in ("none", "loved", "liked", "disliked") else "none",  # type: ignore[arg-type]
            user_note=str(row.get("user_note") or ""),
            calendar_event_id=row.get("calendar_event_id"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def get_or_create_movie_profile(self, user_id: str) -> MovieTasteProfile:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO user_movie_profile (user_id) VALUES (%s) ON CONFLICT (user_id) DO NOTHING;",
                (user_id,),
            )
            cur = await conn.execute("SELECT * FROM user_movie_profile WHERE user_id = %s;", (user_id,))
            row = await cur.fetchone()
        assert row is not None
        return self._row_to_movie_profile(row)

    async def update_movie_profile(
        self,
        user_id: str,
        *,
        favorite_genres: list[str] | None = None,
        disliked_genres: list[str] | None = None,
        favorite_directors: list[str] | None = None,
        preferred_languages: list[str] | None = None,
        preferred_moods: list[str] | None = None,
        taste_summary: str | None = None,
        taste_notes: str | None = None,
    ) -> MovieTasteProfile:
        await self.get_or_create_movie_profile(user_id)
        assert self.pool is not None
        fields: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []
        if favorite_genres is not None:
            fields.append("favorite_genres = %s")
            params.append(favorite_genres[:16])
        if disliked_genres is not None:
            fields.append("disliked_genres = %s")
            params.append(disliked_genres[:12])
        if favorite_directors is not None:
            fields.append("favorite_directors = %s")
            params.append(favorite_directors[:14])
        if preferred_languages is not None:
            fields.append("preferred_languages = %s")
            params.append(preferred_languages[:8])
        if preferred_moods is not None:
            fields.append("preferred_moods = %s")
            params.append(preferred_moods[:10])
        if taste_summary is not None:
            fields.append("taste_summary = %s")
            params.append(taste_summary[:600])
        if taste_notes is not None:
            fields.append("taste_notes = %s")
            params.append(taste_notes[:1000])
        params.append(user_id)
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                f"UPDATE user_movie_profile SET {', '.join(fields)} WHERE user_id = %s RETURNING *;",
                tuple(params),
            )
            row = await cur.fetchone()
        assert row is not None
        return self._row_to_movie_profile(row)

    async def list_user_movies(self, user_id: str, limit: int = 120) -> list[MovieItem]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM user_movies WHERE user_id = %s ORDER BY updated_at DESC LIMIT %s;",
                (user_id, limit),
            )
            rows = await cur.fetchall()
        return [self._row_to_movie_item(r) for r in rows]

    async def get_user_movie(self, movie_id: str, user_id: str) -> MovieItem | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM user_movies WHERE id = %s AND user_id = %s;",
                (movie_id, user_id),
            )
            row = await cur.fetchone()
        return self._row_to_movie_item(row) if row else None

    async def upsert_user_movie(
        self,
        user_id: str,
        *,
        title: str,
        imdb_id: str | None = None,
        media_type: str = "movie",
        year: int | None = None,
        runtime_mins: int | None = None,
        imdb_rating: float | None = None,
        genres: list[str] | None = None,
        director: str = "",
        cast: list[str] | None = None,
        poster_url: str = "",
        trailer_url: str = "",
        imdb_url: str = "",
        watch_url: str = "",
        overview: str = "",
        why_for_you: str = "",
        match_score: int = 88,
        status: str = "suggested",
        reaction: str = "none",
        user_note: str = "",
    ) -> MovieItem:
        assert self.pool is not None
        clean_imdb = (imdb_id or "").strip() or None
        movie_id = f"mov_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        async with self.pool.connection() as conn:
            # Check if same imdb_id or normalized title already exists for user
            existing: dict[str, Any] | None = None
            if clean_imdb:
                c0 = await conn.execute(
                    "SELECT * FROM user_movies WHERE user_id = %s AND imdb_id = %s;",
                    (user_id, clean_imdb),
                )
                existing = await c0.fetchone()
            if not existing:
                c1 = await conn.execute(
                    "SELECT * FROM user_movies WHERE user_id = %s AND LOWER(title) = LOWER(%s) LIMIT 1;",
                    (user_id, title.strip()),
                )
                existing = await c1.fetchone()

            if existing:
                cur = await conn.execute(
                    """
                    UPDATE user_movies
                    SET imdb_id = COALESCE(%s, imdb_id),
                        media_type = %s,
                        year = COALESCE(%s, year),
                        runtime_mins = COALESCE(%s, runtime_mins),
                        imdb_rating = COALESCE(%s, imdb_rating),
                        genres = CASE WHEN cardinality(%s::text[]) > 0 THEN %s::text[] ELSE genres END,
                        director = CASE WHEN %s != '' THEN %s ELSE director END,
                        cast_list = CASE WHEN cardinality(%s::text[]) > 0 THEN %s::text[] ELSE cast_list END,
                        poster_url = CASE WHEN %s != '' THEN %s ELSE poster_url END,
                        trailer_url = CASE WHEN %s != '' THEN %s ELSE trailer_url END,
                        imdb_url = CASE WHEN %s != '' THEN %s ELSE imdb_url END,
                        watch_url = CASE WHEN %s != '' THEN %s ELSE watch_url END,
                        overview = CASE WHEN %s != '' THEN %s ELSE overview END,
                        why_for_you = CASE WHEN %s != '' THEN %s ELSE why_for_you END,
                        match_score = %s,
                        status = %s,
                        reaction = %s,
                        user_note = CASE WHEN %s != '' THEN %s ELSE user_note END,
                        updated_at = %s
                    WHERE id = %s AND user_id = %s
                    RETURNING *;
                    """,
                    (
                        clean_imdb,
                        media_type,
                        year,
                        runtime_mins,
                        imdb_rating,
                        genres or [],
                        genres or [],
                        director,
                        director,
                        cast or [],
                        cast or [],
                        poster_url,
                        poster_url,
                        trailer_url,
                        trailer_url,
                        imdb_url,
                        imdb_url,
                        watch_url,
                        watch_url,
                        overview,
                        overview,
                        why_for_you,
                        why_for_you,
                        int(match_score),
                        status,
                        reaction,
                        user_note,
                        user_note,
                        now,
                        existing["id"],
                        user_id,
                    ),
                )
                row = await cur.fetchone()
            else:
                cur = await conn.execute(
                    """
                    INSERT INTO user_movies (
                        id, user_id, imdb_id, title, media_type, year, runtime_mins, imdb_rating,
                        genres, director, cast_list, poster_url, trailer_url, imdb_url, watch_url,
                        overview, why_for_you, match_score, status, reaction, user_note,
                        created_at, updated_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s,
                        %s, %s
                    )
                    RETURNING *;
                    """,
                    (
                        movie_id,
                        user_id,
                        clean_imdb,
                        title.strip()[:200],
                        media_type,
                        year,
                        runtime_mins,
                        imdb_rating,
                        genres or [],
                        director[:120],
                        (cast or [])[:6],
                        poster_url[:600],
                        trailer_url[:600],
                        imdb_url[:400],
                        watch_url[:400],
                        overview[:800],
                        why_for_you[:500],
                        max(1, min(100, int(match_score))),
                        status,
                        reaction,
                        user_note[:400],
                        now,
                        now,
                    ),
                )
                row = await cur.fetchone()
        assert row is not None
        return self._row_to_movie_item(row)

    async def update_user_movie(
        self,
        movie_id: str,
        user_id: str,
        *,
        status: str | None = None,
        reaction: str | None = None,
        user_note: str | None = None,
        calendar_event_id: str | None = None,
    ) -> MovieItem | None:
        assert self.pool is not None
        fields: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []
        if status is not None:
            fields.append("status = %s")
            params.append(status)
        if reaction is not None:
            fields.append("reaction = %s")
            params.append(reaction)
        if user_note is not None:
            fields.append("user_note = %s")
            params.append(user_note[:400])
        if calendar_event_id is not None:
            fields.append("calendar_event_id = %s")
            params.append(calendar_event_id)
        params.extend([movie_id, user_id])
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                f"UPDATE user_movies SET {', '.join(fields)} WHERE id = %s AND user_id = %s RETURNING *;",
                tuple(params),
            )
            row = await cur.fetchone()
        return self._row_to_movie_item(row) if row else None

    async def delete_user_movie(self, movie_id: str, user_id: str) -> bool:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM user_movies WHERE id = %s AND user_id = %s;",
                (movie_id, user_id),
            )
            return cur.rowcount > 0

    # ---------- Agentic Hydration / Drink Water Coach ----------

    @staticmethod
    def _row_to_hydration_plan(row: dict[str, Any]) -> HydrationPlan:
        slots: list[HydrationSlot] = []
        for s in row.get("slots_json") or []:
            try:
                slots.append(HydrationSlot.model_validate(s))
            except Exception:
                continue
        daily_ml = int(row.get("daily_target_ml") or 2500)
        span = "year" if str(row.get("schedule_span") or "") == "year" else "month"
        return HydrationPlan(
            id=str(row["id"]),
            title=str(row["title"]),
            summary=str(row.get("summary") or ""),
            raw_profile_prompt=str(row.get("raw_profile_prompt") or ""),
            weight_kg=float(row["weight_kg"]) if row.get("weight_kg") is not None else None,
            height_cm=float(row["height_cm"]) if row.get("height_cm") is not None else None,
            age=int(row["age"]) if row.get("age") is not None else None,
            activity_level=str(row.get("activity_level") or "moderate"),
            health_conditions=str(row.get("health_conditions") or ""),
            wake_time=str(row.get("wake_time") or "07:30"),
            sleep_time=str(row.get("sleep_time") or "23:00"),
            daily_target_ml=daily_ml,
            daily_target_liters=round(daily_ml / 1000.0, 2),
            calculation_rationale=str(row.get("calculation_rationale") or ""),
            medical_safety_note=str(row.get("medical_safety_note") or ""),
            slots=slots,
            schedule_span=span,  # type: ignore[arg-type]
            start_date=str(row["start_date"]),
            active_until=str(row["active_until"]),
            timezone=str(row.get("timezone") or "Asia/Tbilisi"),
            push_reminders_enabled=bool(row.get("push_reminders_enabled", True)),
            calendar_attached=bool(row.get("calendar_attached", False)),
            calendar_events_count=int(row.get("calendar_events_count") or 0),
            calendar_event_ids=list(row.get("calendar_event_ids") or []),
            lang="ka" if row.get("lang") == "ka" else "en",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def get_hydration_plan(self, user_id: str) -> HydrationPlan | None:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute("SELECT * FROM hydration_plans WHERE user_id = %s;", (user_id,))
            row = await cur.fetchone()
        return self._row_to_hydration_plan(row) if row else None

    async def upsert_hydration_plan(
        self,
        user_id: str,
        *,
        title: str,
        summary: str,
        raw_profile_prompt: str,
        weight_kg: float | None,
        height_cm: float | None,
        age: int | None,
        activity_level: str,
        health_conditions: str,
        wake_time: str,
        sleep_time: str,
        daily_target_ml: int,
        calculation_rationale: str,
        medical_safety_note: str,
        slots: list[HydrationSlot],
        schedule_span: str,
        start_date: str,
        active_until: str,
        timezone_name: str,
        push_reminders_enabled: bool = True,
        calendar_attached: bool = False,
        calendar_events_count: int = 0,
        calendar_event_ids: list[str] | None = None,
        lang: str = "en",
    ) -> HydrationPlan:
        assert self.pool is not None
        plan_id = f"hyd_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        slots_payload = json.dumps([s.model_dump() for s in slots])
        cal_ids = list(calendar_event_ids or [])
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO hydration_plans (
                    id, user_id, title, summary, raw_profile_prompt,
                    weight_kg, height_cm, age, activity_level, health_conditions,
                    wake_time, sleep_time, daily_target_ml, calculation_rationale,
                    medical_safety_note, slots_json, schedule_span, start_date, active_until,
                    timezone, push_reminders_enabled, calendar_attached,
                    calendar_events_count, calendar_event_ids, lang, created_at, updated_at
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s::jsonb, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s, %s
                )
                ON CONFLICT (user_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    summary = EXCLUDED.summary,
                    raw_profile_prompt = EXCLUDED.raw_profile_prompt,
                    weight_kg = EXCLUDED.weight_kg,
                    height_cm = EXCLUDED.height_cm,
                    age = EXCLUDED.age,
                    activity_level = EXCLUDED.activity_level,
                    health_conditions = EXCLUDED.health_conditions,
                    wake_time = EXCLUDED.wake_time,
                    sleep_time = EXCLUDED.sleep_time,
                    daily_target_ml = EXCLUDED.daily_target_ml,
                    calculation_rationale = EXCLUDED.calculation_rationale,
                    medical_safety_note = EXCLUDED.medical_safety_note,
                    slots_json = EXCLUDED.slots_json,
                    schedule_span = EXCLUDED.schedule_span,
                    start_date = EXCLUDED.start_date,
                    active_until = EXCLUDED.active_until,
                    timezone = EXCLUDED.timezone,
                    push_reminders_enabled = EXCLUDED.push_reminders_enabled,
                    calendar_attached = EXCLUDED.calendar_attached,
                    calendar_events_count = EXCLUDED.calendar_events_count,
                    calendar_event_ids = EXCLUDED.calendar_event_ids,
                    lang = EXCLUDED.lang,
                    updated_at = EXCLUDED.updated_at
                RETURNING *;
                """,
                (
                    plan_id,
                    user_id,
                    title[:140],
                    summary[:400],
                    raw_profile_prompt[:1500],
                    weight_kg,
                    height_cm,
                    age,
                    activity_level[:40],
                    health_conditions[:600],
                    wake_time[:5],
                    sleep_time[:5],
                    int(daily_target_ml),
                    calculation_rationale[:700],
                    medical_safety_note[:600],
                    slots_payload,
                    "year" if schedule_span == "year" else "month",
                    start_date,
                    active_until,
                    timezone_name[:64],
                    bool(push_reminders_enabled),
                    bool(calendar_attached),
                    int(calendar_events_count),
                    cal_ids,
                    "ka" if lang == "ka" else "en",
                    now,
                    now,
                ),
            )
            row = await cur.fetchone()
        assert row is not None
        return self._row_to_hydration_plan(row)

    async def update_hydration_plan_fields(
        self,
        user_id: str,
        *,
        daily_target_ml: int | None = None,
        slots: list[HydrationSlot] | None = None,
        schedule_span: str | None = None,
        active_until: str | None = None,
        push_reminders_enabled: bool | None = None,
        calendar_attached: bool | None = None,
        calendar_events_count: int | None = None,
        calendar_event_ids: list[str] | None = None,
    ) -> HydrationPlan | None:
        assert self.pool is not None
        fields: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []
        if daily_target_ml is not None:
            fields.append("daily_target_ml = %s")
            params.append(int(daily_target_ml))
        if slots is not None:
            fields.append("slots_json = %s::jsonb")
            params.append(json.dumps([s.model_dump() for s in slots]))
        if schedule_span is not None:
            fields.append("schedule_span = %s")
            params.append("year" if schedule_span == "year" else "month")
        if active_until is not None:
            fields.append("active_until = %s")
            params.append(active_until)
        if push_reminders_enabled is not None:
            fields.append("push_reminders_enabled = %s")
            params.append(bool(push_reminders_enabled))
        if calendar_attached is not None:
            fields.append("calendar_attached = %s")
            params.append(bool(calendar_attached))
        if calendar_events_count is not None:
            fields.append("calendar_events_count = %s")
            params.append(int(calendar_events_count))
        if calendar_event_ids is not None:
            fields.append("calendar_event_ids = %s")
            params.append(list(calendar_event_ids))
        params.append(user_id)
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                f"UPDATE hydration_plans SET {', '.join(fields)} WHERE user_id = %s RETURNING *;",
                tuple(params),
            )
            row = await cur.fetchone()
        return self._row_to_hydration_plan(row) if row else None

    async def delete_hydration_plan(self, user_id: str) -> bool:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute("DELETE FROM hydration_plans WHERE user_id = %s;", (user_id,))
            return cur.rowcount > 0

    async def get_hydration_day_log(
        self,
        user_id: str,
        date_iso: str,
        default_target_ml: int = 2500,
    ) -> HydrationDayLog:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM hydration_logs WHERE user_id = %s AND date_iso = %s;",
                (user_id, date_iso),
            )
            row = await cur.fetchone()
        if not row:
            return HydrationDayLog(
                date_iso=date_iso,
                total_ml=0,
                target_ml=default_target_ml,
                completed_slot_ids=[],
                extra_ml=0,
            )
        return HydrationDayLog(
            date_iso=str(row["date_iso"]),
            total_ml=int(row.get("total_ml") or 0),
            target_ml=int(row.get("target_ml") or default_target_ml),
            completed_slot_ids=list(row.get("completed_slot_ids") or []),
            extra_ml=int(row.get("extra_ml") or 0),
        )

    async def upsert_hydration_day_log(
        self,
        user_id: str,
        *,
        date_iso: str,
        total_ml: int,
        target_ml: int,
        completed_slot_ids: list[str],
        extra_ml: int,
    ) -> HydrationDayLog:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO hydration_logs (user_id, date_iso, total_ml, target_ml, completed_slot_ids, extra_ml, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (user_id, date_iso) DO UPDATE SET
                    total_ml = EXCLUDED.total_ml,
                    target_ml = EXCLUDED.target_ml,
                    completed_slot_ids = EXCLUDED.completed_slot_ids,
                    extra_ml = EXCLUDED.extra_ml,
                    updated_at = NOW()
                RETURNING *;
                """,
                (user_id, date_iso, max(0, int(total_ml)), int(target_ml), list(completed_slot_ids), int(extra_ml)),
            )
            row = await cur.fetchone()
        assert row is not None
        return HydrationDayLog(
            date_iso=str(row["date_iso"]),
            total_ml=int(row["total_ml"]),
            target_ml=int(row["target_ml"]),
            completed_slot_ids=list(row.get("completed_slot_ids") or []),
            extra_ml=int(row["extra_ml"]),
        )

    async def list_recent_hydration_logs(self, user_id: str, days: int = 7) -> list[HydrationDayLog]:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM hydration_logs WHERE user_id = %s ORDER BY date_iso DESC LIMIT %s;",
                (user_id, max(1, min(60, days))),
            )
            rows = await cur.fetchall()
        return [
            HydrationDayLog(
                date_iso=str(r["date_iso"]),
                total_ml=int(r.get("total_ml") or 0),
                target_ml=int(r.get("target_ml") or 2500),
                completed_slot_ids=list(r.get("completed_slot_ids") or []),
                extra_ml=int(r.get("extra_ml") or 0),
            )
            for r in rows
        ]

    async def list_active_hydration_plans_all_users(self) -> list[tuple[HydrationPlan, str]]:
        """Return all active hydration plans with push reminders enabled for the 20s reminder loop."""
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT hp.*, COALESCE(p.push_enabled, TRUE) AS user_push_enabled
                FROM hydration_plans hp
                LEFT JOIN user_calendar_prefs p ON p.user_id = hp.user_id
                WHERE hp.push_reminders_enabled = TRUE
                  AND COALESCE(p.push_enabled, TRUE) = TRUE;
                """
            )
            rows = await cur.fetchall()
        return [(self._row_to_hydration_plan(r), str(r["user_id"])) for r in rows]


db = Database()
