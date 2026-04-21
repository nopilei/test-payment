import asyncio
import logging
import random
import uuid
from dataclasses import dataclass
from decimal import Decimal

from backend.config import settings
from backend.utils import ExponentialBackoff

logger = logging.getLogger(__name__)


class GatewayError(Exception):
    """Raised when the payment gateway fails after all retry attempts."""


@dataclass
class GatewayResponse:
    success: bool
    failure_reason: str | None = None


@dataclass
class GatewayRequest:
    id: uuid.UUID
    amount: Decimal


class PaymentGateway:
    """Stub payment gateway that emulates network latency and random failures."""

    def __init__(
        self,
        min_delay: float | None = None,
        max_delay: float | None = None,
        success_rate: float | None = None,
        max_attempts: int | None = None,
    ) -> None:
        self._min_delay = settings.payment_min_delay_sec if min_delay is None else min_delay
        self._max_delay = settings.payment_max_delay_sec if max_delay is None else max_delay
        self._success_rate = settings.payment_success_rate if success_rate is None else success_rate
        self._max_attempts = settings.gateway_max_attempts if max_attempts is None else max_attempts

    async def send(self, request: GatewayRequest) -> GatewayResponse:
        """Send a charge request to the gateway, retrying on failure with exponential backoff.

        Raises GatewayError if all attempts are exhausted.
        """
        for delay in ExponentialBackoff(retries=self._max_attempts, initial_delay=1):
            last_result = await self._send(request)
            if last_result.success:
                return last_result
            logger.warning(
                "Gateway attempt failed (payment_id=%s): %s — retrying in %.1fs",
                request.id, last_result.failure_reason, delay,
            )
            await asyncio.sleep(delay)

        raise GatewayError(f"Gateway unavailable after {self._max_attempts} attempts")

    async def _send(self, request: GatewayRequest) -> GatewayResponse:
        """Emulate a single gateway request with random latency and outcome."""
        delay = random.uniform(self._min_delay, self._max_delay)
        await asyncio.sleep(delay)
        if random.random() <= self._success_rate:
            return GatewayResponse(success=True)
        reason = random.choice(
            ["insufficient_funds", "card_declined", "gateway_timeout", "fraud_suspected"]
        )
        return GatewayResponse(success=False, failure_reason=reason)
