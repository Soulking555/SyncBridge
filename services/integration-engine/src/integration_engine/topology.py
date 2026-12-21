"""The Engine's queues in RabbitMQ."""

from aio_pika.abc import AbstractChannel, AbstractQueue
from syncbridge_common.events import EXCHANGE

DEAD_LETTER_QUEUE = "integration.dead-letter"
"""Keeps every message that could not be processed."""

QUEUES = {
    "integration.order-created": ["order.created"],
    "integration.payment-events": ["payment.succeeded", "payment.failed"],
    "integration.customer-sync": ["order.confirmed"],
}
"""Queue to the events it receives."""


async def declare_queues(channel: AbstractChannel) -> list[AbstractQueue]:
    """Safe to repeat. Both programs do this, so the start order does not matter."""
    exchange = await channel.declare_exchange(EXCHANGE, "topic", durable=True)
    await channel.declare_queue(DEAD_LETTER_QUEUE, durable=True)
    # A rejected message goes through the default exchange, straight to the queue named here.
    arguments = {"x-dead-letter-exchange": "", "x-dead-letter-routing-key": DEAD_LETTER_QUEUE}
    queues = []
    for name, event_types in QUEUES.items():
        queue = await channel.declare_queue(name, durable=True, arguments=arguments)
        for event_type in event_types:
            await queue.bind(exchange, event_type)
        queues.append(queue)
    return queues
