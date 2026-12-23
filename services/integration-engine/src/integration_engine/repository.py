"""Stores workflows, their activity and received webhooks in PostgreSQL."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from sqlalchemy import and_, case, exists, func, insert, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from integration_engine.models import FailedMessage, Step, StepStatus, Workflow
from integration_engine.tables import (
    activity_log,
    failed_messages,
    webhook_events,
    workflow_steps,
    workflows,
)

WORKFLOW_COLUMNS = (
    workflows.c.id,
    workflows.c.order_id,
    workflows.c.customer_id,
    workflows.c.status,
    workflows.c.correlation_id,
    workflows.c.payment_id,
    workflows.c.outcome_reason,
)


class EngineRepository:
    """Works inside the transaction that its connection belongs to."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.connection = connection

    async def add_workflow(self, workflow: Workflow, now: datetime) -> None:
        """Does nothing if the order already has a workflow."""
        await self.connection.execute(
            postgresql_insert(workflows)
            .values(
                id=workflow.id,
                order_id=workflow.order_id,
                customer_id=workflow.customer_id,
                correlation_id=workflow.correlation_id,
                status=workflow.status,
                started_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["order_id"])
        )

    async def lock(self, order_id: str) -> Workflow | None:
        """Nobody else can change the workflow until this transaction ends."""
        statement = (
            select(*WORKFLOW_COLUMNS).where(workflows.c.order_id == order_id).with_for_update()
        )
        row = (await self.connection.execute(statement)).mappings().first()
        return Workflow(**row) if row else None

    async def find_overdue(self, awaiting_since: datetime, limit: int) -> list[Workflow]:
        """Orders that have waited for their payment's result since this time or longer."""
        statement = (
            select(*WORKFLOW_COLUMNS)
            .where(
                workflows.c.status == "awaiting_payment",
                workflows.c.awaiting_since <= awaiting_since,
            )
            .order_by(workflows.c.awaiting_since)
            .limit(limit)
        )
        return [Workflow(**row) for row in (await self.connection.execute(statement)).mappings()]

    async def change(self, workflow_id: str, now: datetime, **values: Any) -> None:
        await self.connection.execute(
            update(workflows).where(workflows.c.id == workflow_id).values(updated_at=now, **values)
        )

    async def get_steps(self, workflow_id: str) -> dict[Step, StepStatus]:
        rows = await self.connection.execute(
            select(workflow_steps.c.step, workflow_steps.c.status).where(
                workflow_steps.c.workflow_id == workflow_id
            )
        )
        return {step: status for step, status in rows}

    async def start_step(self, workflow_id: str, step: Step, now: datetime) -> int:
        """Return which attempt this is."""
        statement = postgresql_insert(workflow_steps).values(
            workflow_id=workflow_id, step=step, status="pending", attempts=1, started_at=now
        )
        statement = statement.on_conflict_do_update(
            index_elements=["workflow_id", "step"],
            set_={
                "attempts": workflow_steps.c.attempts + 1,
                "started_at": now,
                "status": case(
                    (workflow_steps.c.status == "succeeded", "succeeded"), else_="pending"
                ),
            },
        ).returning(workflow_steps.c.attempts)
        return (await self.connection.execute(statement)).scalar_one()

    async def finish_step(
        self, workflow_id: str, step: Step, status: StepStatus, error: str | None, now: datetime
    ) -> None:
        """A step that has succeeded stays that way, whatever a duplicate reports later."""
        await self.connection.execute(
            update(workflow_steps)
            .where(
                workflow_steps.c.workflow_id == workflow_id,
                workflow_steps.c.step == step,
                workflow_steps.c.status != "succeeded",
            )
            .values(status=status, last_error=error, finished_at=now)
        )

    async def log_activity(
        self,
        workflow_id: str,
        step: Step,
        target_service: str,
        outcome: str,
        attempt: int,
        duration_ms: int | None,
        message: str,
        now: datetime,
    ) -> None:
        await self.connection.execute(
            insert(activity_log).values(
                workflow_id=workflow_id,
                step=step,
                target_service=target_service,
                outcome=outcome,
                attempt=attempt,
                duration_ms=duration_ms,
                message=message,
                created_at=now,
            )
        )

    async def add_failed_message(
        self,
        message: FailedMessage,
        event_id: str | None,
        workflow_id: str | None,
        now: datetime,
    ) -> bool:
        """Return whether it is new. RabbitMQ can deliver the same failed message twice."""
        added = await self.connection.execute(
            postgresql_insert(failed_messages)
            .values(
                id=message.id,
                event_id=event_id,
                workflow_id=workflow_id,
                source_queue=message.source_queue,
                body=message.body,
                error=message.error,
                attempts=message.attempts,
                status="open",
                failed_at=now,
            )
            .on_conflict_do_nothing(index_elements=["id"])
        )
        return added.rowcount == 1

    async def add_webhook(
        self, event_id: str, event_type: str, payload: dict[str, Any], now: datetime
    ) -> bool:
        """Return whether the webhook was already passed on. A repeat is not stored again."""
        await self.connection.execute(
            postgresql_insert(webhook_events)
            .values(event_id=event_id, event_type=event_type, payload=payload, received_at=now)
            .on_conflict_do_nothing()
        )
        statement = select(webhook_events.c.published_at).where(
            webhook_events.c.event_id == event_id
        )
        return (await self.connection.execute(statement)).scalar_one() is not None

    async def mark_published(self, event_id: str, now: datetime) -> None:
        await self.connection.execute(
            update(webhook_events)
            .where(webhook_events.c.event_id == event_id)
            .values(published_at=now)
        )


