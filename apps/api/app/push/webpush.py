import asyncio
import base64
import json
import logging
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

from app.db.postgres import db
from app.events.bus import event_bus

logger = logging.getLogger("do-agentic.push")


def generate_vapid_keypair() -> tuple[str, str]:
    """Generate an RFC 8292 P-256 VAPID keypair (url-safe base64 public key, PKCS8 PEM private key)."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    pub_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    pub_b64 = base64.urlsafe_b64encode(pub_bytes).rstrip(b"=").decode("ascii")
    return pub_b64, private_pem


class PushService:
    def __init__(self) -> None:
        self.public_key: str = ""
        self.private_pem: str = ""
        self.subject: str = "mailto:alerts@toagentic.vercel.app"

    async def initialize(self) -> None:
        self.public_key, self.private_pem = await db.get_or_create_vapid_keys(generate_vapid_keypair)
        logger.info("Web Push VAPID ready (pub=%s...)", self.public_key[:16])

    def _send_one_sync(self, sub: dict[str, Any], payload_str: str) -> tuple[bool, int]:
        try:
            vapid_key = Vapid.from_pem(self.private_pem.encode("utf-8"))
            resp = webpush(
                subscription_info={
                    "endpoint": sub["endpoint"],
                    "keys": {
                        "p256dh": sub["p256dh"],
                        "auth": sub["auth"],
                    },
                },
                data=payload_str,
                vapid_private_key=vapid_key,
                vapid_claims={"sub": self.subject},
                ttl=3600,
                timeout=12,
            )
            status = getattr(resp, "status_code", 201)
            return True, int(status)
        except WebPushException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", 0) or 0
            logger.warning("WebPush failed (status=%s) for endpoint=%s: %s", status, str(sub["endpoint"])[:48], exc)
            return False, int(status)
        except Exception as exc:
            logger.warning("WebPush unexpected error: %s", exc)
            return False, 0

    async def send_to_user(
        self,
        user_id: str,
        *,
        title: str,
        body: str,
        url: str = "/?view=calendar",
        tag: str = "do-agentic",
        event_id: str | None = None,
        emit_sse: bool = True,
    ) -> tuple[int, int]:
        """
        Send a native Web Push notification to all subscribed phones/browsers for `user_id`.
        Also emits an SSE `calendar.reminder` event so active tabs display an instant in-app alert.
        Returns (sent_count, failed_count).
        """
        if emit_sse:
            await event_bus.publish(
                user_id,
                "calendar.reminder",
                {
                    "title": title,
                    "body": body,
                    "url": url,
                    "tag": tag,
                    "event_id": event_id,
                },
            )

        if not self.private_pem:
            return 0, 0

        subs = await db.list_push_subscriptions(user_id)
        if not subs:
            return 0, 0

        payload = json.dumps(
            {
                "title": title,
                "body": body,
                "url": url,
                "tag": tag,
                "event_id": event_id,
                "icon": "/icons/icon-192.png",
                "badge": "/icons/icon-192.png",
            },
            ensure_ascii=False,
        )

        sent = 0
        failed = 0
        for sub in subs:
            ok, status = await asyncio.to_thread(self._send_one_sync, sub, payload)
            if ok:
                sent += 1
            else:
                failed += 1
                if status in (404, 410):
                    await db.delete_push_subscription(sub["endpoint"])
        return sent, failed


push_service = PushService()
