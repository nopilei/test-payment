"""Webhook delivery with bounded exponential backoff retry."""

from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import get_settings
from app.logging import get_logger

log = get_logger("webhook")


class WebhookDeliveryError(RuntimeError):
    """Raised when the webhook endpoint can not be reached or returns 5xx."""


_RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


class WebhookSender:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        s = get_settings()
        self._client = client or httpx.AsyncClient(timeout=s.webhook_timeout_sec)
        self._max_attempts = s.webhook_max_attempts
        self._backoff_base = s.webhook_backoff_base_sec
        self._backoff_max = s.webhook_backoff_max_sec
        self._owns_client = client is None

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def send(self, url: str, payload: dict[str, Any]) -> None:
        """POST ``payload`` as JSON to ``url``. Retries on network errors and 5xx.

        Raises :class:`WebhookDeliveryError` when all attempts fail.
        """
        attempt_num = {"n": 0}

        async def _post() -> None:
            attempt_num["n"] += 1
            try:
                response = await self._client.post(url, json=payload)
            except httpx.HTTPError as exc:
                log.warning(
                    "webhook.attempt_failed",
                    url=url,
                    attempt=attempt_num["n"],
                    error=str(exc),
                )
                raise WebhookDeliveryError(str(exc)) from exc

            if response.status_code in _RETRYABLE_STATUS:
                log.warning(
                    "webhook.retryable_status",
                    url=url,
                    attempt=attempt_num["n"],
                    status=response.status_code,
                )
                raise WebhookDeliveryError(
                    f"retryable status {response.status_code}"
                )
            if response.status_code >= 400:
                log.error(
                    "webhook.non_retryable_status",
                    url=url,
                    attempt=attempt_num["n"],
                    status=response.status_code,
                )
                # Non-retryable 4xx: fail fast, don't retry.
                raise RuntimeError(
                    f"non-retryable status {response.status_code}"
                )

        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self._max_attempts),
                wait=wait_exponential(
                    multiplier=self._backoff_base, max=self._backoff_max
                ),
                retry=retry_if_exception_type(WebhookDeliveryError),
                reraise=True,
            ):
                with attempt:
                    await _post()
        except WebhookDeliveryError:
            raise
        except RetryError as exc:  # pragma: no cover - reraise=True used above
            raise WebhookDeliveryError(str(exc)) from exc
