import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from faststream.rabbit import RabbitBroker
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.constants import EVENT_TYPE_PAYMENT_CREATED, PaymentStatus
from backend.db.models.payment import Payment
from backend.db.repositories.outbox import OutboxRepository
from backend.db.repositories.payment import PaymentRepository
from backend.api.v1.schemas.payment import PaymentCreateRequest
from backend.services.gateway import PaymentGateway, GatewayRequest
from backend.services.webhook import WebhookPayload, WebhookService
from backend.transport.broker import dlx_exchange
from backend.transport.schemas.payment import NewPaymentMessage
from backend.transport.topology import TOPOLOGY

logger = logging.getLogger(__name__)


class PaymentNotFoundError(Exception):
    """Raised when a payment with the given ID does not exist."""


@dataclass
class CreatePaymentResult:
    """Result of a create_payment call."""

    payment: Payment
    created: bool


class PaymentService:
    """Orchestrates payment lifecycle: creation, processing, and status updates."""

    def __init__(
        self,
        session: AsyncSession,
        gateway: PaymentGateway,
        webhook_sender: WebhookService,
        broker: RabbitBroker,
    ) -> None:
        self._session = session
        self._payments_repo = PaymentRepository(session)
        self._outbox_repo = OutboxRepository(session)
        self._gateway = gateway
        self._webhook_sender = webhook_sender
        self._broker = broker

    async def create_payment(
        self,
        idempotency_key: str,
        request: PaymentCreateRequest,
    ) -> CreatePaymentResult:
        """Create a new payment and enqueue it via the outbox.

        Idempotent: returns the existing payment if the key is already known.
        """
        payment = await self._payments_repo.get_by_idempotency_key(idempotency_key)
        if payment is not None:
            return CreatePaymentResult(payment=payment, created=False)

        payment = Payment(
            id=uuid.uuid4(),
            idempotency_key=idempotency_key,
            amount=request.amount,
            currency=request.currency,
            description=request.description,
            status=PaymentStatus.PENDING,
            webhook_url=str(request.webhook_url) if request.webhook_url else None,
        )

        try:
            await self._payments_repo.add(payment)
            await self._outbox_repo.add(
                entity_id=payment.id,
                event_type=EVENT_TYPE_PAYMENT_CREATED,
                routing_key=TOPOLOGY.new_routing_key,
                payload=NewPaymentMessage(
                    id=str(payment.id),
                    idempotency_key=payment.idempotency_key,
                    amount=str(payment.amount),
                    currency=payment.currency.value,
                    webhook_url=payment.webhook_url,
                    created_at=datetime.now(tz=UTC),
                ).model_dump(mode="json"),
            )
            await self._session.commit()
        except IntegrityError:
            await self._session.rollback()
            payment = await self._payments_repo.get_by_idempotency_key(idempotency_key)
            if payment is None:
                raise
            return CreatePaymentResult(payment=payment, created=False)

        return CreatePaymentResult(payment=payment, created=True)

    async def get_payment(self, payment_id: uuid.UUID) -> Payment | None:
        """Return a payment by ID, or None if not found."""
        return await self._payments_repo.get_by_id(payment_id)

    # TODO: Move .process_payment and depedent methods to separate class, use that class instance as depedency here
    async def process_payment(self, message: NewPaymentMessage) -> None:
        """Process a payment message from the queue."""
        payment_id = uuid.UUID(message.id)

        payment = await self._payments_repo.get_by_id(payment_id)
        if payment is None:
            raise PaymentNotFoundError(f"Payment not found: {payment_id}")

        try:
            await self._send_request_to_gateway(payment_id, payment.amount)
        except Exception as exc:
            logger.warning("Error sending payment to gateway. %s", exc)
            await self._mark_payment_as_failed(message, payment_id, failure_reason=str(exc))
        else:
            await self._mark_payment_as_succeeded(message, payment_id)

        if payment.webhook_url:
            await self._send_webhook(payment_id, payment.webhook_url, self._build_webhook_payload(payment))

    async def _mark_payment_as_succeeded(self, message, payment_id):
        try:
            await self._payments_repo.mark_processed(
                payment_id,
                status=PaymentStatus.SUCCEEDED,
                processed_at=datetime.now(tz=UTC),
            )
            await self._session.commit()
        except Exception:
            logger.exception("Exception while updating payment")
            await self._send_to_dlq(message)

    async def _mark_payment_as_failed(self, message, payment_id, failure_reason: str):
        try:
            await self._payments_repo.mark_processed(
                payment_id,
                status=PaymentStatus.FAILED,
                processed_at=datetime.now(tz=UTC),
                failure_reason=failure_reason,
            )
            await self._session.commit()
        except Exception:
            logger.exception("Exception while updating payment")
        finally:
            await self._send_to_dlq(message)

    async def _send_to_dlq(self, message: NewPaymentMessage) -> None:
        """Publish a message directly to the dead-letter queue."""
        logger.warning("Sending payment to DLQ: payment_id=%s", message.id)
        try:
            await self._broker.publish(
                message,
                exchange=dlx_exchange,
                routing_key=TOPOLOGY.dlq_routing_key,
            )
        except Exception:
            logger.exception(f"Failed to send to dlq")

    async def _send_request_to_gateway(self, payment_id: uuid.UUID, amount: Decimal):
        logger.info("Sending request to gateway. payment_id=%s, amount=%s", payment_id, amount)
        try:
            await self._gateway.send(GatewayRequest(id=payment_id, amount=amount))
            logger.info("Request sent")
        except Exception:
            logger.error("Request failed")
            raise

    async def _send_webhook(
        self,
        payment_id: uuid.UUID,
        url: str,
        payload: WebhookPayload,
    ) -> None:
        try:
            await self._webhook_sender.send(url, payload.to_dict())
            logger.info("Webhook delivered: payment_id=%s url=%s", payment_id, url)
        except Exception as exc:
            logger.warning(
                "Webhook delivery failed: payment_id=%s url=%s error=%s",
                payment_id,
                url,
                exc,
            )

    @staticmethod
    def _build_webhook_payload(payment: Payment) -> WebhookPayload:
        return WebhookPayload(
            payment_id=str(payment.id),
            status=payment.status.value,
            amount=str(payment.amount),
            currency=payment.currency.value,
            description=payment.description,
            failure_reason=payment.failure_reason,
            processed_at=(
                payment.processed_at.isoformat() if payment.processed_at else None
            ),
        )
