import asyncio
import logging
from typing import Any

import httpx
from pydantic import BaseModel

from backend.utils import ExponentialBackoff

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 3
_INITIAL_DELAY_SEC = 1.0


class WebhookPayload(BaseModel):
    payment_id: str
    status: str
    amount: str
    currency: str
    description: str | None
    failure_reason: str | None
    processed_at: str | None

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


class WebhookDeliveryError(Exception):
    """Raised when all webhook delivery attempts are exhausted."""


class WebhookService:
    """Delivers webhook notifications over HTTP with automatic retries."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client or httpx.AsyncClient(timeout=5.0)

    async def send(self, url: str, payload: dict[str, Any]) -> None:
        """POST payload as JSON to url.

        Retries up to _MAX_ATTEMPTS times with exponential backoff.
        Raises WebhookDeliveryError if all attempts fail (HTTP error or status >= 400).
        """
        last_error: Exception | None = None

        for delay in ExponentialBackoff(retries=_MAX_ATTEMPTS, initial_delay=_INITIAL_DELAY_SEC):
            try:
                response = await self._client.post(url, json=payload)
                if response.status_code >= 400:
                    raise WebhookDeliveryError(f"status {response.status_code}")
                return
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Webhook attempt failed (url=%s): %s — retrying in %.1fs",
                    url, exc, delay,
                )
                await asyncio.sleep(delay)

        raise WebhookDeliveryError(f"all {_MAX_ATTEMPTS} attempts failed") from last_error
