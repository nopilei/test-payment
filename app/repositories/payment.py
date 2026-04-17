from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.payment import Payment, PaymentStatus


class PaymentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, payment_id: uuid.UUID) -> Payment | None:
        stmt = select(Payment).where(Payment.id == payment_id)
        res = await self._session.execute(stmt)
        return res.scalar_one_or_none()

    async def get_by_idempotency_key(self, key: str) -> Payment | None:
        stmt = select(Payment).where(Payment.idempotency_key == key)
        res = await self._session.execute(stmt)
        return res.scalar_one_or_none()

    async def add(self, payment: Payment) -> Payment:
        self._session.add(payment)
        await self._session.flush()
        return payment

    async def mark_processed(
        self,
        payment_id: uuid.UUID,
        *,
        status: PaymentStatus,
        processed_at: datetime,
        failure_reason: str | None = None,
    ) -> Payment | None:
        stmt = select(Payment).where(Payment.id == payment_id).with_for_update()
        res = await self._session.execute(stmt)
        payment = res.scalar_one_or_none()
        if payment is None:
            return None
        payment.status = status
        payment.processed_at = processed_at
        payment.failure_reason = failure_reason
        await self._session.flush()
        return payment
