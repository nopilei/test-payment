from collections.abc import AsyncIterator

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import session_scope
from backend.services.gateway import PaymentGateway
from backend.services.payment import PaymentService
from backend.services.webhook import WebhookService


async def get_session() -> AsyncIterator[AsyncSession]:
    async with session_scope() as session:
        yield session


SessionDep = Depends(get_session)


def get_payment_service(
    request: Request,
    session: AsyncSession = SessionDep,
) -> PaymentService:
    return PaymentService(
        session=session,
        gateway=PaymentGateway(),
        webhook_sender=WebhookService(),
        broker=request.app.state.broker,
    )


PaymentServiceDep = Depends(get_payment_service)
