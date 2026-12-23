"""Stores workflows, their activity and received webhooks in PostgreSQL."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from sqlalchemy import case, insert, select, update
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


class EngineDatabase:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[EngineRepository]:
        async with self.engine.begin() as connection:
            yield EngineRepository(connection)
