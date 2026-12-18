import asyncio
import json
import logging
from collections import defaultdict
from typing import Any, AsyncGenerator

import redis.asyncio as aioredis

from app.config import get_settings

logger = logging.getLogger("do-agentic.events")


class EventBus:
    """
    Per-user pub/sub hub streaming live agent state transitions via SSE.
    Uses Redis Pub/Sub (Upstash Redis on Fly.io) when REDIS_URL is configured
    so SSE broadcasts scale across multiple workers, with automatic in-memory fallback locally.
    """

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[tuple[str, str]]]] = defaultdict(set)
        self._redis: aioredis.Redis | None = None
        self._pubsub_redis: aioredis.Redis | None = None
        self._redis_url: str = ""
        self._listener_task: asyncio.Task[Any] | None = None
        self.redis_connected: bool = False

    async def start(self) -> None:
        url = get_settings().redis_url.strip()
        if not url:
            return
        self._redis_url = url
        try:
            self._redis = aioredis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=5.0,
                socket_timeout=5.0,
                socket_keepalive=True,
                health_check_interval=30,
                retry_on_timeout=True,
            )
            await self._redis.ping()
            self._pubsub_redis = aioredis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=5.0,
                socket_timeout=None,
                socket_keepalive=True,
                health_check_interval=30,
            )
            self.redis_connected = True
            self._listener_task = asyncio.create_task(self._redis_listener())
            logger.info("Connected to Redis for distributed SSE & rate limiting")
        except Exception as exc:
            logger.warning("Redis unavailable (%s) — falling back to in-memory EventBus", exc)
            self._redis = None
            self._pubsub_redis = None
            self.redis_connected = False

    async def stop(self) -> None:
        if self._listener_task:
            self._listener_task.cancel()
            self._listener_task = None
        for client in (self._pubsub_redis, self._redis):
            if client:
                try:
                    await client.aclose()
                except Exception:
                    pass
        self._pubsub_redis = None
        self._redis = None
        self.redis_connected = False

    async def _redis_listener(self) -> None:
        backoff = 1.0
        while True:
            if not self._pubsub_redis:
                return
            pubsub = self._pubsub_redis.pubsub()
            try:
                await pubsub.psubscribe("do_agentic:user:*")
                backoff = 1.0
                async for msg in pubsub.listen():
                    if msg.get("type") != "pmessage":
                        continue
                    channel = str(msg.get("channel", ""))
                    user_id = channel.removeprefix("do_agentic:user:")
                    raw_data = msg.get("data")
                    if not isinstance(raw_data, str):
                        continue
                    try:
                        envelope = json.loads(raw_data)
                        event_type = str(envelope["event"])
                        encoded = json.dumps(envelope["payload"], default=str)
                        self._deliver_local(user_id, event_type, encoded)
                    except Exception:
                        continue
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning("Redis pubsub listener disconnected (%s) — reconnecting in %.1fs", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2.0, 15.0)
            finally:
                try:
                    await pubsub.close()
                except Exception:
                    pass

    def _deliver_local(self, user_id: str, event_type: str, encoded: str) -> None:
        queues = self._subscribers.get(user_id)
        if not queues:
            return
        dead: list[asyncio.Queue[tuple[str, str]]] = []
        for queue in list(queues):
            try:
                queue.put_nowait((event_type, encoded))
            except asyncio.QueueFull:
                dead.append(queue)
        for q in dead:
            queues.discard(q)

    async def publish(self, user_id: str, event_type: str, payload: dict[str, Any]) -> None:
        if self._redis and self.redis_connected:
            try:
                envelope = json.dumps({"event": event_type, "payload": payload}, default=str)
                await self._redis.publish(f"do_agentic:user:{user_id}", envelope)
                return
            except Exception:
                pass
        encoded = json.dumps(payload, default=str)
        self._deliver_local(user_id, event_type, encoded)

    async def allow_rate_limit(self, key: str, max_requests: int = 15, window_seconds: int = 60) -> bool | None:
        """Distributed Redis rate limit helper; returns None if Redis is unavailable."""
        if not (self._redis and self.redis_connected):
            return None
        try:
            rkey = f"do_agentic:rl:{key}"
            count = await self._redis.incr(rkey)
            if count == 1:
                await self._redis.expire(rkey, window_seconds)
            return count <= max_requests
        except Exception:
            return None

    async def subscribe(self, user_id: str) -> AsyncGenerator[dict[str, str], None]:
        queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue(maxsize=256)
        self._subscribers[user_id].add(queue)
        try:
            yield {"event": "connected", "data": json.dumps({"ok": True})}
            while True:
                try:
                    event_type, encoded = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield {"event": event_type, "data": encoded}
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": "{}"}
        finally:
            self._subscribers[user_id].discard(queue)
            if not self._subscribers[user_id]:
                self._subscribers.pop(user_id, None)


event_bus = EventBus()
