from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from app.auth.rate_limit_cache import guard_cache
from app.config import get_settings
from app.db.postgres import db
from app.llm import resolve_tier_spec

USD_TO_GEL = 2.75
BOG_FEE_RATE = 0.02

# Official OpenAI per-1M-token prices (USD): (input_per_1m, output_per_1m)
MODEL_PRICING_USD: dict[str, tuple[float, float]] = {
    "gpt-6-luna": (0.10, 0.50),
    "gpt-6.1-terra": (1.00, 5.00),
    "gpt-6.2-sol": (2.00, 10.00),
    "gpt-6.3-astra": (8.00, 40.00),
    "voice": (0.30, 0.90),
    "embeddings": (0.02, 0.00),
}

_MODEL_TAG_RE = re.compile(r"\[([a-zA-Z0-9._-]+)\]")


def hash_admin_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=64)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_admin_credentials(username: str, password: str) -> bool:
    settings = get_settings()
    expected_user = settings.admin_username.strip()
    if not expected_user:
        return False
    if not hmac.compare_digest(username.strip(), expected_user):
        return False

    pw_hash = settings.admin_password_hash.strip()
    if pw_hash.startswith("scrypt$"):
        parts = pw_hash.split("$")
        if len(parts) != 3:
            return False
        try:
            salt = bytes.fromhex(parts[1])
            expected_dk = bytes.fromhex(parts[2])
            actual_dk = hashlib.scrypt(
                password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected_dk)
            )
            return hmac.compare_digest(actual_dk, expected_dk)
        except Exception:
            return False

    if settings.admin_password:
        return hmac.compare_digest(password, settings.admin_password)
    return False


def _admin_signing_key() -> bytes:
    secret = get_settings().auth_secret_key.encode("utf-8")
    return hashlib.sha3_512(b"do-agentic-admin-v1:" + secret).digest()


def mint_admin_token(username: str, ttl_hours: int = 24) -> tuple[str, datetime]:
    exp_dt = datetime.now(timezone.utc) + timedelta(hours=ttl_hours)
    payload = {
        "u": username,
        "jti": secrets.token_hex(12),
        "exp": int(exp_dt.timestamp()),
    }
    raw_b64 = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = hmac.new(_admin_signing_key(), raw_b64.encode("ascii"), hashlib.sha3_512).hexdigest()[:64]
    return f"doa_adm_{raw_b64}.{sig}", exp_dt


