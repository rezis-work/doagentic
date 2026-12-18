import hashlib
import json
import logging
import time
from collections import defaultdict
from typing import Any

from redis.asyncio import Redis

from app.config import get_settings

logger = logging.getLogger("do-agentic.ratelimit")


def sha3_key(data: bytes | str) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha3_256(raw).hexdigest()[:32]


class DistributedGuardAndCache:
    """
    Upstash Redis-backed (with seamless in-memory fallback) anti-hammer rate limiter
    + response cache for voice transcription, speaker voiceprints, and AI login decisions.

    Protects both cryptographic auth endpoints and OpenAI audio/LLM credits from flooding.
    """

    def __init__(self) -> None:
        self._redis: Redis | None = None
        # Local fallback stores (used only when REDIS_URL is unset/unreachable)
        self._mem_counters: dict[str, list[float]] = defaultdict(list)
        self._mem_lockouts: dict[str, tuple[int, float]] = {}  # ip -> (fail_streak, locked_until)
        self._mem_cache: dict[str, tuple[float, Any]] = {}

    async def start(self) -> None:
        settings = get_settings()
        if not settings.redis_url.strip():
            return
        try:
            self._redis = Redis.from_url(
                settings.redis_url.strip(),
                decode_responses=True,
                socket_connect_timeout=5,
                socket_timeout=5,
                socket_keepalive=True,
                health_check_interval=30,
                retry_on_timeout=True,
            )
            await self._redis.ping()
            logger.info("Voice auth distributed Redis rate-limiter & cache active")
        except Exception as exc:
            logger.warning("Redis guard init failed (%s) — falling back to in-memory guard", exc)
            self._redis = None

    async def stop(self) -> None:
        if self._redis is not None:
            try:
                await self._redis.aclose()
            except Exception:
                pass
            self._redis = None

    # ---------- Anti-Hammer Rate Limiting ----------

    async def _hit_window(self, key: str, limit: int, window_sec: int) -> tuple[bool, int]:
        """Returns (allowed, retry_after_seconds)."""
        if self._redis is not None:
            try:
                count = await self._redis.incr(key)
                if count == 1:
                    await self._redis.expire(key, window_sec)
                if count > limit:
                    ttl = await self._redis.ttl(key)
                    return False, max(1, int(ttl) if ttl and ttl > 0 else window_sec)
                return True, 0
            except Exception:
                pass

        now = time.time()
        cutoff = now - window_sec
        hits = [t for t in self._mem_counters[key] if t > cutoff]
        if len(hits) >= limit:
            self._mem_counters[key] = hits
            retry = max(1, int(hits[0] + window_sec - now) + 1)
            return False, retry
        hits.append(now)
        self._mem_counters[key] = hits
        return True, 0

    async def check_lockout(self, ip: str) -> tuple[bool, int]:
        """Check if IP is currently in exponential failure cooldown."""
        lock_key = f"rl:lock:{ip}"
        if self._redis is not None:
            try:
                ttl = await self._redis.ttl(lock_key)
                if ttl and ttl > 0:
                    return False, int(ttl)
                return True, 0
            except Exception:
                pass

        streak, until = self._mem_lockouts.get(ip, (0, 0.0))
        now = time.time()
        if until > now:
            return False, max(1, int(until - now) + 1)
        return True, 0

    async def record_auth_failure(self, ip: str) -> int:
        """
        Increment consecutive failed login streak for IP.
        After 5 consecutive failures, applies progressive lockout: 60s -> 180s -> 600s -> 1800s.
        """
        streak_key = f"rl:streak:{ip}"
        lock_key = f"rl:lock:{ip}"
        backoff_table = {5: 60, 6: 180, 7: 600}

        if self._redis is not None:
            try:
                streak = int(await self._redis.incr(streak_key))
                await self._redis.expire(streak_key, 3600)
                if streak >= 5:
                    lock_sec = backoff_table.get(streak, 1800)
                    await self._redis.set(lock_key, str(streak), ex=lock_sec)
                    return lock_sec
                return 0
            except Exception:
                pass

        streak, _ = self._mem_lockouts.get(ip, (0, 0.0))
        streak += 1
        if streak >= 5:
            lock_sec = backoff_table.get(streak, 1800)
            self._mem_lockouts[ip] = (streak, time.time() + lock_sec)
            return lock_sec
        self._mem_lockouts[ip] = (streak, 0.0)
        return 0

    async def record_auth_success(self, ip: str) -> None:
        streak_key = f"rl:streak:{ip}"
        lock_key = f"rl:lock:{ip}"
        if self._redis is not None:
            try:
                await self._redis.delete(streak_key, lock_key)
            except Exception:
                pass
        self._mem_lockouts.pop(ip, None)

    async def check_voice_auth(self, ip: str) -> tuple[bool, int]:
        """
        Strict anti-hammer guard for unauthenticated AI voice login:
        - Respects progressive failure lockout
        - Max 6 attempts / 60s per IP
        - Max 24 attempts / hour per IP
        """
        ok, retry = await self.check_lockout(ip)
        if not ok:
            return False, retry
        ok, retry = await self._hit_window(f"rl:vauth:1m:{ip}", limit=6, window_sec=60)
        if not ok:
            return False, retry
        ok, retry = await self._hit_window(f"rl:vauth:1h:{ip}", limit=24, window_sec=3600)
        if not ok:
            return False, retry
        return True, 0

    async def check_text_auth(self, ip: str) -> tuple[bool, int]:
        ok, retry = await self.check_lockout(ip)
        if not ok:
            return False, retry
        ok, retry = await self._hit_window(f"rl:tauth:1m:{ip}", limit=12, window_sec=60)
        if not ok:
            return False, retry
        return True, 0

    async def check_voice_awaken(self, ip: str) -> tuple[bool, int]:
        """Anti-hammer guard for voice account creation (max 5 / 10min, 12 / hour per IP)."""
        ok, retry = await self.check_lockout(ip)
        if not ok:
            return False, retry
        ok, retry = await self._hit_window(f"rl:vawaken:10m:{ip}", limit=5, window_sec=600)
        if not ok:
            return False, retry
        ok, retry = await self._hit_window(f"rl:vawaken:1h:{ip}", limit=12, window_sec=3600)
        if not ok:
            return False, retry
        return True, 0

    async def check_prompt_knock(self, ip: str, handle: str) -> tuple[bool, int]:
        ok, retry = await self.check_lockout(ip)
        if not ok:
            return False, retry
        ok, retry = await self._hit_window(f"rl:pknock:ip:{ip}", limit=10, window_sec=60)
        if not ok:
            return False, retry
        ok, retry = await self._hit_window(f"rl:pknock:h:{handle}", limit=10, window_sec=60)
        if not ok:
            return False, retry
        return True, 0

    async def check_prompt_verify(self, ip: str, handle: str) -> tuple[bool, int]:
        ok, retry = await self.check_lockout(ip)
        if not ok:
            return False, retry
        ok, retry = await self._hit_window(f"rl:pver:ip:{ip}", limit=8, window_sec=60)
        if not ok:
            return False, retry
        ok, retry = await self._hit_window(f"rl:pver:h:{handle}", limit=8, window_sec=60)
        if not ok:
            return False, retry
        return True, 0

    async def cache_delete(self, key: str) -> None:
        if self._redis is not None:
            try:
                await self._redis.delete(key)
            except Exception:
                pass
        self._mem_cache.pop(key, None)

    async def check_voice_transcribe(self, user_id: str, ip: str) -> tuple[bool, int]:
        ok, retry = await self._hit_window(f"rl:vtx:u:{user_id}", limit=20, window_sec=60)
        if not ok:
            return False, retry
        ok, retry = await self._hit_window(f"rl:vtx:ip:{ip}", limit=30, window_sec=60)
        if not ok:
            return False, retry
        return True, 0

    # ---------- Multi-Layer Cache (Audio Transcription + Code Extraction) ----------

    async def cache_get(self, key: str) -> Any | None:
        if self._redis is not None:
            try:
                raw = await self._redis.get(key)
                if raw is not None:
                    return json.loads(raw)
            except Exception:
                pass

        item = self._mem_cache.get(key)
        if item is None:
            return None
        exp, val = item
        if exp < time.time():
            self._mem_cache.pop(key, None)
            return None
        return val

    async def cache_set(self, key: str, value: Any, ttl_sec: int = 600) -> None:
        if self._redis is not None:
            try:
                await self._redis.set(key, json.dumps(value, ensure_ascii=False), ex=ttl_sec)
                return
            except Exception:
                pass

        # Prune occasionally if memory fallback grows
        if len(self._mem_cache) > 512:
            now = time.time()
            self._mem_cache = {k: v for k, v in self._mem_cache.items() if v[0] > now}
        self._mem_cache[key] = (time.time() + ttl_sec, value)

    async def get_json(self, key: str) -> Any | None:
        return await self.cache_get(key)

    async def set_json(self, key: str, value: Any, ttl_seconds: int = 600) -> None:
        await self.cache_set(key, value, ttl_sec=ttl_seconds)

    async def delete_key(self, key: str) -> None:
        await self.cache_delete(key)


guard_cache = DistributedGuardAndCache()
