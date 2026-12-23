"""Finds orders whose payment result never arrived, and asks the Payment Service for it."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from syncbridge_common.context import correlation_id_var
from syncbridge_common.events import Event
from syncbridge_common.postgres import CONNECTION_FAILURES
from syncbridge_common.rabbitmq import PublishError

from integration_engine.models import ServiceCallFailed, Workflow
from integration_engine.service import ASKED_PAYMENT, Database, Publisher, Services, fail

BATCH_SIZE = 100

logger = logging.getLogger(__name__)


class Reconciler:
    def __init__(
        self,
        database: Database,
        services: Services,
        publisher: Publisher,
        after_seconds: float,
        every_seconds: float,
    ) -> None:
        self.database = database
        self.services = services
        self.publisher = publisher
        self.after = timedelta(seconds=after_seconds)
        self.every_seconds = every_seconds

    async def run(self) -> None:
        """Runs until cancelled. A round that fails is simply followed by the next one."""
        while True:
            await asyncio.sleep(self.every_seconds)
            try:
                await self.check_overdue()
            except (ServiceCallFailed, PublishError, *CONNECTION_FAILURES) as error:
                logger.warning(
                    "Missing payment results could not be checked",
                    extra={"error_type": type(error).__name__},
                )
            except Exception:
                logger.exception("Checking for missing payment results failed")

    async def check_overdue(self) -> None:
        async with self.database.transaction() as repository:
            overdue = await repository.find_overdue(datetime.now(UTC) - self.after, BATCH_SIZE)
        for workflow in overdue:
            token = correlation_id_var.set(workflow.correlation_id)
            try:
                await self._resolve(workflow)
            finally:
                correlation_id_var.reset(token)

    async def _resolve(self, workflow: Workflow) -> None:
        """Send the result on as if its webhook had arrived. If the webhook still comes, or this
        is repeated, the second result has no effect."""
        payment = await self.services.find_payment(workflow.order_id)
        details = {"order_id": workflow.order_id, "workflow_id": workflow.id}
        if payment and payment.status == "pending":
            logger.info("Payment is still undecided", extra=details)
        elif payment and payment.status in ("succeeded", "failed"):
            await self.publisher.publish(
                Event.create(
                    f"payment.{payment.status}",
                    ASKED_PAYMENT,
                    {
                        "payment_id": payment.payment_id,
                        "order_id": workflow.order_id,
                        "amount_minor": payment.amount_minor,
                        "currency": payment.currency,
                        "failure_code": payment.failure_code,
                    },
                )
            )
            logger.warning("Missing payment result found", extra=details)
        else:
            problem = "Payment was already refunded" if payment else "Payment does not exist"
            await self._give_up(workflow, f"{problem}, and no webhook arrived")
            logger.error("Payment cannot be resolved", extra=details | {"reason": problem})

    async def _give_up(self, workflow: Workflow, message: str) -> None:
        now = datetime.now(UTC)
        async with self.database.transaction() as repository:
            current = await repository.lock(workflow.order_id)
            if current.status != "awaiting_payment":
                return  # The result arrived in the meantime.
            await repository.log_activity(
                workflow.id, "payment_settled", "payment-service", "failed", 1, None, message, now
            )
            await repository.change(workflow.id, now, **fail(current, "payment_unresolved"))
