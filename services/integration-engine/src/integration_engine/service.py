"""Takes each order through its steps, one event at a time.

Every event can arrive more than once, and the worker can stop at any moment. So finished steps
are recorded and skipped, and a step that was interrupted is simply done again.
"""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import ValidationError
from syncbridge_common.events import Event

from integration_engine.models import (
    CannotProcess,
    InsufficientStock,
    NewPayment,
    OrderDetails,
    ServiceCallFailed,
    Step,
    Workflow,
)
from integration_engine.schemas import OrderConfirmed, OrderCreated, PaymentResult

SOURCE = "integration-engine"

logger = logging.getLogger(__name__)


class Database(Protocol):
    def transaction(self) -> AbstractAsyncContextManager[Any]: ...


class Publisher(Protocol):
    async def publish(self, event: Event) -> None: ...


class Services(Protocol):
    async def request_payment(self, payment: NewPayment) -> str: ...
    async def get_order(self, order_id: str) -> OrderDetails: ...
    async def set_order_status(self, order_id: str, status: str) -> OrderDetails: ...
    async def deduct_stock(self, order_id: str, items: dict[str, int]) -> None: ...
    async def save_order_summary(
        self, customer_id: str, order_id: str, total_minor: int, currency: str, confirmed_at: str
    ) -> None: ...


class OrderStopped(Exception):
    """The order cannot go on, for a business reason that is already recorded."""


def is_active(workflow: Workflow) -> bool:
    return workflow.status in ("in_progress", "awaiting_payment")


def stop(reason: str, continue_as: str) -> dict[str, Any]:
    """`continue_as` says what remains: to go on, or to undo what was done."""
    return {
        "status": "failed",
        "outcome_reason": reason,
        "failed_from": continue_as,
        "awaiting_since": None,
    }


def log_repeat(workflow: Workflow, event_type: str) -> None:
    logger.info(
        "Repeated event ignored",
        extra={"order_id": workflow.order_id, "event_type": event_type},
    )


