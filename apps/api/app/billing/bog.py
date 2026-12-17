import base64
import time
from typing import Any

import httpx

from app.config import get_settings

BOG_TOKEN_URL = "https://oauth2.bog.ge/auth/realms/bog/protocol/openid-connect/token"
BOG_ORDERS_URL = "https://api.bog.ge/payments/v1/ecommerce/orders"
BOG_RECEIPT_URL = "https://api.bog.ge/payments/v1/receipt"


class BogPaymentClient:
    """
    Real Bank of Georgia (BOG) Online Payments API v1 client.
    - OAuth2 Client Credentials (Basic auth -> Bearer access_token)
    - Order creation (`POST /payments/v1/ecommerce/orders`) in GEL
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
        key = str(status_block.get("key") or receipt.get("status") or "").lower()
        return key in ("completed", "paid", "succeeded", "approved")


bog_client = BogPaymentClient()
