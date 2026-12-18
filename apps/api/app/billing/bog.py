import base64
import logging
import time
import uuid
from typing import Any, Literal

import httpx

from app.config import get_settings

logger = logging.getLogger("do-agentic.bog")

BOG_TOKEN_URL = "https://oauth2.bog.ge/auth/realms/bog/protocol/openid-connect/token"
BOG_ORDERS_URL = "https://api.bog.ge/payments/v1/ecommerce/orders"
BOG_ORDER_SAVE_BASE = "https://api.bog.ge/payments/v1/orders"
BOG_CHARGES_CARD_BASE = "https://api.bog.ge/payments/v1/charges/card"
BOG_RECEIPT_URL = "https://api.bog.ge/payments/v1/receipt"


class BogPaymentClient:
    """
    Real Bank of Georgia (BOG) Online Payments API v1 client.
    - OAuth2 Client Credentials (Basic auth -> Bearer access_token)
    - Order creation (`POST /payments/v1/ecommerce/orders`) in GEL
    - Save card for recurring subscriptions (`PUT /payments/v1/orders/{order_id}/subscriptions`)
    - Save card for 1-click variable payments (`PUT /payments/v1/orders/{order_id}/cards`)
    - Automatic subscription charge (`POST /payments/v1/ecommerce/orders/{parent_order_id}/subscribe`)
    - Saved card charge (`POST /payments/v1/ecommerce/orders/{parent_order_id}`)
    - Delete saved card (`DELETE /payments/v1/charges/card/{order_id}`)
    - Receipt verification (`GET /payments/v1/receipt/{order_id}`)
    """

    def __init__(self) -> None:
        self._cached_token: str = ""
        self._token_expires_at: float = 0.0

    async def get_access_token(self) -> str:
        now = time.monotonic()
        if self._cached_token and now < self._token_expires_at - 30:
            return self._cached_token

        settings = get_settings()
        raw_creds = f"{settings.bog_client_id.strip()}:{settings.bog_client_secret.strip()}".encode("utf-8")
        basic = base64.b64encode(raw_creds).decode("ascii")

        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.post(
                BOG_TOKEN_URL,
                headers={
                    "Authorization": f"Basic {basic}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                data={"grant_type": "client_credentials"},
            )
            res.raise_for_status()
            data = res.json()

        self._cached_token = str(data["access_token"])
        expires_in = float(data.get("expires_in", 300))
        self._token_expires_at = now + expires_in
        return self._cached_token

    async def create_order(
        self,
        *,
        external_order_id: str,
        amount_gel: float,
        product_id: str,
        product_title: str,
        callback_url: str,
        success_url: str,
        fail_url: str,
        lang: str = "en",
    ) -> tuple[str, str]:
        token = await self.get_access_token()
        payload = {
            "callback_url": callback_url,
            "external_order_id": external_order_id,
            "purchase_units": {
                "currency": "GEL",
                "total_amount": round(float(amount_gel), 2),
                "basket": [
                    {
                        "product_id": product_id,
                        "description": product_title,
                        "quantity": 1,
                        "unit_price": round(float(amount_gel), 2),
                    }
                ],
            },
            "redirect_urls": {
                "success": success_url,
                "fail": fail_url,
            },
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.post(
                BOG_ORDERS_URL,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "Accept-Language": "ka" if lang == "ka" else "en",
                },
                json=payload,
            )
            res.raise_for_status()
            data = res.json()

        bog_order_id = str(data["id"])
        redirect_href = str(data["_links"]["redirect"]["href"])
        return bog_order_id, redirect_href

    async def save_card_for_order(
        self,
        bog_order_id: str,
        *,
        mode: Literal["subscription", "card"] = "subscription",
    ) -> bool:
        """
        Arm card saving on a freshly created BOG order BEFORE redirecting the user.
        - mode='subscription': PUT /payments/v1/orders/{order_id}/subscriptions (automatic recurring charges)
        - mode='card': PUT /payments/v1/orders/{order_id}/cards (1-click variable-amount saved card)
        Gracefully returns False if the merchant account does not yet have card-saving enabled on BOG.
        """
        token = await self.get_access_token()
        suffix = "subscriptions" if mode == "subscription" else "cards"
        url = f"{BOG_ORDER_SAVE_BASE}/{bog_order_id}/{suffix}"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                res = await client.put(
                    url,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Idempotency-Key": str(uuid.uuid4()),
                    },
                )
            if 200 <= res.status_code < 300:
                logger.info("BOG save_card (%s) armed on order %s", mode, bog_order_id)
                return True
            logger.warning(
                "BOG save_card (%s) rejected (%s) for order %s: %s",
                mode,
                res.status_code,
                bog_order_id,
                res.text[:240],
            )
            return False
        except Exception:
            logger.warning("BOG save_card (%s) request failed for order %s", mode, bog_order_id, exc_info=True)
            return False

    async def charge_saved_subscription(
        self,
        parent_order_id: str,
        *,
        external_order_id: str,
        callback_url: str,
    ) -> tuple[str, dict[str, Any]]:
        """
        Server-to-server automatic charge on a saved subscription card (ZERO redirect, ZERO user action).
        POST /payments/v1/ecommerce/orders/{parent_order_id}/subscribe
        """
        token = await self.get_access_token()
        url = f"{BOG_ORDERS_URL}/{parent_order_id}/subscribe"
        payload = {
            "callback_url": callback_url,
            "external_order_id": external_order_id,
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "Idempotency-Key": str(uuid.uuid4()),
                },
                json=payload,
            )
            res.raise_for_status()
            data = res.json()
        new_bog_order_id = str(data.get("id") or data.get("order_id") or "")
        return new_bog_order_id, data

    async def charge_saved_card(
        self,
        parent_order_id: str,
        *,
        external_order_id: str,
        amount_gel: float,
        product_id: str,
        product_title: str,
        callback_url: str,
        success_url: str,
        fail_url: str,
        lang: str = "en",
    ) -> tuple[str, str | None, dict[str, Any]]:
        """
        Charge a previously saved card for a variable amount (e.g. 1-click top-up or plan change).
        POST /payments/v1/ecommerce/orders/{parent_order_id}
        """
        token = await self.get_access_token()
        url = f"{BOG_ORDERS_URL}/{parent_order_id}"
        payload = {
            "callback_url": callback_url,
            "external_order_id": external_order_id,
            "purchase_units": {
                "currency": "GEL",
                "total_amount": round(float(amount_gel), 2),
                "basket": [
                    {
                        "product_id": product_id,
                        "description": product_title,
                        "quantity": 1,
                        "unit_price": round(float(amount_gel), 2),
                    }
                ],
            },
            "redirect_urls": {
                "success": success_url,
                "fail": fail_url,
            },
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "Accept-Language": "ka" if lang == "ka" else "en",
                    "Idempotency-Key": str(uuid.uuid4()),
                },
                json=payload,
            )
            res.raise_for_status()
            data = res.json()
        new_bog_order_id = str(data.get("id") or data.get("order_id") or "")
        redirect_href = None
        links = data.get("_links")
        if isinstance(links, dict):
            red = links.get("redirect")
            if isinstance(red, dict) and red.get("href"):
                redirect_href = str(red["href"])
        return new_bog_order_id, redirect_href, data

    async def delete_saved_card(self, parent_order_id: str) -> bool:
        """
        Revoke/delete a saved card on BOG's vault.
        DELETE /payments/v1/charges/card/{order_id}
        """
        token = await self.get_access_token()
        url = f"{BOG_CHARGES_CARD_BASE}/{parent_order_id}"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                res = await client.delete(
                    url,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Idempotency-Key": str(uuid.uuid4()),
                    },
                )
            if 200 <= res.status_code < 300:
                logger.info("BOG saved card deleted for parent order %s", parent_order_id)
                return True
            logger.warning(
                "BOG delete_saved_card returned %s for %s: %s",
                res.status_code,
                parent_order_id,
                res.text[:200],
            )
            return False
        except Exception:
            logger.warning("BOG delete_saved_card failed for %s", parent_order_id, exc_info=True)
            return False

    async def get_order_receipt(self, bog_order_id: str) -> dict[str, Any]:
        token = await self.get_access_token()
        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.get(
                f"{BOG_RECEIPT_URL}/{bog_order_id}",
                headers={"Authorization": f"Bearer {token}"},
            )
            res.raise_for_status()
            return res.json()

    @staticmethod
    def is_receipt_paid(receipt: dict[str, Any]) -> bool:
        status_block = receipt.get("order_status") or {}
        if isinstance(status_block, dict):
            key = str(status_block.get("key") or receipt.get("status") or "").lower()
        else:
            key = str(receipt.get("status") or "").lower()
        return key in ("completed", "paid", "succeeded", "approved")

    @staticmethod
    def extract_card_details(receipt: dict[str, Any] | None) -> tuple[str, str, str | None]:
        """
        Safely extract masked card brand, last-4 mask, and expiry from a BOG receipt/callback payload.
        Never touches or stores a raw card number.
        Returns (brand, mask, expiry).
        """
        if not isinstance(receipt, dict):
            return "BOG Card", "••••", None

        detail = receipt.get("payment_detail")
        if not isinstance(detail, dict):
            body = receipt.get("body")
            if isinstance(body, dict) and isinstance(body.get("payment_detail"), dict):
                detail = body["payment_detail"]
            else:
                detail = {}

        raw_brand = str(
            detail.get("card_type")
            or detail.get("transfer_method", {}).get("value")
            if isinstance(detail.get("transfer_method"), dict)
            else detail.get("card_type") or ""
        ).strip()
        brand_low = raw_brand.lower()
        if "visa" in brand_low:
            brand = "Visa"
        elif "master" in brand_low or "mc" == brand_low:
            brand = "Mastercard"
        elif "amex" in brand_low or "american" in brand_low:
            brand = "Amex"
        elif raw_brand:
            brand = raw_brand[:24]
        else:
            brand = "BOG Card"

        raw_pan = str(
            detail.get("payer_identifier")
            or detail.get("masked_pan")
            or detail.get("card_mask")
            or ""
        ).strip()
        digits = "".join(ch for ch in raw_pan if ch.isdigit())
        last4 = digits[-4:] if len(digits) >= 4 else ""
        mask = f"•••• {last4}" if last4 else "••••"

        raw_exp = str(detail.get("card_expiry_date") or detail.get("expiry_date") or "").strip()
        expiry = raw_exp[:10] if raw_exp else None
        return brand, mask, expiry


bog_client = BogPaymentClient()
