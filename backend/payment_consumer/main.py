import asyncio
import logging

from backend.logging import configure_logging
from backend.payment_consumer.worker import PaymentConsumerWorker
from backend.services.gateway import PaymentGateway
from backend.services.webhook import WebhookService
from backend.transport.broker import create_broker

logger = logging.getLogger(__name__)


async def main() -> None:
    configure_logging()
    logger.info("Starting payment consumer")

    broker = create_broker()
    gateway = PaymentGateway()
    webhook_sender = WebhookService()

    worker = PaymentConsumerWorker(
        broker=broker,
        gateway=gateway,
        webhook_sender=webhook_sender,
    )
    await worker.run_loop()


if __name__ == "__main__":
    asyncio.run(main())
