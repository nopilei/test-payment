"""Declarative RabbitMQ topology: exchanges, queues, routing keys.

The topology implements a retry / DLQ pattern using RabbitMQ's dead-letter
mechanism:

    payments (direct) --[payments.new]--> payments.new
                                              |
                                 (reject, no-requeue)
                                              v
                                    payments.dlx (direct)
                                              |
                                              v
                                        payments.dlq

Consumer is responsible for counting delivery attempts via a header
(``x-attempt``) and forcefully routing the message to the DLQ once the
configured attempt budget is exhausted.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Topology:
    main_exchange: str = "payments"
    dlx_exchange: str = "payments.dlx"

    new_queue: str = "payments.new"
    dlq_queue: str = "payments.dlq"

    new_routing_key: str = "payments.new"
    dlq_routing_key: str = "payments.dlq"

    attempt_header: str = "x-attempt"


TOPOLOGY = Topology()
