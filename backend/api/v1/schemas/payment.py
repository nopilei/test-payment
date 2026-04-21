import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from backend.constants import Currency, PaymentStatus


Amount = Annotated[
    Decimal,
    Field(gt=Decimal("0"), le=Decimal("999999999999.99"), max_digits=18, decimal_places=2),
]
Description = Annotated[str, StringConstraints(max_length=1024)]


class PaymentCreateRequest(BaseModel):
    amount: Amount
    currency: Currency
    description: Description = ""
    webhook_url: AnyHttpUrl


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    idempotency_key: str
    amount: Decimal
    currency: Currency
    description: str
    status: PaymentStatus
    webhook_url: str | None
    failure_reason: str | None
    created_at: datetime
    updated_at: datetime
    processed_at: datetime | None


class PaymentAcceptedResponse(BaseModel):
    payment_id: uuid.UUID
    status: PaymentStatus
    created_at: datetime


class ErrorResponse(BaseModel):
    detail: str
    code: str | None = None
