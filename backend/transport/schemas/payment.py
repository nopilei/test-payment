import datetime

from pydantic import BaseModel


class NewPaymentMessage(BaseModel):
    id: str
    idempotency_key: str
    amount: str
    currency: str
    webhook_url: str
    created_at: datetime.datetime
