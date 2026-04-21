import asyncio
import logging

from backend.config import settings
from backend.services.outbox import OutboxService

logger = logging.getLogger(__name__)


class OutboxProducerWorker:
    """Polls the outbox table and publishes pending events to RabbitMQ."""

    def __init__(self, service: OutboxService) -> None:
        self._outbox_service = service
        self._poll_interval = settings.outbox_poll_interval_sec

    async def run(self) -> None:
        """Start the polling loop. Runs until the task is cancelled."""
        logger.info("[OutboxWorker] starting sending outbox events to broker")
        await self._loop()

    async def _loop(self) -> None:
        while True:
            try:
                await self._outbox_service.send_batch()
            except Exception:
                logger.exception("Outbox send_batch failed")
            await asyncio.sleep(self._poll_interval)
