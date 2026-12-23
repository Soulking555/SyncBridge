"""Create the record of messages that could not be processed."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "failed_messages",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("event_id", sa.Uuid),
        sa.Column("workflow_id", sa.Uuid, sa.ForeignKey("workflows.id")),
        sa.Column("source_queue", sa.String(100), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("error", sa.String(500), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retried_at", sa.DateTime(timezone=True)),
        sa.Column("retried_by", sa.String(100)),
        sa.CheckConstraint("status IN ('open', 'retried')", name="failed_messages_status_known"),
    )
    op.create_index(
        "failed_messages_by_status", "failed_messages", ["status", sa.text("failed_at DESC")]
    )


def downgrade() -> None:
    op.drop_table("failed_messages")