class OrderWorkflow:
    def __init__(self, database: Database, services: Services, publisher: Publisher) -> None:
        self.database = database
        self.services = services
        self.publisher = publisher

    async def handle(self, event: Event) -> None:
        """Return once the event's effect is stored. Raise CannotProcess or ServiceCallFailed if
        the message must be kept for later. Any other error means that the Engine itself has a
        problem."""
        try:
            match event.event_type:
                case "order.created":
                    created = OrderCreated.model_validate(event.data)
                    await self._start(created, str(event.correlation_id))
                case "payment.succeeded":
                    await self._continue_after_payment(PaymentResult.model_validate(event.data))
                case "payment.failed":
                    # The order stops here. Cancelling it comes in M7.
                    await self._settle(PaymentResult.model_validate(event.data), succeeded=False)
                case "order.confirmed":
                    await self._sync_customer(OrderConfirmed.model_validate(event.data))
                case _:
                    raise CannotProcess("Unknown event type")
        except ValidationError:
            raise CannotProcess("The event's data is not valid") from None
        except OrderStopped:
            pass

    async def _start(self, order: OrderCreated, correlation_id: str) -> None:
        order_id = str(order.order_id)
        new = Workflow(str(uuid.uuid4()), order_id, str(order.customer_id), "in_progress")
        async with self.database.transaction() as repository:
            await repository.add_workflow(new, correlation_id, datetime.now(UTC))
            workflow = await repository.lock(order_id)
            steps = await repository.get_steps(workflow.id)
        if not is_active(workflow) or steps.get("payment_requested") == "succeeded":
            log_repeat(workflow, "order.created")
            return

        payment = NewPayment(order_id, order.total_minor, order.currency, order.payment_token)

        async def wait_for_result(repository: Any, payment_id: str, now: datetime) -> None:
            # The result can overtake the answer to this request. Then nothing is left to await.
            steps = await repository.get_steps(workflow.id)
            changes = {"payment_id": payment_id}
            if "payment_settled" not in steps:
                changes |= {"status": "awaiting_payment", "awaiting_since": now}
            await repository.change(workflow.id, now, **changes)

        await self._run(
            workflow,
            "payment_requested",
            "payment-service",
            lambda: self.services.request_payment(payment),
            wait_for_result,
        )

    async def _settle(self, result: PaymentResult, succeeded: bool) -> Workflow | None:
        """Record the result. Return None if the order has nothing left to do."""
        now = datetime.now(UTC)
        async with self.database.transaction() as repository:
            workflow = await repository.lock(str(result.order_id))
            if workflow is None:
                raise CannotProcess("The order is not known")
            settled = (await repository.get_steps(workflow.id)).get("payment_settled")
            if settled:
                # A completed order may still have an interrupted step to finish.
                return workflow if succeeded and workflow.status != "failed" else None
            if not is_active(workflow):
                raise CannotProcess("The order has stopped")

            status = "succeeded" if succeeded else "failed"
            message = "Payment succeeded" if succeeded else "Payment declined"
            await repository.start_step(workflow.id, "payment_settled", now)
            await repository.finish_step(
                workflow.id, "payment_settled", status, None if succeeded else message, now
            )
            await repository.log_activity(
                workflow.id, "payment_settled", "payment-service", status, 1, None, message, now
            )
            changes = (
                {"status": "in_progress", "awaiting_since": None}
                if succeeded
                else stop("payment_declined", "compensating")
            )
            await repository.change(workflow.id, now, payment_id=str(result.payment_id), **changes)
        return workflow if succeeded else None

    async def _continue_after_payment(self, result: PaymentResult) -> None:
        workflow = await self._settle(result, succeeded=True)
        if workflow is None:
            return
        order_id = workflow.order_id

        async def deduct() -> None:
            order = await self.services.get_order(order_id)
            await self.services.deduct_stock(order_id, order.items)

        async def confirm() -> None:
            order = await self.services.set_order_status(order_id, "confirmed")
            # Part of the step, so it is sent again if the worker stops before this is recorded.
            await self.publisher.publish(
                Event.create(
                    "order.confirmed",
                    SOURCE,
                    {
                        "order_id": order_id,
                        "total_minor": order.total_minor,
                        "currency": order.currency,
                        # A confirmed order no longer changes, so this stays the same.
                        "confirmed_at": order.updated_at,
                    },
                )
            )

        async with self.database.transaction() as repository:
            done = await repository.get_steps(workflow.id)
        remaining: list[tuple[Step, str, Callable[[], Awaitable[Any]]]] = [
            (
                "order_marked_paid",
                "order-service",
                lambda: self.services.set_order_status(order_id, "paid"),
            ),
            ("stock_deducted", "inventory-service", deduct),
            ("order_confirmed", "order-service", confirm),
        ]
        for step, target, call in remaining:
            if done.get(step) != "succeeded":
                await self._run(workflow, step, target, call)

    async def _sync_customer(self, order: OrderConfirmed) -> None:
        order_id = str(order.order_id)
        async with self.database.transaction() as repository:
            workflow = await repository.lock(order_id)
        if workflow is None:
            raise CannotProcess("The order is not known")
        if not is_active(workflow):
            log_repeat(workflow, "order.confirmed")
            return

        async def complete(repository: Any, _: None, now: datetime) -> None:
            await repository.change(workflow.id, now, status="completed", finished_at=now)

        await self._run(
            workflow,
            "customer_synced",
            "customer-service",
            lambda: self.services.save_order_summary(
                workflow.customer_id,
                order_id,
                order.total_minor,
                order.currency,
                order.confirmed_at.isoformat(),
            ),
            complete,
        )

    async def _run[T](
        self,
        workflow: Workflow,
        step: Step,
        target: str,
        call: Callable[[], Awaitable[T]],
        on_success: Callable[[Any, T, datetime], Awaitable[None]] | None = None,
    ) -> None:
        """Do one step and record it. `on_success` joins the transaction that records it. No
        transaction is open during the call, so a slow service holds no locks."""
        async with self.database.transaction() as repository:
            attempt = await repository.start_step(workflow.id, step, datetime.now(UTC))
        started = time.perf_counter()
        error: InsufficientStock | ServiceCallFailed | None = None
        result: Any = None
        try:
            result = await call()
        except (InsufficientStock, ServiceCallFailed) as failure:
            error = failure

        duration_ms = round((time.perf_counter() - started) * 1000)
        now = datetime.now(UTC)
        outcome = "failed" if error else "succeeded"
        message = str(error) if error else "Done"
        async with self.database.transaction() as repository:
            current = await repository.lock(workflow.order_id)
            await repository.finish_step(
                workflow.id, step, outcome, message if error else None, now
            )
            await repository.log_activity(
                workflow.id, step, target, outcome, attempt, duration_ms, message, now
            )
            if error is None:
                if on_success:
                    await on_success(repository, result, now)
            elif is_active(current):
                changes = (
                    stop("insufficient_stock", "compensating")
                    if isinstance(error, InsufficientStock)
                    else stop("step_failed", "in_progress")
                )
                await repository.change(workflow.id, now, **changes)
        logger.log(
            logging.WARNING if error else logging.INFO,
            "Step failed" if error else "Step succeeded",
            extra={
                "order_id": workflow.order_id,
                "workflow_id": workflow.id,
                "step": step,
                "target_service": target,
                "attempt": attempt,
                "duration_ms": duration_ms,
                "result": message,
            },
        )
        if isinstance(error, InsufficientStock):
            raise OrderStopped
        if error:
            raise error
