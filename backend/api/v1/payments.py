import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, status

from backend.api.deps import PaymentServiceDep
from backend.api.security import require_api_key
from backend.api.v1.schemas.payment import (
    PaymentAcceptedResponse,
    PaymentCreateRequest,
    PaymentResponse,
)
from backend.services.payment import PaymentService

router = APIRouter(
    prefix="/payments",
    tags=["payments"],
    dependencies=[Depends(require_api_key)],
)


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=PaymentAcceptedResponse,
)
async def create_payment(
    request: PaymentCreateRequest,
    idempotency_key: str = Header(),
    service: PaymentService = PaymentServiceDep,
) -> PaymentAcceptedResponse:
    result = await service.create_payment(
        idempotency_key=idempotency_key, request=request
    )
    payment = result.payment
    return PaymentAcceptedResponse(
        payment_id=payment.id,
        status=payment.status,
        created_at=payment.created_at,
    )


@router.get(
    "/{payment_id}",
    response_model=PaymentResponse,
)
async def get_payment(
    payment_id: uuid.UUID,
    service: PaymentService = PaymentServiceDep,
) -> PaymentResponse:
    payment = await service.get_payment(payment_id)
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="payment_not_found"
        )
    return PaymentResponse.model_validate(payment)
