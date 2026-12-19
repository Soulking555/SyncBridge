"""Sends events to RabbitMQ."""

import asyncio
import contextlib

import aio_pika
from aio_pika.abc import AbstractConnection, AbstractExchange
from aio_pika.exceptions import DeliveryError
from syncbridge_common.events import EXCHANGE, Event

TIMEOUT_SECONDS = 5


class RabbitPublisher:
    def __init__(self, url: str) -> None:
        self.url = url
        self.connection: AbstractConnection | None = None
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
        try:
            exchange = await self._get_exchange()
            await exchange.publish(
                message, event.event_type, mandatory=True, timeout=TIMEOUT_SECONDS
            )
        except DeliveryError:
            raise  # The connection still works.
        except Exception:
            await self.close()  # The next attempt starts with a new connection.
            raise

    async def _get_exchange(self) -> AbstractExchange:
        if self.exchange is None or self.connection is None or self.connection.is_closed:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                self.connection = await aio_pika.connect(self.url)
                channel = await self.connection.channel(on_return_raises=True)
                self.exchange = await channel.declare_exchange(EXCHANGE, "topic", durable=True)
        return self.exchange

    async def close(self) -> None:
        connection, self.connection, self.exchange = self.connection, None, None
        if connection:
            with contextlib.suppress(Exception):
                async with asyncio.timeout(TIMEOUT_SECONDS):
                    await connection.close()
