"""Payment processing consumer.

One handler performs the full work:
    1. Read message from ``payments.new``.
    2. Emulate the external gateway (2-5s, 90% success).
    3. Update payment status in DB.
    4. Deliver webhook with bounded-retry exponential backoff.

Any unhandled error increments an ``x-attempt`` counter in the message
headers and the message is republished. After ``CONSUMER_MAX_ATTEMPTS``
it is routed to the DLQ.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from faststream.rabbit import RabbitBroker, RabbitMessage

from app.broker.broker import (
    dlx_exchange,
    main_exchange,
    payments_dlq_queue,
    payments_new_queue,
)
from app.broker.topology import TOPOLOGY
from app.config import get_settings
from app.db.session import session_scope
from app.logging import get_logger
from app.models.payment import PaymentStatus
from app.repositories.payment import PaymentRepository
from app.services.gateway import PaymentGateway
from app.services.webhook import WebhookDeliveryError, WebhookSender

log = get_logger("consumer")


def register_handlers(broker: RabbitBroker) -> None:
    """Attach subscribers for the main queue and the DLQ."""

    settings = get_settings()
    gateway = PaymentGateway()

    @broker.subscriber(payments_new_queue, main_exchange, retry=False)
    async def handle_payment_new(body: dict[str, Any], msg: RabbitMessage) -> None:
        payload = body if isinstance(body, dict) else _decode_json(msg)
        attempt = _read_attempt(msg) + 1
        event_id = (msg.headers or {}).get("event_id")
        payment_id_raw = payload.get("payment_id")
        log.info(
            "consumer.message.received",
            event_id=event_id,
            payment_id=payment_id_raw,
            attempt=attempt,
        )

        try:
            payment_id = uuid.UUID(str(payment_id_raw))
        except (TypeError, ValueError):
            log.error(
                "consumer.invalid_payload",
                payload=payload,
                event_id=event_id,
            )
            # Malformed payload: send straight to DLQ, no retry.
            await _send_to_dlq(broker, payload, msg, reason="invalid_payload")
            return

        try:
            await _process_payment(payment_id, payload, gateway)
        except Exception as exc:
            log.exception(
                "consumer.processing_failed",
                payment_id=str(payment_id),
                attempt=attempt,
                error=str(exc),
            )
            if attempt >= settings.consumer_max_attempts:
                log.error(
                    "consumer.attempts_exhausted",
                    payment_id=str(payment_id),
                    attempts=attempt,
                )
                await _send_to_dlq(
                    broker,
                    payload,
                    msg,
                    reason=f"max_attempts: {exc}",
                )
                return
            await _requeue(broker, payload, msg, attempt=attempt)

    @broker.subscriber(payments_dlq_queue, dlx_exchange, retry=False)
    async def handle_dlq(body: dict[str, Any], msg: RabbitMessage) -> None:
        """Observability-only subscriber for the DLQ.

        Messages remain visible via RabbitMQ management UI; we only log them
        so operators can see dead letters in the consumer logs too.
        """
        payload = body if isinstance(body, dict) else _decode_json(msg)
        log.error(
            "consumer.dead_letter",
            event_id=(msg.headers or {}).get("event_id"),
            reason=(msg.headers or {}).get("x-dead-reason"),
            payload=payload,
        )

    # Subscribers are retained by the broker internally; binding is complete.
    del handle_payment_new, handle_dlq


async def _process_payment(
    payment_id: uuid.UUID,
    payload: dict[str, Any],
    gateway: PaymentGateway,
) -> None:
    """Process a payment. Idempotent: if the payment is already in a final
    state we only retry webhook delivery instead of charging the gateway
    again.
    """
    async with session_scope() as session:
        repo = PaymentRepository(session)
        existing = await repo.get_by_id(payment_id)
        if existing is None:
            log.error("consumer.payment_not_found", payment_id=str(payment_id))
            return
        already_processed = existing.status != PaymentStatus.PENDING
        webhook_url = existing.webhook_url
        webhook_payload: dict[str, Any] | None = None

        if already_processed:
            log.info(
                "consumer.already_processed_retrying_webhook",
                payment_id=str(payment_id),
                status=existing.status.value,
            )
            webhook_payload = {
                "payment_id": str(existing.id),
                "status": existing.status.value,
                "amount": str(existing.amount),
                "currency": existing.currency.value,
                "description": existing.description,
                "metadata": existing.payment_metadata,
                "failure_reason": existing.failure_reason,
                "processed_at": (
                    existing.processed_at.isoformat()
                    if existing.processed_at
                    else None
                ),
            }

    if not already_processed:
        result = await gateway.charge()
        new_status = (
            PaymentStatus.SUCCEEDED if result.success else PaymentStatus.FAILED
        )
        processed_at = datetime.now(tz=UTC)

        async with session_scope() as session:
            repo = PaymentRepository(session)
            updated = await repo.mark_processed(
                payment_id,
                status=new_status,
                processed_at=processed_at,
                failure_reason=result.failure_reason,
            )
            if updated is None:
                log.error(
                    "consumer.payment_not_found", payment_id=str(payment_id)
                )
                return
            webhook_url = updated.webhook_url
            webhook_payload = {
                "payment_id": str(updated.id),
                "status": updated.status.value,
                "amount": str(updated.amount),
                "currency": updated.currency.value,
                "description": updated.description,
                "metadata": updated.payment_metadata,
                "failure_reason": updated.failure_reason,
                "processed_at": processed_at.isoformat(),
            }

        log.info(
            "consumer.payment_updated",
            payment_id=str(payment_id),
            status=new_status.value,
            failure_reason=result.failure_reason,
        )

    if not webhook_url or webhook_payload is None:
        return

    sender = WebhookSender()
    try:
        await sender.send(webhook_url, webhook_payload)
        log.info(
            "consumer.webhook_delivered",
            payment_id=str(payment_id),
            url=webhook_url,
        )
    except WebhookDeliveryError as exc:
        log.warning(
            "consumer.webhook_failed",
            payment_id=str(payment_id),
            url=webhook_url,
            error=str(exc),
        )
        raise
    finally:
        await sender.aclose()


def _decode_json(msg: RabbitMessage) -> dict[str, Any]:
    """Decode the message body as JSON regardless of FastStream decoding."""
    body = msg.body
    if isinstance(body, (bytes, bytearray)):
        try:
            decoded = json.loads(body)
        except json.JSONDecodeError:
            return {}
    elif isinstance(body, str):
        try:
            decoded = json.loads(body)
        except json.JSONDecodeError:
            return {}
    elif isinstance(body, dict):
        decoded = body
    else:
        decoded = {}
    return decoded if isinstance(decoded, dict) else {}


def _read_attempt(msg: RabbitMessage) -> int:
    headers = msg.headers or {}
    raw = headers.get(TOPOLOGY.attempt_header, 0)
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


async def _requeue(
    broker: RabbitBroker,
    payload: dict[str, Any],
    msg: RabbitMessage,
    *,
    attempt: int,
) -> None:
    """Republish the message with an incremented attempt counter.

    We re-publish instead of ``nack(requeue=True)`` so the RabbitMQ DLX is
    only used for terminal poison messages, and so our ``x-attempt`` header
    survives redelivery.
    """
    headers = dict(msg.headers or {})
    headers[TOPOLOGY.attempt_header] = attempt
    await broker.publish(
        message=payload,
        exchange=main_exchange,
        routing_key=TOPOLOGY.new_routing_key,
        headers=headers,
        message_id=str(headers.get("event_id", "")) or None,
        persist=True,
    )
    log.info(
        "consumer.requeued",
        attempt=attempt,
        event_id=headers.get("event_id"),
    )


async def _send_to_dlq(
    broker: RabbitBroker,
    payload: dict[str, Any],
    msg: RabbitMessage,
    *,
    reason: str,
) -> None:
    """Explicitly route a message to the DLQ (via the DLX)."""
    headers = dict(msg.headers or {})
    headers["x-dead-reason"] = reason
    await broker.publish(
        message=payload,
        exchange=dlx_exchange,
        routing_key=TOPOLOGY.dlq_routing_key,
        headers=headers,
        message_id=str(headers.get("event_id", "")) or None,
        persist=True,
    )
