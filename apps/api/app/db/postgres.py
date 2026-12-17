import json
import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import TypeAdapter

from app.config import get_settings
from app.schemas.models import (
    ActivityEvent,
    AttachmentMeta,
    AutonomyLevel,
    CalendarEvent,
    CalendarPrefs,
    DecisionCardPayload,
    FinalArtifact,
    GoalResponse,
    GoalStatus,
    MemoryItem,
    MissionState,
    NoteAccent,
    NoteCategory,
    NoteChecklistItem,
    PaymentOrderSummary,
    QuickNote,
    TokenUsageEntry,
    TokenWallet,
    UserProfile,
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

    async def open(self) -> None:
        self.pool = AsyncConnectionPool(
            conninfo=self.settings.normalized_database_url,
            min_size=1,
            max_size=10,
            open=False,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        await self.pool.open()
        await self.init_schema()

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
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS voiceprint_json JSONB;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS handle TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS secret_prompt_enc TEXT;")
            await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS secret_prompt_mode TEXT NOT NULL DEFAULT 'direct';")
            await conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_handle ON users (handle) WHERE handle IS NOT NULL;"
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
                "SELECT plan_tier, tokens_limit, tokens_used FROM users WHERE id = %s;",
                (user_id,),
            )
            urow = await u_cur.fetchone()
            plan_tier = str(urow["plan_tier"]) if urow else "free"
            tokens_limit = int(urow["tokens_limit"]) if urow else 50_000
            tokens_used = int(urow["tokens_used"]) if urow else 0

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
        return TokenWallet(
            plan_tier=plan_tier,
            tokens_limit=tokens_limit,
            tokens_used=tokens_used,
            tokens_remaining=remaining,
            pct_used=pct_used,
            bog_mode="live" if self.settings.bog_live_enabled else "sandbox",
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
    ) -> PaymentOrderSummary:
        assert self.pool is not None
        async with self.pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO payment_orders (
                    id, user_id, plan_id, tokens_amount, amount_gel, currency,
                    provider, bog_order_id, redirect_url, goal_id, pending_intent, status
                )
                VALUES (%s, %s, %s, %s, %s, 'GEL', %s, %s, %s, %s, %s, 'pending')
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
                await conn.execute(
                    """
                    UPDATE users
                    SET tokens_limit = tokens_limit + %s,
                        plan_tier = %s
                    WHERE id = %s;
                    """,
                    (int(row["tokens_amount"]), str(row["plan_id"]), str(row["user_id"])),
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

    async def list_calendar_events(self, user_id: str, limit: int = 250) -> list[CalendarEvent]:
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
                  AND e.starts_at >= %s
                  AND e.starts_at <= %s
                ORDER BY e.starts_at ASC
                LIMIT 400;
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


db = Database()