OPEN_FAILURE = exists().where(
    failed_messages.c.workflow_id == workflows.c.id, failed_messages.c.status == "open"
)
NEEDS_REVIEW = and_(workflows.c.status == "failed", ~OPEN_FAILURE).label("needs_manual_review")
LISTED_WORKFLOW = (
    workflows.c.id,
    workflows.c.order_id,
    workflows.c.status,
    workflows.c.outcome_reason,
    workflows.c.correlation_id,
    workflows.c.started_at,
    workflows.c.updated_at,
    workflows.c.finished_at,
    NEEDS_REVIEW,
)
LISTED_FAILURE = (
    *failed_messages.c,
    workflows.c.order_id,
)


class OperatorRepository:
    """What operators read and repair. Works inside one transaction."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.connection = connection

    async def _all(self, statement: Any) -> list[dict[str, Any]]:
        return [dict(row) for row in (await self.connection.execute(statement)).mappings()]

    async def list_workflows(
        self,
        limit: int,
        status: str | None = None,
        order_id: str | None = None,
        after: tuple[datetime, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Newest first."""
        statement = select(*LISTED_WORKFLOW)
        if status:
            statement = statement.where(workflows.c.status == status)
        if order_id:
            statement = statement.where(workflows.c.order_id == order_id)
        if after:
            position = tuple_(workflows.c.started_at, workflows.c.id)
            types = [workflows.c.started_at.type, workflows.c.id.type]
            statement = statement.where(position < tuple_(*after, types=types))
        order = (workflows.c.started_at.desc(), workflows.c.id.desc())
        return await self._all(statement.order_by(*order).limit(limit))

    async def get_workflow(self, workflow_id: str) -> dict[str, Any] | None:
        rows = await self._all(select(*LISTED_WORKFLOW).where(workflows.c.id == workflow_id))
        return rows[0] if rows else None

    async def list_steps(self, workflow_id: str) -> list[dict[str, Any]]:
        statement = (
            select(workflow_steps)
            .where(workflow_steps.c.workflow_id == workflow_id)
            .order_by(workflow_steps.c.started_at.asc().nulls_last(), workflow_steps.c.step)
        )
        return await self._all(statement)

    async def list_activity(self, workflow_id: str) -> list[dict[str, Any]]:
        statement = (
            select(activity_log)
            .where(activity_log.c.workflow_id == workflow_id)
            .order_by(activity_log.c.id)
        )
        return await self._all(statement)

    async def list_failed_messages(
        self,
        limit: int,
        status: str | None = None,
        workflow_id: str | None = None,
        after: tuple[datetime, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Newest first."""
        statement = select(*LISTED_FAILURE).select_from(
            failed_messages.outerjoin(workflows, workflows.c.id == failed_messages.c.workflow_id)
        )
        if status:
            statement = statement.where(failed_messages.c.status == status)
        if workflow_id:
            statement = statement.where(failed_messages.c.workflow_id == workflow_id)
        if after:
            position = tuple_(failed_messages.c.failed_at, failed_messages.c.id)
            types = [failed_messages.c.failed_at.type, failed_messages.c.id.type]
            statement = statement.where(position < tuple_(*after, types=types))
        order = (failed_messages.c.failed_at.desc(), failed_messages.c.id.desc())
        return await self._all(statement.order_by(*order).limit(limit))

    async def lock_failed_message(self, message_id: str) -> dict[str, Any] | None:
        statement = (
            select(*LISTED_FAILURE)
            .select_from(
                failed_messages.outerjoin(
                    workflows, workflows.c.id == failed_messages.c.workflow_id
                )
            )
            .where(failed_messages.c.id == message_id)
            .with_for_update(of=failed_messages)
        )
        rows = await self._all(statement)
        return rows[0] if rows else None

    async def mark_retried(self, message_id: str, operator: str, now: datetime) -> None:
        await self.connection.execute(
            update(failed_messages)
            .where(failed_messages.c.id == message_id)
            .values(status="retried", retried_at=now, retried_by=operator)
        )

    async def resume_workflow(self, workflow_id: str, now: datetime) -> None:
        """Return a failed workflow to the state it failed from. The reason is kept only while
        an order is being undone, because it says why."""
        is_undoing = workflows.c.failed_from == "compensating"
        await self.connection.execute(
            update(workflows)
            .where(workflows.c.id == workflow_id, workflows.c.status == "failed")
            .values(
                status=workflows.c.failed_from,
                outcome_reason=case((is_undoing, workflows.c.outcome_reason), else_=None),
                failed_from=None,
                finished_at=None,
                updated_at=now,
            )
        )

    async def count_by_status(self, since: datetime) -> tuple[dict[str, int], float | None]:
        """Workflows started since then: how many have each status, and the average time in
        milliseconds that completed ones took."""
        duration = func.extract("epoch", workflows.c.finished_at - workflows.c.started_at)
        is_completed = workflows.c.status == "completed"
        statement = (
            select(
                workflows.c.status,
                func.count().label("count"),
                func.avg(case((is_completed, duration))).label("seconds"),
            )
            .where(workflows.c.started_at >= since)
            .group_by(workflows.c.status)
        )
        rows = await self._all(statement)
        seconds = next((row["seconds"] for row in rows if row["status"] == "completed"), None)
        counts = {row["status"]: row["count"] for row in rows}
        return counts, None if seconds is None else float(seconds) * 1000

    async def count_problems(self) -> tuple[int, int]:
        """Open failed messages, and failed workflows that have none to retry."""
        open_messages = select(func.count()).where(failed_messages.c.status == "open")
        needs_review = select(func.count()).where(workflows.c.status == "failed", ~OPEN_FAILURE)
        first = (await self.connection.execute(open_messages)).scalar_one()
        second = (await self.connection.execute(needs_review)).scalar_one()
        return first, second


class EngineDatabase:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[EngineRepository]:
        async with self.engine.begin() as connection:
            yield EngineRepository(connection)

    @asynccontextmanager
    async def operator_transaction(self) -> AsyncIterator[OperatorRepository]:
        async with self.engine.begin() as connection:
            yield OperatorRepository(connection)
