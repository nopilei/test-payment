from collections.abc import AsyncIterator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_sessionmaker
from app.services.payment_service import PaymentService


async def get_session() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


SessionDep = Depends(get_session)


def get_payment_service(session: AsyncSession = SessionDep) -> PaymentService:
    return PaymentService(session)


PaymentServiceDep = Depends(get_payment_service)
