from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.broker.topology import TOPOLOGY
from app.models.payment import Payment, PaymentStatus
from app.repositories.outbox import OutboxRepository
from app.repositories.payment import PaymentRepository
from app.schemas.payment import PaymentCreateRequest


@dataclass(frozen=True, slots=True)
class CreatePaymentResult:
    payment: Payment
    created: bool  # False => idempotency hit, returned existing payment


EVENT_TYPE_PAYMENT_CREATED = "payment.created"
AGGREGATE_TYPE_PAYMENT = "payment"


class PaymentService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._payments = PaymentRepository(session)
        self._outbox = OutboxRepository(session)

    async def create_payment(
        self,
        idempotency_key: str,
        request: PaymentCreateRequest,
    ) -> CreatePaymentResult:
        """Create a payment and enqueue the outbox event atomically.

        If a payment with the same ``idempotency_key`` already exists, the
        existing one is returned and no new event is produced.
        """
        existing = await self._payments.get_by_idempotency_key(idempotency_key)
        if existing is not None:
            return CreatePaymentResult(payment=existing, created=False)

        payment = Payment(
            id=uuid.uuid4(),
            idempotency_key=idempotency_key,
            amount=request.amount,
            currency=request.currency,
            description=request.description,
            payment_metadata=request.metadata,
            status=PaymentStatus.PENDING,
            webhook_url=str(request.webhook_url) if request.webhook_url else None,
        )

        try:
            await self._payments.add(payment)
            await self._outbox.add(
                aggregate_type=AGGREGATE_TYPE_PAYMENT,
                aggregate_id=payment.id,
                event_type=EVENT_TYPE_PAYMENT_CREATED,
                routing_key=TOPOLOGY.new_routing_key,
                payload={
                    "payment_id": str(payment.id),
                    "idempotency_key": payment.idempotency_key,
                    "amount": str(payment.amount),
                    "currency": payment.currency.value,
                    "webhook_url": payment.webhook_url,
                    "created_at": _iso(datetime.now(tz=UTC)),
                },
                headers={"event_type": EVENT_TYPE_PAYMENT_CREATED},
            )
            await self._session.commit()
        except IntegrityError:
            await self._session.rollback()
            # Concurrent insert with same idempotency_key; return the winner.
            winner = await self._payments.get_by_idempotency_key(idempotency_key)
            if winner is None:
                raise
            return CreatePaymentResult(payment=winner, created=False)

        return CreatePaymentResult(payment=payment, created=True)

    async def get_payment(self, payment_id: uuid.UUID) -> Payment | None:
        return await self._payments.get_by_id(payment_id)


def _iso(dt: datetime) -> str:
    return dt.isoformat()
