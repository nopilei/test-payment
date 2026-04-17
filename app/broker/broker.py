from faststream.rabbit import (
    ExchangeType,
    RabbitBroker,
    RabbitExchange,
    RabbitQueue,
)

from app.broker.topology import TOPOLOGY
from app.config import get_settings

settings = get_settings()

main_exchange = RabbitExchange(
    TOPOLOGY.main_exchange,
    type=ExchangeType.DIRECT,
    durable=True,
)

dlx_exchange = RabbitExchange(
    TOPOLOGY.dlx_exchange,
    type=ExchangeType.DIRECT,
    durable=True,
)

# Main work queue. Messages rejected (nack, no-requeue) flow to the DLX
# which routes them to the DLQ.
payments_new_queue = RabbitQueue(
    TOPOLOGY.new_queue,
    durable=True,
    routing_key=TOPOLOGY.new_routing_key,
    arguments={
        "x-dead-letter-exchange": TOPOLOGY.dlx_exchange,
        "x-dead-letter-routing-key": TOPOLOGY.dlq_routing_key,
    },
)

# Terminal DLQ for poisonous messages.
payments_dlq_queue = RabbitQueue(
    TOPOLOGY.dlq_queue,
    durable=True,
    routing_key=TOPOLOGY.dlq_routing_key,
)


def build_broker() -> RabbitBroker:
    """Create a configured RabbitBroker.

    Exchanges, queues and bindings are declared automatically by FastStream
    when subscribers and publishers using these objects are attached.
    """
    return RabbitBroker(settings.rabbitmq_url, graceful_timeout=30)


async def ensure_topology(broker: RabbitBroker) -> None:
    """Declare exchanges, queues and bindings in an idempotent fashion.

    FastStream auto-declares objects used by subscribers/publishers, but the
    API process only publishes. Without explicit declarations the first
    publish can fail if the consumer hasn't declared the topology yet.
    """
    main_ex = await broker.declare_exchange(main_exchange)
    dlx_ex = await broker.declare_exchange(dlx_exchange)
    new_q = await broker.declare_queue(payments_new_queue)
    dlq_q = await broker.declare_queue(payments_dlq_queue)
    await new_q.bind(main_ex, routing_key=TOPOLOGY.new_routing_key)
    await dlq_q.bind(dlx_ex, routing_key=TOPOLOGY.dlq_routing_key)
