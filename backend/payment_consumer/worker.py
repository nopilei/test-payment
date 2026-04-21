import asyncio
import logging

from faststream.rabbit import RabbitBroker
from faststream import FastStream

from backend.db.session import session_scope
from backend.services.gateway import PaymentGateway
from backend.services.payment import PaymentService
from backend.services.webhook import WebhookService
from backend.transport.broker import main_exchange, payments_new_queue, setup_topology
from backend.transport.schemas.payment import NewPaymentMessage

logger = logging.getLogger(__name__)


class PaymentConsumerWorker:
    """Consumes new payment messages from RabbitMQ and delegates processing to PaymentService."""

    def __init__(
        self,
        broker: RabbitBroker,
        gateway: PaymentGateway,
        webhook_sender: WebhookService,
    ) -> None:
        self._broker = broker
        self._gateway = gateway
        self._webhook_sender = webhook_sender
        self._app = FastStream(broker)

        self._broker.subscriber(payments_new_queue, exchange=main_exchange)(self._handle_message)

    async def run_loop(self):
        await self._app.run()

    async def _handle_message(self, message: NewPaymentMessage) -> None:
        """Handle a single payment message: create a scoped session and process the payment."""
        logger.info("Received payment: payment_id=%s", message.id)
        async with session_scope() as session:
            service = PaymentService(
                session=session,
                gateway=self._gateway,
                webhook_sender=self._webhook_sender,
                broker=self._broker,
            )
            await service.process_payment(message)

