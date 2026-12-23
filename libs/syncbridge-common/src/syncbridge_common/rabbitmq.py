"""Sends events to RabbitMQ. Needs the `rabbitmq` extra of this package."""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

import aio_pika
from aio_pika.abc import AbstractChannel, AbstractConnection, AbstractExchange
from aio_pika.exceptions import DeliveryError

from syncbridge_common.events import EXCHANGE, Event

TIMEOUT_SECONDS = 5


class PublishError(Exception):
    """RabbitMQ did not confirm that it stored the event. It can be sent again."""


class RabbitPublisher:
    def __init__(
        self, url: str, prepare: Callable[[AbstractChannel], Awaitable[object]] | None = None
    ) -> None:
        """`prepare` runs on each new connection, for example to create queues."""
        self.url = url
        self.prepare = prepare
        self.connecting = asyncio.Lock()
        self.connection: AbstractConnection | None = None
        self.channel: AbstractChannel | None = None
        self.exchange: AbstractExchange | None = None

    async def publish(self, event: Event) -> None:
        """Return only once RabbitMQ has stored the event in a queue. If no queue wants it,
        RabbitMQ returns it and this raises, instead of the event being dropped silently."""
        message = aio_pika.Message(
            event.model_dump_json().encode(),
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            message_id=str(event.event_id),
            correlation_id=str(event.correlation_id),
            type=event.event_type,
        )
        exchange = None
        try:
            exchange = await self._get_exchange()
            await exchange.publish(
                message, event.event_type, mandatory=True, timeout=TIMEOUT_SECONDS
            )
        except DeliveryError as error:
            raise PublishError("No queue took the event") from error  # The connection works.
        except Exception as error:
            if exchange is self.exchange:  # Not if someone else has reconnected already.
                await self.close()
            raise PublishError(type(error).__name__) from error

    async def send_to_queue(self, queue: str, body: bytes, message_id: str) -> None:
        """Send a message straight to one queue, through the default exchange. Return only
        once RabbitMQ has stored it; raise PublishError otherwise."""
        message = aio_pika.Message(
            body,
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            message_id=message_id,
        )
        exchange = None
        try:
            exchange = await self._get_exchange()
            channel = self.channel
            if channel is None:  # Closed by someone else in the meantime.
                raise ConnectionError("The channel closed")
            await channel.default_exchange.publish(
                message, queue, mandatory=True, timeout=TIMEOUT_SECONDS
            )
        except DeliveryError as error:
            raise PublishError("The queue does not exist") from error
        except Exception as error:
            if exchange is self.exchange:
                await self.close()
            raise PublishError(type(error).__name__) from error

    async def count_consumers(self, queue: str) -> int:
        """How many programs are receiving from the queue. Raises if it does not exist."""
        await self._get_exchange()
        if self.connection is None:
            raise ConnectionError("The connection closed")
        # A channel of its own, because RabbitMQ closes the channel if the queue is missing.
        async with asyncio.timeout(TIMEOUT_SECONDS):
            channel = await self.connection.channel()
            try:
                declared = await channel.declare_queue(queue, passive=True)
                return declared.declaration_result.consumer_count or 0
            finally:
                if not channel.is_closed:
                    await channel.close()

    async def _get_exchange(self) -> AbstractExchange:
        async with self.connecting:  # Simultaneous callers share one connection.
            # After an outage only the channel is certain to be marked as closed.
            if self.exchange is None or self.channel is None or self.channel.is_closed:
                await self.close()
                async with asyncio.timeout(TIMEOUT_SECONDS):
                    self.connection = await aio_pika.connect(self.url)
                    self.channel = await self.connection.channel(on_return_raises=True)
                    if self.prepare:
                        await self.prepare(self.channel)
                    self.exchange = await self.channel.declare_exchange(
                        EXCHANGE, "topic", durable=True
                    )
            return self.exchange

    async def ping(self) -> None:
        await self._get_exchange()

    async def close(self) -> None:
        connection = self.connection
        self.connection = self.channel = self.exchange = None
        if connection:
            with contextlib.suppress(Exception):
                async with asyncio.timeout(TIMEOUT_SECONDS):
                    await connection.close()