async def verify_admin_token(token: str) -> dict[str, Any] | None:
    if not token or not token.startswith("doa_adm_"):
        return None
    body = token[len("doa_adm_") :]
    if "." not in body:
        return None
    raw_b64, sig = body.rsplit(".", 1)
    expected_sig = hmac.new(_admin_signing_key(), raw_b64.encode("ascii"), hashlib.sha3_512).hexdigest()[:64]
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        padded = raw_b64 + "=" * (-len(raw_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except Exception:
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    jti = str(payload.get("jti") or "")
    if jti and await guard_cache.get_json(f"admin:revoked:{jti}"):
        return None
    return payload


async def revoke_admin_token(token: str) -> None:
    payload = await verify_admin_token(token)
    if not payload:
        return
    jti = str(payload.get("jti") or "")
    ttl = max(60, int(payload.get("exp", 0)) - int(time.time()))
    if jti:
        await guard_cache.set_json(f"admin:revoked:{jti}", {"revoked": True}, ttl_seconds=ttl)


def _classify_operation_model(operation: str) -> str:
    op = (operation or "").strip().lower()
    m = _MODEL_TAG_RE.search(op)
    if m:
        tag = m.group(1)
        if "astra" in tag:
            return "gpt-6.3-astra"
        if "sol" in tag:
            return "gpt-6.2-sol"
        if "terra" in tag:
            return "gpt-6.1-terra"
        if "luna" in tag:
            return "gpt-6-luna"
    if op.startswith("voice_"):
        return "voice"
    if "embed" in op:
        return "embeddings"
    return "gpt-6-luna"


def _estimate_cost_usd(model_key: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_rate, out_rate = MODEL_PRICING_USD.get(model_key, MODEL_PRICING_USD["gpt-6-luna"])
    return (max(0, prompt_tokens) * in_rate + max(0, completion_tokens) * out_rate) / 1_000_000.0


async def get_admin_overview(*, storage_mode: str, redis_enabled: bool) -> dict[str, Any]:
    assert db.pool is not None
    settings = get_settings()
    now = datetime.now(timezone.utc)

    async with db.pool.connection() as conn:
        # 1) User KPIs
        u_cur = await conn.execute(
            """
            SELECT
                COUNT(*)::int AS total_users,
                COUNT(*) FILTER (WHERE last_seen_at >= NOW() - INTERVAL '24 hours')::int AS active_24h,
                COUNT(*) FILTER (WHERE last_seen_at >= NOW() - INTERVAL '7 days')::int AS active_7d,
                COUNT(*) FILTER (WHERE created_at >= date_trunc('day', NOW()))::int AS new_today,
                COUNT(*) FILTER (WHERE plan_tier = 'free')::int AS free_users,
                COUNT(*) FILTER (WHERE plan_tier = 'spark')::int AS spark_users,
                COUNT(*) FILTER (WHERE plan_tier IN ('pro_monthly', 'pro') AND subscription_status = 'active' AND (subscription_expires_at IS NULL OR subscription_expires_at > NOW()))::int AS active_pro,
                COUNT(*) FILTER (WHERE plan_tier IN ('studio_monthly', 'studio') AND subscription_status = 'active' AND (subscription_expires_at IS NULL OR subscription_expires_at > NOW()))::int AS active_studio,
                COUNT(*) FILTER (WHERE bog_sub_parent_order_id IS NOT NULL OR bog_saved_parent_order_id IS NOT NULL)::int AS saved_cards_count,
                COUNT(*) FILTER (WHERE auto_renew_enabled = TRUE AND bog_sub_parent_order_id IS NOT NULL)::int AS auto_renew_count,
                COUNT(*) FILTER (WHERE secret_prompt_enc IS NOT NULL)::int AS living_prompt_users,
                COUNT(*) FILTER (WHERE telegram_chat_id IS NOT NULL)::int AS telegram_linked_users,
                COALESCE(SUM(tokens_used), 0)::bigint AS total_tokens_used_users,
                COALESCE(SUM(tokens_limit), 0)::bigint AS total_tokens_allocated
            FROM users;
            """
        )
        u_stats = dict(await u_cur.fetchone() or {})

        # 2) Revenue & Payment KPIs
        p_cur = await conn.execute(
            """
            SELECT
                COUNT(*)::int AS total_orders,
                COUNT(*) FILTER (WHERE status = 'paid')::int AS paid_orders,
                COUNT(*) FILTER (WHERE status = 'pending')::int AS pending_orders,
                COUNT(*) FILTER (WHERE status = 'failed')::int AS failed_orders,
                COUNT(*) FILTER (WHERE status = 'paid' AND is_auto_renewal = TRUE)::int AS auto_renew_paid_count,
                COALESCE(SUM(amount_gel) FILTER (WHERE status = 'paid'), 0)::float AS total_revenue_gel,
                COALESCE(SUM(amount_gel) FILTER (WHERE status = 'paid' AND paid_at >= NOW() - INTERVAL '30 days'), 0)::float AS revenue_30d_gel,
                COALESCE(SUM(amount_gel) FILTER (WHERE status = 'paid' AND paid_at >= date_trunc('day', NOW())), 0)::float AS revenue_today_gel
            FROM payment_orders;
            """
        )
        p_stats = dict(await p_cur.fetchone() or {})

        # 3) Plan revenue breakdown
        plan_rev_cur = await conn.execute(
            """
            SELECT
                plan_id,
                COUNT(*) FILTER (WHERE status = 'paid')::int AS paid_count,
                COALESCE(SUM(amount_gel) FILTER (WHERE status = 'paid'), 0)::float AS revenue_gel
            FROM payment_orders
            GROUP BY plan_id
            ORDER BY revenue_gel DESC;
            """
        )
        plan_rev_rows = [dict(r) for r in await plan_rev_cur.fetchall()]

        # 4) Token Ledger breakdown by operation -> accurate per-model cost
        tok_cur = await conn.execute(
            """
            SELECT
                operation,
                COUNT(*)::int AS calls,
                COALESCE(SUM(prompt_tokens), 0)::bigint AS prompt_tokens,
                COALESCE(SUM(completion_tokens), 0)::bigint AS completion_tokens,
                COALESCE(SUM(total_tokens), 0)::bigint AS total_tokens
            FROM token_ledger
            GROUP BY operation;
            """
        )
        tok_rows = await tok_cur.fetchall()

        model_buckets: dict[str, dict[str, Any]] = {}
        total_prompt = 0
        total_comp = 0
        total_tokens_ledger = 0
        total_api_cost_usd = 0.0

        for r in tok_rows:
            mk = _classify_operation_model(str(r["operation"]))
            pt = int(r["prompt_tokens"])
            ct = int(r["completion_tokens"])
            tt = int(r["total_tokens"])
            calls = int(r["calls"])
            cost_usd = _estimate_cost_usd(mk, pt, ct)

            total_prompt += pt
            total_comp += ct
            total_tokens_ledger += tt
            total_api_cost_usd += cost_usd

            b = model_buckets.setdefault(
                mk,
                {
                    "model": mk,
                    "calls": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "cost_usd": 0.0,
                    "cost_gel": 0.0,
                },
            )
            b["calls"] += calls
            b["prompt_tokens"] += pt
            b["completion_tokens"] += ct
            b["total_tokens"] += tt
            b["cost_usd"] += cost_usd
            b["cost_gel"] += cost_usd * USD_TO_GEL

        model_breakdown = sorted(
            [
                {
                    **b,
                    "cost_usd": round(b["cost_usd"], 4),
                    "cost_gel": round(b["cost_gel"], 2),
                }
                for b in model_buckets.values()
            ],
            key=lambda x: x["cost_usd"],
            reverse=True,
        )

        # 5) Feature adoption counters
        feat_cur = await conn.execute(
            """
            SELECT
                (SELECT COUNT(*)::int FROM goals) AS total_goals,
                (SELECT COUNT(*)::int FROM goals WHERE status IN ('working', 'mission', 'needs_call')) AS active_goals,
                (SELECT COUNT(*)::int FROM goals WHERE status = 'handled') AS handled_goals,
                (SELECT COUNT(*)::int FROM quick_notes) AS total_notes,
                (SELECT COUNT(*)::int FROM calendar_events) AS total_calendar_events,
                (SELECT COUNT(*)::int FROM push_subscriptions) AS push_devices,
                (SELECT COUNT(*)::int FROM diet_plans) AS total_diet_plans,
                (SELECT COUNT(*)::int FROM workout_plans) AS total_workout_plans,
                (SELECT COUNT(*)::int FROM watchers WHERE status = 'active') AS active_watchers,
                (SELECT COUNT(*)::int FROM morning_briefings) AS total_briefings,
                (SELECT COUNT(*)::int FROM shared_items) AS total_shares,
                (SELECT COALESCE(SUM(views), 0)::int FROM shared_items) AS total_share_views,
                (SELECT COUNT(*)::int FROM public_lock_games) AS total_lock_games,
                (SELECT COALESCE(SUM(attempts_count), 0)::int FROM public_lock_games) AS total_lock_attempts,
                (SELECT COUNT(*)::int FROM sessions WHERE expires_at > NOW()) AS active_sessions;
            """
        )
        features = dict(await feat_cur.fetchone() or {})

        # 6) 14-day daily trend series (users, revenue, tokens)
        days_list = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(13, -1, -1)]
        day_map: dict[str, dict[str, Any]] = {
            d: {"date": d, "new_users": 0, "revenue_gel": 0.0, "tokens": 0} for d in days_list
        }

        du_cur = await conn.execute(
            """
            SELECT to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD') AS d, COUNT(*)::int AS cnt
            FROM users
            WHERE created_at >= NOW() - INTERVAL '14 days'
            GROUP BY d;
            """
        )
        for r in await du_cur.fetchall():
            if r["d"] in day_map:
                day_map[r["d"]]["new_users"] = int(r["cnt"])

        dr_cur = await conn.execute(
            """
            SELECT to_char(paid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD') AS d, COALESCE(SUM(amount_gel), 0)::float AS rev
            FROM payment_orders
            WHERE status = 'paid' AND paid_at >= NOW() - INTERVAL '14 days'
            GROUP BY d;
            """
        )
        for r in await dr_cur.fetchall():
            if r["d"] in day_map:
                day_map[r["d"]]["revenue_gel"] = round(float(r["rev"]), 2)

        dt_cur = await conn.execute(
            """
            SELECT to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD') AS d, COALESCE(SUM(total_tokens), 0)::bigint AS toks
            FROM token_ledger
            WHERE created_at >= NOW() - INTERVAL '14 days'
            GROUP BY d;
            """
        )
        for r in await dt_cur.fetchall():
            if r["d"] in day_map:
                day_map[r["d"]]["tokens"] = int(r["toks"])

    total_rev_gel = round(float(p_stats.get("total_revenue_gel") or 0.0), 2)
    est_mrr_gel = round(
        int(u_stats.get("active_pro") or 0) * 29.0 + int(u_stats.get("active_studio") or 0) * 69.0,
        2,
    )
    api_cost_gel = round(total_api_cost_usd * USD_TO_GEL, 2)
    bog_fee_gel = round(total_rev_gel * BOG_FEE_RATE, 2)
    net_profit_gel = round(total_rev_gel - api_cost_gel - bog_fee_gel, 2)
    margin_pct = round((net_profit_gel / total_rev_gel) * 100.0, 1) if total_rev_gel > 0 else 0.0

    return {
        "generated_at": now.isoformat(),
        "system": {
            "bog_mode": "live" if settings.bog_live_enabled else "sandbox",
            "storage_mode": storage_mode,
            "redis_enabled": redis_enabled,
            "default_model": settings.openai_model,
            "telegram_enabled": settings.telegram_enabled,
        },
        "users": u_stats,
        "revenue": {
            **p_stats,
            "total_revenue_gel": total_rev_gel,
            "total_revenue_usd": round(total_rev_gel / USD_TO_GEL, 2),
            "revenue_30d_gel": round(float(p_stats.get("revenue_30d_gel") or 0.0), 2),
            "revenue_today_gel": round(float(p_stats.get("revenue_today_gel") or 0.0), 2),
            "estimated_mrr_gel": est_mrr_gel,
            "estimated_mrr_usd": round(est_mrr_gel / USD_TO_GEL, 2),
            "estimated_api_cost_usd": round(total_api_cost_usd, 4),
            "estimated_api_cost_gel": api_cost_gel,
            "estimated_bog_fee_gel": bog_fee_gel,
            "estimated_net_profit_gel": net_profit_gel,
            "estimated_margin_pct": margin_pct,
            "by_plan": plan_rev_rows,
        },
        "tokens": {
            "prompt_tokens": total_prompt,
            "completion_tokens": total_comp,
            "total_tokens": total_tokens_ledger,
            "by_model": model_breakdown,
        },
        "features": features,
        "daily_series": [day_map[d] for d in days_list],
    }


async def list_admin_users(
    *,
    search: str = "",
    plan_filter: str = "all",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    assert db.pool is not None
    limit = max(1, min(250, int(limit)))
    offset = max(0, int(offset))
    q = search.strip()

    where_parts: list[str] = []
    params: list[Any] = []
    if q:
        like = f"%{q}%"
        where_parts.append("(u.display_name ILIKE %s OR u.agent_name ILIKE %s OR COALESCE(u.handle, '') ILIKE %s OR u.id ILIKE %s)")
        params.extend([like, like, like, like])

    pf = plan_filter.strip().lower()
    if pf in ("free", "spark", "pro_monthly", "studio_monthly"):
        where_parts.append("u.plan_tier = %s")
        params.append(pf)
    elif pf == "paid":
        where_parts.append("u.plan_tier != 'free'")
    elif pf == "saved_card":
        where_parts.append("(u.bog_sub_parent_order_id IS NOT NULL OR u.bog_saved_parent_order_id IS NOT NULL)")

    where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

    async with db.pool.connection() as conn:
        cnt_cur = await conn.execute(f"SELECT COUNT(*)::int AS total FROM users u {where_sql};", params)
        total = int((await cnt_cur.fetchone() or {}).get("total", 0))

        cur = await conn.execute(
            f"""
            SELECT
                u.id,
                u.display_name,
                u.agent_name,
                u.handle,
                u.plan_tier,
                u.tokens_limit,
                u.tokens_used,
                u.subscription_status,
                u.subscription_expires_at,
                u.bog_saved_card_brand,
                u.bog_saved_card_mask,
                u.bog_saved_card_expiry,
                u.bog_sub_parent_order_id,
                u.bog_saved_parent_order_id,
                u.auto_renew_enabled,
                u.last_renewal_error,
                (u.secret_prompt_enc IS NOT NULL) AS has_secret_prompt,
                (u.voiceprint_json IS NOT NULL) AS has_voiceprint,
                (u.telegram_chat_id IS NOT NULL) AS telegram_linked,
                u.telegram_username,
                u.created_at,
                u.last_seen_at,
                COALESCE(po.total_paid_gel, 0)::float AS total_paid_gel,
                COALESCE(po.paid_orders_count, 0)::int AS paid_orders_count,
                COALESCE(g.goals_count, 0)::int AS goals_count,
                COALESCE(n.notes_count, 0)::int AS notes_count,
                COALESCE(c.events_count, 0)::int AS events_count,
                COALESCE(dp.diet_count, 0)::int AS diet_count,
                COALESCE(wp.workout_count, 0)::int AS workout_count,
                COALESCE(w.watchers_count, 0)::int AS watchers_count,
                COALESCE(ps.push_count, 0)::int AS push_devices_count
            FROM users u
            LEFT JOIN (
                SELECT user_id,
                       SUM(amount_gel) FILTER (WHERE status = 'paid') AS total_paid_gel,
                       COUNT(*) FILTER (WHERE status = 'paid') AS paid_orders_count
                FROM payment_orders GROUP BY user_id
            ) po ON po.user_id = u.id
            LEFT JOIN (SELECT user_id, COUNT(*) AS goals_count FROM goals GROUP BY user_id) g ON g.user_id = u.id
            LEFT JOIN (SELECT user_id, COUNT(*) AS notes_count FROM quick_notes GROUP BY user_id) n ON n.user_id = u.id
            LEFT JOIN (SELECT user_id, COUNT(*) AS events_count FROM calendar_events GROUP BY user_id) c ON c.user_id = u.id
            LEFT JOIN (SELECT user_id, COUNT(*) AS diet_count FROM diet_plans GROUP BY user_id) dp ON dp.user_id = u.id
            LEFT JOIN (SELECT user_id, COUNT(*) AS workout_count FROM workout_plans GROUP BY user_id) wp ON wp.user_id = u.id
            LEFT JOIN (SELECT user_id, COUNT(*) AS watchers_count FROM watchers GROUP BY user_id) w ON w.user_id = u.id
            LEFT JOIN (SELECT user_id, COUNT(*) AS push_count FROM push_subscriptions GROUP BY user_id) ps ON ps.user_id = u.id
            {where_sql}
            ORDER BY u.last_seen_at DESC
            LIMIT %s OFFSET %s;
            """,
            [*params, limit, offset],
        )
        rows = await cur.fetchall()

    now = datetime.now(timezone.utc)
    items: list[dict[str, Any]] = []
    for r in rows:
        sub_exp = r.get("subscription_expires_at")
        sub_raw = str(r.get("subscription_status") or "none")
        sub_status = "expired" if (sub_exp and sub_exp < now) else sub_raw
        spec = resolve_tier_spec(str(r["plan_tier"]), sub_status)
        t_limit = int(r["tokens_limit"])
        t_used = int(r["tokens_used"])
        t_rem = max(0, t_limit - t_used)
        pct = round(min(100.0, (t_used / max(1, t_limit)) * 100.0), 1)
        has_card = bool(r.get("bog_sub_parent_order_id") or r.get("bog_saved_parent_order_id"))
        items.append(
            {
                "id": r["id"],
                "display_name": r["display_name"],
                "agent_name": r["agent_name"],
                "handle": r["handle"],
                "plan_tier": r["plan_tier"],
                "active_model": spec.primary_model,
                "active_model_label": f"{spec.badge_emoji} {spec.label}",
                "tokens_limit": t_limit,
                "tokens_used": t_used,
                "tokens_remaining": t_rem,
                "pct_used": pct,
                "subscription_status": sub_status,
                "subscription_expires_at": sub_exp.isoformat() if sub_exp else None,
                "has_saved_card": has_card,
                "saved_card_label": (
                    f"{r.get('bog_saved_card_brand') or 'BOG Card'} {r.get('bog_saved_card_mask') or '••••'}"
                    if has_card
                    else None
                ),
                "auto_renew_enabled": bool(r.get("auto_renew_enabled")) and has_card,
                "last_renewal_error": r.get("last_renewal_error"),
                "has_secret_prompt": bool(r.get("has_secret_prompt")),
                "has_voiceprint": bool(r.get("has_voiceprint")),
                "telegram_linked": bool(r.get("telegram_linked")),
                "telegram_username": r.get("telegram_username"),
                "total_paid_gel": round(float(r.get("total_paid_gel") or 0.0), 2),
                "paid_orders_count": int(r.get("paid_orders_count") or 0),
                "goals_count": int(r.get("goals_count") or 0),
                "notes_count": int(r.get("notes_count") or 0),
                "events_count": int(r.get("events_count") or 0),
                "diet_count": int(r.get("diet_count") or 0),
                "workout_count": int(r.get("workout_count") or 0),
                "watchers_count": int(r.get("watchers_count") or 0),
                "push_devices_count": int(r.get("push_devices_count") or 0),
                "created_at": r["created_at"].isoformat(),
                "last_seen_at": r["last_seen_at"].isoformat(),
            }
        )

    return {"total": total, "users": items}


async def get_admin_user_detail(user_id: str) -> dict[str, Any] | None:
    assert db.pool is not None
    async with db.pool.connection() as conn:
        u_cur = await conn.execute(
            """
            SELECT id, display_name, agent_name, handle, plan_tier, tokens_limit, tokens_used,
                   subscription_status, subscription_expires_at, bog_saved_card_brand, bog_saved_card_mask,
                   bog_saved_card_expiry, bog_sub_parent_order_id, bog_saved_parent_order_id,
                   auto_renew_enabled, last_renewal_error, (secret_prompt_enc IS NOT NULL) AS has_secret_prompt,
                   secret_prompt_mode, telegram_username, (telegram_chat_id IS NOT NULL) AS telegram_linked,
                   created_at, last_seen_at
            FROM users WHERE id = %s;
            """,
            (user_id,),
        )
        u = await u_cur.fetchone()
        if not u:
            return None

        sess_cur = await conn.execute(
            "SELECT COUNT(*)::int AS cnt FROM sessions WHERE user_id = %s AND expires_at > NOW();",
            (user_id,),
        )
        active_sessions = int((await sess_cur.fetchone() or {}).get("cnt", 0))

        ord_cur = await conn.execute(
            """
            SELECT id, plan_id, tokens_amount, amount_gel, currency, provider, bog_order_id,
                   save_card_mode, is_auto_renewal, status, created_at, paid_at
            FROM payment_orders
            WHERE user_id = %s
            ORDER BY created_at DESC
            LIMIT 25;
            """,
            (user_id,),
        )
        orders = [
            {
                "id": r["id"],
                "plan_id": r["plan_id"],
                "tokens_amount": int(r["tokens_amount"]),
                "amount_gel": float(r["amount_gel"]),
                "currency": r["currency"],
                "provider": r["provider"],
                "bog_order_id": r["bog_order_id"],
                "save_card_mode": r["save_card_mode"],
                "is_auto_renewal": bool(r["is_auto_renewal"]),
                "status": r["status"],
                "created_at": r["created_at"].isoformat(),
                "paid_at": r["paid_at"].isoformat() if r["paid_at"] else None,
            }
            for r in await ord_cur.fetchall()
        ]

        led_cur = await conn.execute(
            """
            SELECT id, goal_id, operation, prompt_tokens, completion_tokens, total_tokens, created_at
            FROM token_ledger
            WHERE user_id = %s
            ORDER BY created_at DESC
            LIMIT 30;
            """,
            (user_id,),
        )
        ledger = [
            {
                "id": r["id"],
                "goal_id": r["goal_id"],
                "operation": r["operation"],
                "model": _classify_operation_model(str(r["operation"])),
                "prompt_tokens": int(r["prompt_tokens"]),
                "completion_tokens": int(r["completion_tokens"]),
                "total_tokens": int(r["total_tokens"]),
                "est_cost_usd": round(
                    _estimate_cost_usd(
                        _classify_operation_model(str(r["operation"])),
                        int(r["prompt_tokens"]),
                        int(r["completion_tokens"]),
                    ),
                    5,
                ),
                "created_at": r["created_at"].isoformat(),
            }
            for r in await led_cur.fetchall()
        ]

        g_cur = await conn.execute(
            """
            SELECT id, title, raw_intent, status, autonomy, created_at, updated_at
            FROM goals
            WHERE user_id = %s
            ORDER BY updated_at DESC
            LIMIT 15;
            """,
            (user_id,),
        )
        goals = [
            {
                "id": r["id"],
                "title": r["title"],
                "raw_intent": r["raw_intent"],
                "status": r["status"],
                "autonomy": r["autonomy"],
                "created_at": r["created_at"].isoformat(),
                "updated_at": r["updated_at"].isoformat(),
            }
            for r in await g_cur.fetchall()
        ]

    now = datetime.now(timezone.utc)
    sub_exp = u.get("subscription_expires_at")
    sub_status = "expired" if (sub_exp and sub_exp < now) else str(u.get("subscription_status") or "none")
    spec = resolve_tier_spec(str(u["plan_tier"]), sub_status)
    has_card = bool(u.get("bog_sub_parent_order_id") or u.get("bog_saved_parent_order_id"))

    return {
        "user": {
            "id": u["id"],
            "display_name": u["display_name"],
            "agent_name": u["agent_name"],
            "handle": u["handle"],
            "plan_tier": u["plan_tier"],
            "active_model": spec.primary_model,
            "active_model_label": f"{spec.badge_emoji} {spec.label}",
            "tokens_limit": int(u["tokens_limit"]),
            "tokens_used": int(u["tokens_used"]),
            "tokens_remaining": max(0, int(u["tokens_limit"]) - int(u["tokens_used"])),
            "subscription_status": sub_status,
            "subscription_expires_at": sub_exp.isoformat() if sub_exp else None,
            "has_saved_card": has_card,
            "saved_card_label": (
                f"{u.get('bog_saved_card_brand') or 'BOG Card'} {u.get('bog_saved_card_mask') or '••••'}"
                if has_card
                else None
            ),
            "auto_renew_enabled": bool(u.get("auto_renew_enabled")) and has_card,
            "last_renewal_error": u.get("last_renewal_error"),
            "has_secret_prompt": bool(u.get("has_secret_prompt")),
            "secret_prompt_mode": u.get("secret_prompt_mode"),
            "telegram_linked": bool(u.get("telegram_linked")),
            "telegram_username": u.get("telegram_username"),
            "active_sessions": active_sessions,
            "created_at": u["created_at"].isoformat(),
            "last_seen_at": u["last_seen_at"].isoformat(),
        },
        "orders": orders,
        "ledger": ledger,
        "goals": goals,
    }


async def update_admin_user(
    user_id: str,
    *,
    plan_tier: str | None = None,
    add_tokens: int | None = None,
    set_tokens_limit: int | None = None,
    subscription_days: int | None = None,
    auto_renew_enabled: bool | None = None,
) -> dict[str, Any] | None:
    assert db.pool is not None
    async with db.pool.connection() as conn:
        cur = await conn.execute("SELECT id FROM users WHERE id = %s;", (user_id,))
        if not await cur.fetchone():
            return None

        if plan_tier is not None and plan_tier in ("free", "spark", "pro_monthly", "studio_monthly"):
            if plan_tier in ("pro_monthly", "studio_monthly"):
                days = max(1, int(subscription_days or 30))
                await conn.execute(
                    """
                    UPDATE users
                    SET plan_tier = %s,
                        subscription_status = 'active',
                        subscription_expires_at = GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) + make_interval(days => %s)
                    WHERE id = %s;
                    """,
                    (plan_tier, days, user_id),
                )
            else:
                await conn.execute(
                    """
                    UPDATE users
                    SET plan_tier = %s,
                        subscription_status = 'none',
                        subscription_expires_at = NULL
                    WHERE id = %s;
                    """,
                    (plan_tier, user_id),
                )

        if add_tokens is not None and int(add_tokens) != 0:
            await conn.execute(
                "UPDATE users SET tokens_limit = GREATEST(0, tokens_limit + %s) WHERE id = %s;",
                (int(add_tokens), user_id),
            )

        if set_tokens_limit is not None:
            await conn.execute(
                "UPDATE users SET tokens_limit = GREATEST(0, %s) WHERE id = %s;",
                (int(set_tokens_limit), user_id),
            )

        if auto_renew_enabled is not None:
            await conn.execute(
                "UPDATE users SET auto_renew_enabled = %s WHERE id = %s;",
                (bool(auto_renew_enabled), user_id),
            )

    return await get_admin_user_detail(user_id)


async def delete_admin_user(user_id: str) -> bool:
    assert db.pool is not None
    async with db.pool.connection() as conn:
        await conn.execute("DELETE FROM goals WHERE user_id = %s;", (user_id,))
        await conn.execute("DELETE FROM memories WHERE user_id = %s;", (user_id,))
        await conn.execute("DELETE FROM activity_events WHERE user_id = %s;", (user_id,))
        cur = await conn.execute("DELETE FROM users WHERE id = %s;", (user_id,))
        return cur.rowcount > 0


async def list_admin_payments(
    *,
    status_filter: str = "all",
    limit: int = 100,
) -> dict[str, Any]:
    assert db.pool is not None
    limit = max(1, min(250, int(limit)))
    sf = status_filter.strip().lower()
    where_sql = ""
    params: list[Any] = []
    if sf in ("paid", "pending", "failed"):
        where_sql = "WHERE po.status = %s"
        params.append(sf)

    async with db.pool.connection() as conn:
        agg_cur = await conn.execute(
            """
            SELECT
                COUNT(*)::int AS total_orders,
                COUNT(*) FILTER (WHERE status = 'paid')::int AS paid_count,
                COUNT(*) FILTER (WHERE status = 'pending')::int AS pending_count,
                COUNT(*) FILTER (WHERE status = 'failed')::int AS failed_count,
                COALESCE(SUM(amount_gel) FILTER (WHERE status = 'paid'), 0)::float AS paid_gel,
                COALESCE(SUM(tokens_amount) FILTER (WHERE status = 'paid'), 0)::bigint AS paid_tokens,
                COUNT(*) FILTER (WHERE status = 'paid' AND is_auto_renewal = TRUE)::int AS auto_renewals
            FROM payment_orders;
            """
        )
        summary = dict(await agg_cur.fetchone() or {})

        cur = await conn.execute(
            f"""
            SELECT
                po.id, po.user_id, po.plan_id, po.tokens_amount, po.amount_gel, po.currency,
                po.provider, po.bog_order_id, po.save_card_mode, po.is_auto_renewal,
                po.status, po.created_at, po.paid_at,
                u.display_name, u.handle
            FROM payment_orders po
            LEFT JOIN users u ON u.id = po.user_id
            {where_sql}
            ORDER BY po.created_at DESC
            LIMIT %s;
            """,
            [*params, limit],
        )
        rows = await cur.fetchall()

    orders = [
        {
            "id": r["id"],
            "user_id": r["user_id"],
            "user_name": r.get("display_name") or "Deleted User",
            "user_handle": r.get("handle"),
            "plan_id": r["plan_id"],
            "tokens_amount": int(r["tokens_amount"]),
            "amount_gel": float(r["amount_gel"]),
            "currency": r["currency"],
            "provider": r["provider"],
            "bog_order_id": r["bog_order_id"],
            "save_card_mode": r["save_card_mode"],
            "is_auto_renewal": bool(r["is_auto_renewal"]),
            "status": r["status"],
            "created_at": r["created_at"].isoformat(),
            "paid_at": r["paid_at"].isoformat() if r["paid_at"] else None,
        }
        for r in rows
    ]
    return {"summary": summary, "orders": orders}


async def get_admin_live_activity(limit: int = 50) -> dict[str, Any]:
    assert db.pool is not None
    limit = max(1, min(100, int(limit)))
    async with db.pool.connection() as conn:
        t_cur = await conn.execute(
            """
            SELECT tl.id, tl.user_id, tl.operation, tl.prompt_tokens, tl.completion_tokens,
                   tl.total_tokens, tl.created_at, u.display_name, u.handle, u.plan_tier
            FROM token_ledger tl
            LEFT JOIN users u ON u.id = tl.user_id
            ORDER BY tl.created_at DESC
            LIMIT %s;
            """,
            (limit,),
        )
        t_rows = await t_cur.fetchall()

        a_cur = await conn.execute(
            """
            SELECT ae.id, ae.user_id, ae.goal_id, ae.message, ae.step_type, ae.created_at,
                   u.display_name, u.handle
            FROM activity_events ae
            LEFT JOIN users u ON u.id = ae.user_id
            ORDER BY ae.created_at DESC
            LIMIT %s;
            """,
            (min(limit, 40),),
        )
        a_rows = await a_cur.fetchall()

    return {
        "token_events": [
            {
                "id": r["id"],
                "user_id": r["user_id"],
                "user_name": r.get("display_name") or "Unknown",
                "user_handle": r.get("handle"),
                "plan_tier": r.get("plan_tier") or "free",
                "operation": r["operation"],
                "model": _classify_operation_model(str(r["operation"])),
                "prompt_tokens": int(r["prompt_tokens"]),
                "completion_tokens": int(r["completion_tokens"]),
                "total_tokens": int(r["total_tokens"]),
                "est_cost_usd": round(
                    _estimate_cost_usd(
                        _classify_operation_model(str(r["operation"])),
                        int(r["prompt_tokens"]),
                        int(r["completion_tokens"]),
                    ),
                    5,
                ),
                "created_at": r["created_at"].isoformat(),
            }
            for r in t_rows
        ],
        "agent_events": [
            {
                "id": r["id"],
                "user_id": r["user_id"],
                "user_name": r.get("display_name") or "Unknown",
                "user_handle": r.get("handle"),
                "goal_id": r["goal_id"],
                "message": r["message"],
                "step_type": r["step_type"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in a_rows
        ],
    }
