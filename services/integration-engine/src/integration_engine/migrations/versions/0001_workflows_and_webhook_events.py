"""Create workflows, their steps and activity, and received webhooks.

Written out in full rather than using tables.py, so later changes there cannot alter it.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflows",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("order_id", sa.Uuid, nullable=False, unique=True),
        sa.Column("customer_id", sa.Uuid, nullable=False),
        sa.Column("payment_id", sa.Uuid),
        sa.Column("correlation_id", sa.Uuid, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("failed_from", sa.String(20)),
        sa.Column("outcome_reason", sa.String(64)),
        sa.Column("awaiting_since", sa.DateTime(timezone=True)),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('in_progress', 'awaiting_payment', 'compensating', 'completed',"
            " 'cancelled', 'failed')",
            name="workflows_status_known",
        ),
    )
    op.create_index("workflows_by_correlation", "workflows", ["correlation_id"])
    op.create_index("workflows_by_status", "workflows", ["status", "updated_at"])
    op.create_index("workflows_newest_first", "workflows", [sa.text("started_at DESC"), "id"])
    op.create_table(
        "workflow_steps",
        sa.Column("workflow_id", sa.Uuid, sa.ForeignKey("workflows.id"), primary_key=True),
        sa.Column("step", sa.String(32), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.String(500)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('pending', 'succeeded', 'failed')", name="workflow_steps_status_known"
        ),
    )
    op.create_table(
        "activity_log",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("workflow_id", sa.Uuid, sa.ForeignKey("workflows.id"), nullable=False),
        sa.Column("step", sa.String(32)),
        sa.Column("target_service", sa.String(32)),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("duration_ms", sa.Integer),
        sa.Column("message", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('succeeded', 'retrying', 'failed', 'skipped')",
            name="activity_log_outcome_known",
        ),
    )
    op.create_index("activity_log_by_workflow", "activity_log", ["workflow_id", "id"])
    op.create_index("activity_log_newest_first", "activity_log", [sa.text("created_at DESC")])
    op.create_table(
        "webhook_events",
        sa.Column("event_id", sa.Uuid, primary_key=True),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    op.drop_table("webhook_events")
    op.drop_table("activity_log")
    op.drop_table("workflow_steps")
    op.drop_table("workflows")
