"""Takes events from RabbitMQ and hands them to the workflow."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

import aio_pika
from aio_pika.abc import AbstractIncomingMessage
from pydantic import ValidationError
from syncbridge_common.context import correlation_id_var
from syncbridge_common.events import Event
from syncbridge_common.postgres import CONNECTION_FAILURES
from syncbridge_common.rabbitmq import PublishError

from integration_engine.models import CannotProcess, EngineError
from integration_engine.topology import declare_queues

CONNECT_TIMEOUT_SECONDS = 5

logger = logging.getLogger(__name__)


class EventConsumer:
    """A message is acknowledged only after its effect is stored. If the worker stops before
    that, RabbitMQ delivers the message again."""

    def __init__(
        self,
        url: str,
        handle: Callable[[Event], Awaitable[None]],
        messages_at_once: int,
        retry_seconds: float,
        on_connected: Callable[[], None] | None = None,
    ) -> None:
        self.url = url
        self.handle = handle
        self.messages_at_once = messages_at_once
        self.retry_seconds = retry_seconds
        self.on_connected = on_connected
        self.is_connected = False

    async def run(self) -> None:
        """Runs until cancelled, and reconnects whenever the connection is lost."""
        is_failing = False
        while True:
            try:
                async with asyncio.timeout(CONNECT_TIMEOUT_SECONDS):
                    connection = await aio_pika.connect(self.url)
                async with connection:
                    channel = await connection.channel()
                    await channel.set_qos(prefetch_count=self.messages_at_once)
                    for queue in await declare_queues(channel):
                        await queue.consume(self._on_message)
                    self.is_connected, is_failing = True, False
                    logger.info("Waiting for events")
                    if self.on_connected:
                        self.on_connected()
                    await channel.closed()
                    logger.warning("The connection to RabbitMQ was lost")
            except Exception as error:
                # Logged once per outage, not once per attempt.
                if not is_failing:
                    logger.warning(
                        "RabbitMQ is unavailable", extra={"error_type": type(error).__name__}
                    )
                is_failing = True
            finally:
                self.is_connected = False
            await asyncio.sleep(self.retry_seconds)

    async def _on_message(self, message: AbstractIncomingMessage) -> None:
        details = {"routing_key": message.routing_key, "message_id": message.message_id}
        try:
            await self._process(message.body, details)
        except EngineError as error:
            logger.warning("Message set aside", extra=details | {"reason": str(error)})
            await self._answer(message.reject(requeue=False))
        except (*CONNECTION_FAILURES, PublishError) as error:
            # The Engine's own database or RabbitMQ is down, which is not the message's fault.
            logger.warning(
                "Message will be tried again",
                extra=details | {"error_type": type(error).__name__},
            )
            await asyncio.sleep(self.retry_seconds)
            await self._answer(message.nack(requeue=True))
        except Exception:
            logger.exception("Message set aside after an unexpected error", extra=details)
            await self._answer(message.reject(requeue=False))
        else:
            await self._answer(message.ack())

    async def _process(self, body: bytes, details: dict[str, str | None]) -> None:
        try:
            event = Event.model_validate_json(body)
        except ValidationError:
            raise CannotProcess("The message could not be read") from None
        details["event_id"] = str(event.event_id)
        token = correlation_id_var.set(str(event.correlation_id))
        try:
            await self.handle(event)
        finally:
            correlation_id_var.reset(token)

    @staticmethod
    async def _answer(answer: Awaitable[None]) -> None:
        try:
            await answer
        except Exception as error:
            # The connection was lost, so RabbitMQ will deliver the message again.
            logger.warning(
                "Message could not be answered", extra={"error_type": type(error).__name__}
            )
