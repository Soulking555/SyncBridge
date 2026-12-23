"""Tables as the code uses them. The migrations create them; a test checks that both agree."""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()


def moment(name: str, nullable: bool = False) -> Column:
    return Column(name, DateTime(timezone=True), nullable=nullable)


def workflow_id(**options) -> Column:
    return Column(
        "workflow_id", Uuid(as_uuid=False), ForeignKey("workflows.id"), nullable=False, **options
    )


workflows = Table(
    "workflows",
    metadata,
    Column("id", Uuid(as_uuid=False), primary_key=True),
    Column("order_id", Uuid(as_uuid=False), nullable=False, unique=True),
    Column("customer_id", Uuid(as_uuid=False), nullable=False),
    Column("payment_id", Uuid(as_uuid=False)),
    Column("correlation_id", Uuid(as_uuid=False), nullable=False),
    Column("status", String(20), nullable=False),
    Column("failed_from", String(20)),
    Column("outcome_reason", String(64)),
    moment("awaiting_since", nullable=True),
    moment("started_at"),
    moment("updated_at"),
    moment("finished_at", nullable=True),
    CheckConstraint(
        "status IN ('in_progress', 'awaiting_payment', 'compensating', 'completed',"
        " 'cancelled', 'failed')",
        name="workflows_status_known",
    ),
)
Index("workflows_by_correlation", workflows.c.correlation_id)
Index("workflows_by_status", workflows.c.status, workflows.c.updated_at)
Index("workflows_newest_first", workflows.c.started_at.desc(), workflows.c.id)

workflow_steps = Table(
    "workflow_steps",
    metadata,
    workflow_id(primary_key=True),
    Column("step", String(32), primary_key=True),
    Column("status", String(16), nullable=False),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("last_error", String(500)),
    moment("started_at", nullable=True),
    moment("finished_at", nullable=True),
    CheckConstraint(
        "status IN ('pending', 'succeeded', 'failed')", name="workflow_steps_status_known"
    ),
)

activity_log = Table(
    "activity_log",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    workflow_id(),
    Column("step", String(32)),
    Column("target_service", String(32)),
    Column("outcome", String(16), nullable=False),
    Column("attempt", Integer, nullable=False),
    Column("duration_ms", Integer),
    Column("message", String(500), nullable=False),
    moment("created_at"),
    CheckConstraint(
        "outcome IN ('succeeded', 'retrying', 'failed', 'skipped')",
        name="activity_log_outcome_known",
    ),
)
Index("activity_log_by_workflow", activity_log.c.workflow_id, activity_log.c.id)
Index("activity_log_newest_first", activity_log.c.created_at.desc())

failed_messages = Table(
    "failed_messages",
    metadata,
    Column("id", Uuid(as_uuid=False), primary_key=True),
    Column("event_id", Uuid(as_uuid=False)),
    Column("workflow_id", Uuid(as_uuid=False), ForeignKey("workflows.id")),
    Column("source_queue", String(100), nullable=False),
    Column("body", Text, nullable=False),
    Column("error", String(500), nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("status", String(16), nullable=False),
    moment("failed_at"),
    moment("retried_at", nullable=True),
    Column("retried_by", String(100)),
    CheckConstraint("status IN ('open', 'retried')", name="failed_messages_status_known"),
)
Index("failed_messages_by_status", failed_messages.c.status, failed_messages.c.failed_at.desc())

webhook_events = Table(
    "webhook_events",
    metadata,
    Column("event_id", Uuid(as_uuid=False), primary_key=True),
    Column("event_type", String(32), nullable=False),
    Column("payload", JSONB, nullable=False),
    moment("received_at"),
    moment("published_at", nullable=True),
)
