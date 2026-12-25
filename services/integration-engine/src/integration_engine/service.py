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
    Notice,
    OrderDetails,
    PaymentState,
    ServiceCallFailed,
    Step,
    TemporaryFailure,
    Workflow,
)
from integration_engine.schemas import OrderConfirmed, OrderCreated, PaymentResult, ShipmentMoved

SOURCE = "integration-engine"
ASKED_PAYMENT = "integration-engine-reconciliation"
"""Source of a payment result whose webhook never arrived, so that the Engine asked for it."""

UNDO_STEPS: set[Step] = {"payment_refunded", "order_cancelled"}
SHIPPING_STEPS: set[Step] = {"shipment_shipped", "shipment_delivered"}

logger = logging.getLogger(__name__)


class Database(Protocol):
    def transaction(self) -> AbstractAsyncContextManager[Any]: ...


class Publisher(Protocol):
    async def publish(self, event: Event) -> None: ...


class Services(Protocol):
    async def request_payment(self, payment: NewPayment) -> str: ...
    async def find_payment(self, order_id: str) -> PaymentState | None: ...
    async def refund_payment(self, payment_id: str) -> None: ...
    async def get_order(self, order_id: str) -> OrderDetails: ...
    async def set_order_status(self, order_id: str, status: str) -> OrderDetails: ...
    async def cancel_order(self, order_id: str, reason: str) -> None: ...
    async def deduct_stock(self, order_id: str, items: dict[str, int]) -> None: ...
    async def save_order_summary(
        self, customer_id: str, order_id: str, total_minor: int, currency: str, confirmed_at: str
    ) -> None: ...
    async def notify_customer(self, notice: Notice) -> None: ...
    async def request_shipment(self, order_id: str, customer_id: str) -> None: ...


class StepNotNeeded(Exception):
    """The order has left the state in which this step belongs, and that is already recorded."""


def is_active(workflow: Workflow) -> bool:
    return workflow.status in ("in_progress", "awaiting_payment")


def needs(workflow: Workflow, step: Step) -> bool:
    """A duplicate message may find that another one has already moved the order on."""
    if step in UNDO_STEPS:
        return workflow.status == "compensating"
    if step in SHIPPING_STEPS:
        # The parcel moves on its own, after the order is finished.
        return workflow.status not in ("compensating", "cancelled")
    if step == "customer_notified":
        # The last step on both paths: after the customer sync, or after cancelling.
        return is_active(workflow) or workflow.status in ("compensating", "completed")
    # A completed order may still have an interrupted step to finish.
    return is_active(workflow) or workflow.status == "completed"


def undo_because(reason: str) -> dict[str, Any]:
    return {"status": "compensating", "outcome_reason": reason, "awaiting_since": None}


