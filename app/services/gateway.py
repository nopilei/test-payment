import asyncio
import random
from dataclasses import dataclass

from app.config import get_settings


@dataclass(frozen=True, slots=True)
class GatewayResult:
    success: bool
    failure_reason: str | None = None


class PaymentGateway:
    """Toy gateway: sleeps and flips a biased coin."""

    def __init__(
        self,
        min_delay: float | None = None,
        max_delay: float | None = None,
        success_rate: float | None = None,
    ) -> None:
        s = get_settings()
        self._min_delay = s.payment_min_delay_sec if min_delay is None else min_delay
        self._max_delay = s.payment_max_delay_sec if max_delay is None else max_delay
        self._success_rate = (
            s.payment_success_rate if success_rate is None else success_rate
        )

    async def charge(self) -> GatewayResult:
        delay = random.uniform(self._min_delay, self._max_delay)
        await asyncio.sleep(delay)
        if random.random() < self._success_rate:
            return GatewayResult(success=True)
        reason = random.choice(
            [
                "insufficient_funds",
                "card_declined",
                "gateway_timeout",
                "fraud_suspected",
            ]
        )
        return GatewayResult(success=False, failure_reason=reason)
