"""The Engine's queues in RabbitMQ."""

from collections.abc import Sequence

from aio_pika.abc import AbstractChannel, AbstractExchange, AbstractQueue
from syncbridge_common.events import EXCHANGE

DEAD_LETTER_QUEUE = "integration.dead-letter"
"""Holds every message that could not be processed until it is recorded in the database."""

QUEUES = {
    "integration.order-created": ["order.created"],
    "integration.payment-events": ["payment.succeeded", "payment.failed"],
    "integration.customer-sync": ["order.confirmed"],
    "integration.shipping-events": ["shipment.shipped", "shipment.delivered"],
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


async def declare_retry_queues(
    channel: AbstractChannel, delays: Sequence[float]
) -> list[AbstractExchange]:
    """Return an exchange for each delay. A message sent to it, with the name of a queue as its
    routing key, waits and then goes to that queue only."""
    exchanges = []
    for delay in delays:
        milliseconds = round(delay * 1000)
        # A queue's time limit cannot be changed, so it is part of the name.
        name = f"integration.retry.{milliseconds}ms"
        exchange = await channel.declare_exchange(name, "fanout", durable=True)
        # An expired message keeps its routing key, which the default exchange reads as a queue.
        arguments = {"x-message-ttl": milliseconds, "x-dead-letter-exchange": ""}
        queue = await channel.declare_queue(name, durable=True, arguments=arguments)
        await queue.bind(exchange)
        exchanges.append(exchange)
    return exchanges
