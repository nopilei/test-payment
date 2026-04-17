"""Outbox relay: polls outbox_events and publishes them to RabbitMQ.

Runs as a long-lived asyncio task inside the API process. It claims rows
with SELECT ... FOR UPDATE SKIP LOCKED in small batches so that multiple
replicas can safely run concurrently.
"""

import asyncio
import contextlib

from faststream.rabbit import RabbitBroker

from app.broker.broker import main_exchange
from app.broker.topology import TOPOLOGY
from app.config import get_settings
from app.db.session import get_sessionmaker
from app.logging import get_logger
from app.repositories.outbox import OutboxRepository

log = get_logger("outbox.relay")


class OutboxRelay:
    def __init__(self, broker: RabbitBroker) -> None:
        self._broker = broker
        s = get_settings()
        self._poll_interval = s.outbox_poll_interval_sec
        self._batch_size = s.outbox_batch_size
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        if self._task is not None:
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="outbox-relay")
        log.info("outbox.relay.started", poll_interval=self._poll_interval)

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        log.info("outbox.relay.stopped")

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                published = await self._tick()
            except Exception as exc:  # defensive: never let the task die silently
                log.exception("outbox.relay.tick_failed", error=str(exc))
                published = 0
            if published == 0:
                try:
                    await asyncio.wait_for(
                        self._stop.wait(), timeout=self._poll_interval
                    )
                except asyncio.TimeoutError:
                    pass

    async def _tick(self) -> int:
        sm = get_sessionmaker()
        async with sm() as session:
            repo = OutboxRepository(session)
            pending = await repo.fetch_pending(limit=self._batch_size)
            if not pending:
                await session.rollback()
                return 0

            published_ids: list = []
            failed: list[tuple] = []
            for event in pending:
                try:
                    await self._broker.publish(
                        message=event.payload,
                        exchange=main_exchange,
                        routing_key=event.routing_key,
                        headers={
                            **(event.headers or {}),
                            "event_id": str(event.id),
                            "event_type": event.event_type,
                            TOPOLOGY.attempt_header: 0,
                        },
                        message_id=str(event.id),
                        persist=True,
                    )
                    published_ids.append(event.id)
                except Exception as exc:
                    log.warning(
                        "outbox.relay.publish_failed",
                        event_id=str(event.id),
                        error=str(exc),
                    )
                    failed.append((event.id, str(exc)))

            for event_id in published_ids:
                await repo.mark_published(event_id)
            for event_id, err in failed:
                await repo.mark_failed(event_id, err)

            await session.commit()
            if published_ids:
                log.info(
                    "outbox.relay.published",
                    count=len(published_ids),
                    failed=len(failed),
                )
            return len(published_ids)
