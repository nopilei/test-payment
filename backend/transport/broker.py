from faststream.rabbit import (
    ExchangeType,
    RabbitBroker,
    RabbitExchange,
    RabbitQueue,
)

from backend.config import settings
from backend.transport.topology import TOPOLOGY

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

payments_new_queue = RabbitQueue(
    TOPOLOGY.new_queue,
    durable=True,
    routing_key=TOPOLOGY.new_routing_key,
    arguments={
        "x-dead-letter-exchange": TOPOLOGY.dlx_exchange,
        "x-dead-letter-routing-key": TOPOLOGY.dlq_routing_key,
    },
)

payments_dlq_queue = RabbitQueue(
    TOPOLOGY.dlq_queue,
    durable=True,
    routing_key=TOPOLOGY.dlq_routing_key,
)


def create_broker() -> RabbitBroker:
    """Create a new RabbitBroker instance with project settings. Does not connect."""
    return RabbitBroker(settings.rabbitmq_url, graceful_timeout=30)


async def setup_topology(broker: RabbitBroker) -> None:
    """Declare exchanges, queues and bindings. Must be called after broker is connected."""
    main_ex = await broker.declare_exchange(main_exchange)
    dlx_ex = await broker.declare_exchange(dlx_exchange)
    new_q = await broker.declare_queue(payments_new_queue)
    dlq_q = await broker.declare_queue(payments_dlq_queue)
    await new_q.bind(main_ex, routing_key=TOPOLOGY.new_routing_key)
    await dlq_q.bind(dlx_ex, routing_key=TOPOLOGY.dlq_routing_key)


_broker: RabbitBroker | None = None


async def get_broker() -> RabbitBroker:
    """Return the shared broker singleton for the API process, connecting on first call."""
    global _broker
    if _broker is None:
        _broker = create_broker()
        await _broker.connect()
        await setup_topology(_broker)
    return _broker
