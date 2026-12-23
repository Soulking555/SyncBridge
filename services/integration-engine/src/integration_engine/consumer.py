"""Takes events from RabbitMQ, hands them to the workflow, and decides what happens to a message
that could not be processed: try it again now or later, or give it up."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from functools import partial

import aio_pika
from aio_pika.abc import AbstractIncomingMessage
from pydantic import ValidationError
from syncbridge_common.context import correlation_id_var
from syncbridge_common.events import Event
from syncbridge_common.postgres import CONNECTION_FAILURES
from syncbridge_common.rabbitmq import PublishError

from integration_engine.models import (
    CannotProcess,
    EngineError,
    FailedMessage,
    ServiceCallFailed,
    TemporaryFailure,
)
from integration_engine.topology import DEAD_LETTER_QUEUE, declare_queues, declare_retry_queues

CONNECT_TIMEOUT_SECONDS = 5
SEND_TIMEOUT_SECONDS = 5

ATTEMPT = "x-attempt"
SOURCE_QUEUE = "x-source-queue"
ERROR = "x-error"
STOP_REASON = "x-stop-reason"

Send = Callable[[aio_pika.Message, str], Awaitable[object]]
"""Sends a message with a routing key."""

logger = logging.getLogger(__name__)


def read_attempt(message: AbstractIncomingMessage) -> int:
    attempt = message.headers.get(ATTEMPT)
    return attempt if isinstance(attempt, int) and attempt > 0 else 1


class EventConsumer:
    """A message is acknowledged only after its effect is stored, or after a copy of it is in
    another queue. If the worker stops before that, RabbitMQ delivers the message again."""

    def __init__(
        self,
        url: str,
        handle: Callable[[Event, bool], Awaitable[None]],
        record: Callable[[FailedMessage], Awaitable[None]],
        messages_at_once: int,
        retry_seconds: float,
        retry_delays: Sequence[float],
        on_connected: Callable[[], None] | None = None,
    ) -> None:
        self.url = url
        self.handle = handle
        self.record = record
        self.messages_at_once = messages_at_once
        self.retry_seconds = retry_seconds
        self.retry_delays = retry_delays
        self.on_connected = on_connected
        self.is_connected = False
        self.send_later: list[Send] = []
        """One for each delay."""
        self.set_aside: Send | None = None

    async def run(self) -> None:
        """Runs until cancelled, and reconnects whenever the connection is lost."""
        is_failing = False
        while True:
            try:
                async with asyncio.timeout(CONNECT_TIMEOUT_SECONDS):
                    connection = await aio_pika.connect(self.url)
                async with connection:
                    channel = await connection.channel(on_return_raises=True)
                    await channel.set_qos(prefetch_count=self.messages_at_once)
                    queues = await declare_queues(channel)
                    exchanges = await declare_retry_queues(channel, self.retry_delays)
                    self.send_later = [exchange.publish for exchange in exchanges]
                    self.set_aside = channel.default_exchange.publish
                    for queue in queues:
                        await queue.consume(partial(self._on_message, queue.name))
                    dead_letters = await channel.get_queue(DEAD_LETTER_QUEUE)
                    await dead_letters.consume(self._on_dead_letter)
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

    async def _on_message(self, queue: str, message: AbstractIncomingMessage) -> None:
        attempt = read_attempt(message)
        is_last_attempt = attempt > len(self.retry_delays)
        details = {"source_queue": queue, "message_id": message.message_id, "attempt": attempt}
        try:
            await self._process(message.body, is_last_attempt, details)
        except (*CONNECTION_FAILURES, PublishError) as error:
            # The Engine's own database or RabbitMQ is down, which is not the message's fault.
            await self._return(message, error, details)
        except TemporaryFailure as error:
            if is_last_attempt:
                await self._give_up(queue, message, str(error), "step_failed", details)
            else:
                await self._try_later(queue, message, attempt, details)
        except EngineError as error:
            # A refused call stops the order. An unusable message says nothing about it.
            reason = "step_failed" if isinstance(error, ServiceCallFailed) else None
            await self._give_up(queue, message, str(error), reason, details)
        except Exception as error:
            logger.exception("Unexpected error", extra=details)
            text = f"Unexpected error: {type(error).__name__}"
            await self._give_up(queue, message, text, "engine_error", details)
        else:
            await self._answer(message.ack())

    async def _process(
        self, body: bytes, is_last_attempt: bool, details: dict[str, object]
    ) -> None:
        try:
            event = Event.model_validate_json(body)
        except ValidationError:
            raise CannotProcess("The message could not be read") from None
        details["event_id"] = str(event.event_id)
        token = correlation_id_var.set(str(event.correlation_id))
        try:
            await self.handle(event, is_last_attempt)
        finally:
            correlation_id_var.reset(token)

    async def _try_later(
        self,
        queue: str,
        message: AbstractIncomingMessage,
        attempt: int,
        details: dict[str, object],
    ) -> None:
        delay = self.retry_delays[attempt - 1]
        logger.info("Message will be tried again", extra=details | {"delay_seconds": delay})
        copy = aio_pika.Message(
            message.body,
            headers={ATTEMPT: attempt + 1},
            message_id=message.message_id,
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await self._replace(message, copy, self.send_later[attempt - 1], queue, details)

    async def _give_up(
        self,
        queue: str,
        message: AbstractIncomingMessage,
        error: str,
        stop_reason: str | None,
        details: dict[str, object],
    ) -> None:
        logger.warning("Message set aside", extra=details | {"reason": error})
        headers = {ATTEMPT: details["attempt"], SOURCE_QUEUE: queue, ERROR: error}
        if stop_reason:
            headers[STOP_REASON] = stop_reason
        copy = aio_pika.Message(
            message.body,
            headers=headers,
            message_id=str(uuid.uuid4()),
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await self._replace(message, copy, self.set_aside, DEAD_LETTER_QUEUE, details)

    async def _replace(
        self,
        message: AbstractIncomingMessage,
        copy: aio_pika.Message,
        send: Send,
        routing_key: str,
        details: dict[str, object],
    ) -> None:
        """Acknowledge the message once RabbitMQ has stored its copy."""
        try:
            async with asyncio.timeout(SEND_TIMEOUT_SECONDS):
                await send(copy, routing_key)
        except Exception as error:
            await self._return(message, error, details)
        else:
            await self._answer(message.ack())

    async def _on_dead_letter(self, message: AbstractIncomingMessage) -> None:
        """The message stays in this queue until it is recorded, whatever goes wrong."""
        headers = message.headers
        # PostgreSQL cannot store the character with code 0.
        body = message.body.decode(errors="replace").replace("\0", "\ufffd")
        # If the Engine did not put it here, equal messages are recorded once.
        fallback_id = str(uuid.uuid5(uuid.NAMESPACE_OID, body))
        try:
            await self.record(
                FailedMessage(
                    id=message.message_id if SOURCE_QUEUE in headers else fallback_id,
                    body=body,
                    source_queue=str(headers.get(SOURCE_QUEUE, "unknown")),
                    error=str(headers.get(ERROR, "The reason was not recorded")),
                    attempts=read_attempt(message),
                    stop_reason=headers.get(STOP_REASON),
                )
            )
        except Exception as error:
            await self._return(message, error, {"source_queue": DEAD_LETTER_QUEUE})
        else:
            await self._answer(message.ack())

    async def _return(
        self, message: AbstractIncomingMessage, error: Exception, details: dict[str, object]
    ) -> None:
        """Put the message back in its queue, after a pause so that it does not go round and
        round."""
        logger.warning(
            "Message returned to its queue", extra=details | {"error_type": type(error).__name__}
        )
        await asyncio.sleep(self.retry_seconds)
        await self._answer(message.nack(requeue=True))

    @staticmethod
    async def _answer(answer: Awaitable[None]) -> None:
        try:
            await answer
        except Exception as error:
            # The connection was lost, so RabbitMQ will deliver the message again.
            logger.warning(
                "Message could not be answered", extra={"error_type": type(error).__name__}
            )