def fail(workflow: Workflow, reason: str) -> dict[str, Any]:
    """`failed_from` says what remains: to go on, or to undo what was done."""
    is_undoing = workflow.status == "compensating"
    return {
        "status": "failed",
        # Whoever finishes undoing the order needs the first reason.
        "outcome_reason": workflow.outcome_reason if is_undoing else reason,
        "failed_from": "compensating" if is_undoing else "in_progress",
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

    async def handle(self, event: Event, is_last_attempt: bool) -> None:
        """Return once the event's effect is stored. Raise TemporaryFailure if it is worth trying
        again later, and another EngineError if it is not. Any other error means that the Engine
        itself has a problem."""
        try:
            match event.event_type:
                case "order.created":
                    created = OrderCreated.model_validate(event.data)
                    await self._start(created, str(event.correlation_id), is_last_attempt)
                case "payment.succeeded" | "payment.failed":
                    result = PaymentResult.model_validate(event.data)
                    succeeded = event.event_type == "payment.succeeded"
                    workflow = await self._settle(result, succeeded, event.source == ASKED_PAYMENT)
                    if workflow:
                        await self._continue_after_payment(workflow, is_last_attempt)
                case "order.confirmed":
                    confirmed = OrderConfirmed.model_validate(event.data)
                    await self._sync_customer(confirmed, is_last_attempt)
                case "shipment.shipped" | "shipment.delivered":
                    moved = ShipmentMoved.model_validate(event.data)
                    await self._tell_about_parcel(moved, event.event_type, is_last_attempt)
                case _:
                    raise CannotProcess("Unknown event type")
        except ValidationError:
            raise CannotProcess("The event's data is not valid") from None
        except StepNotNeeded:
            pass

    async def _start(self, order: OrderCreated, correlation_id: str, is_last_attempt: bool) -> None:
        order_id = str(order.order_id)
        new = Workflow(
            str(uuid.uuid4()), order_id, str(order.customer_id), "in_progress", correlation_id
        )
        async with self.database.transaction() as repository:
            await repository.add_workflow(new, datetime.now(UTC))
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
            is_last_attempt,
            wait_for_result,
        )

    async def _settle(
        self, result: PaymentResult, succeeded: bool, was_asked_for: bool
    ) -> Workflow | None:
        """Record the result. Return None if the order has nothing left to do."""
        now = datetime.now(UTC)
        order_id = str(result.order_id)
        async with self.database.transaction() as repository:
            workflow = await repository.lock(order_id)
            if workflow is None:
                raise CannotProcess("The order is not known")
            if "payment_settled" in await repository.get_steps(workflow.id):
                if workflow.status in ("failed", "cancelled"):
                    log_repeat(workflow, "payment result")
                    return None
                return workflow
            if not is_active(workflow):
                raise CannotProcess("The order has stopped")

            status = "succeeded" if succeeded else "failed"
            message = "Payment succeeded" if succeeded else "Payment declined"
            if was_asked_for:
                message += "; its webhook never arrived"
            # A result proves that the request arrived, even if its answer was lost.
            await repository.finish_step(workflow.id, "payment_requested", "succeeded", None, now)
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
                else undo_because("payment_declined")
            )
            await repository.change(workflow.id, now, payment_id=str(result.payment_id), **changes)
            return await repository.lock(order_id)

    async def _continue_after_payment(self, workflow: Workflow, is_last_attempt: bool) -> None:
        if workflow.status != "compensating":
            try:
                await self._fulfil(workflow, is_last_attempt)
                return
            except StepNotNeeded:
                async with self.database.transaction() as repository:
                    workflow = await repository.lock(workflow.order_id)
        if workflow.status == "compensating":
            await self._undo(workflow, is_last_attempt)

    async def _fulfil(self, workflow: Workflow, is_last_attempt: bool) -> None:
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
                await self._run(workflow, step, target, call, is_last_attempt)

    async def _undo(self, workflow: Workflow, is_last_attempt: bool) -> None:
        """Give the money back if it was taken, then cancel the order. There is never stock to
        put back: an order is only undone if its stock was refused, or before it was asked for."""
        async with self.database.transaction() as repository:
            done = await repository.get_steps(workflow.id)
        if done["payment_settled"] == "succeeded" and done.get("payment_refunded") != "succeeded":
            await self._run(
                workflow,
                "payment_refunded",
                "payment-service",
                lambda: self.services.refund_payment(workflow.payment_id),
                is_last_attempt,
            )

        if done.get("order_cancelled") != "succeeded":
            await self._run(
                workflow,
                "order_cancelled",
                "order-service",
                lambda: self.services.cancel_order(workflow.order_id, workflow.outcome_reason),
                is_last_attempt,
            )

        async def notify() -> None:
            order = await self.services.get_order(workflow.order_id)
            await self.services.notify_customer(
                Notice(
                    workflow.order_id,
                    workflow.customer_id,
                    "order_cancelled",
                    order.total_minor,
                    order.currency,
                    workflow.outcome_reason,
                    # The money is always given back before an order that was paid is cancelled.
                    refunded=done["payment_settled"] == "succeeded",
                )
            )

        async def finish(repository: Any, _: None, now: datetime) -> None:
            await repository.change(workflow.id, now, status="cancelled", finished_at=now)

        await self._run(
            workflow, "customer_notified", "notification-service", notify, is_last_attempt, finish
        )

    async def _sync_customer(self, order: OrderConfirmed, is_last_attempt: bool) -> None:
        order_id = str(order.order_id)
        async with self.database.transaction() as repository:
            workflow = await repository.lock(order_id)
        if workflow is None:
            raise CannotProcess("The order is not known")
        if not is_active(workflow):
            log_repeat(workflow, "order.confirmed")
            return

        async with self.database.transaction() as repository:
            done = await repository.get_steps(workflow.id)
        if done.get("customer_synced") != "succeeded":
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
                is_last_attempt,
            )

        if done.get("shipment_requested") != "succeeded":
            await self._run(
                workflow,
                "shipment_requested",
                "shipping-service",
                lambda: self.services.request_shipment(order_id, workflow.customer_id),
                is_last_attempt,
            )

        async def complete(repository: Any, _: None, now: datetime) -> None:
            await repository.change(workflow.id, now, status="completed", finished_at=now)

        notice = Notice(
            order_id, workflow.customer_id, "order_confirmed", order.total_minor, order.currency
        )
        await self._run(
            workflow,
            "customer_notified",
            "notification-service",
            lambda: self.services.notify_customer(notice),
            is_last_attempt,
            complete,
        )

    async def _tell_about_parcel(
        self, moved: ShipmentMoved, event_type: str, is_last_attempt: bool
    ) -> None:
        order_id = str(moved.order_id)
        async with self.database.transaction() as repository:
            workflow = await repository.lock(order_id)
            done = await repository.get_steps(workflow.id) if workflow else {}
        if workflow is None:
            raise CannotProcess("The order is not known")
        stage = event_type.removeprefix("shipment.")
        step: Step = "shipment_shipped" if stage == "shipped" else "shipment_delivered"
        if done.get(step) == "succeeded":
            log_repeat(workflow, event_type)
            return

        async def notify() -> None:
            order = await self.services.get_order(order_id)
            await self.services.notify_customer(
                Notice(
                    order_id,
                    workflow.customer_id,
                    "order_shipped" if stage == "shipped" else "order_delivered",
                    order.total_minor,
                    order.currency,
                    tracking_number=moved.tracking_number,
                )
            )

        await self._run(workflow, step, "notification-service", notify, is_last_attempt)

    async def _run[T](
        self,
        workflow: Workflow,
        step: Step,
        target: str,
        call: Callable[[], Awaitable[T]],
        is_last_attempt: bool,
        on_success: Callable[[Any, T, datetime], Awaitable[None]] | None = None,
    ) -> None:
        """Do one step and record it. `on_success` joins the transaction that records it. No
        transaction is open during the call, so a slow service holds no locks.

        A final failure is recorded here, but the order becomes `failed` only together with the
        record of its message (see failures.py). Otherwise a restart in between would leave a
        failed order that nobody can retry."""
        async with self.database.transaction() as repository:
            if not needs(await repository.lock(workflow.order_id), step):
                raise StepNotNeeded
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
        message = str(error) if error else "Done"
        async with self.database.transaction() as repository:
            is_needed = needs(await repository.lock(workflow.order_id), step)
            # Another message may have finished the step during this call.
            is_done = (await repository.get_steps(workflow.id)).get(step) == "succeeded"
            if error is None:
                outcome = "succeeded"
            elif is_done or not is_needed:
                outcome = "skipped"
            elif isinstance(error, TemporaryFailure) and not is_last_attempt:
                outcome = "retrying"
            else:
                outcome = "failed"
            status = {"succeeded": "succeeded", "retrying": "pending"}.get(outcome, "failed")
            await repository.finish_step(workflow.id, step, status, message if error else None, now)
            await repository.log_activity(
                workflow.id, step, target, outcome, attempt, duration_ms, message, now
            )
            if error is None and on_success and is_needed:
                await on_success(repository, result, now)
            if isinstance(error, InsufficientStock) and is_needed:
                await repository.change(workflow.id, now, **undo_because("insufficient_stock"))
        logger.log(
            logging.WARNING if outcome in ("retrying", "failed") else logging.INFO,
            "Step %s",
            outcome,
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
        if error is None or is_done:
            return
        if isinstance(error, InsufficientStock) or not is_needed:
            raise StepNotNeeded
        raise error
