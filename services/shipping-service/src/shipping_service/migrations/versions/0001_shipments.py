"""Create shipments and their events.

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
        "shipments",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("order_id", sa.Uuid, nullable=False, unique=True),
        sa.Column("customer_id", sa.Uuid, nullable=False),
        sa.Column("tracking_number", sa.String(16), nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("next_change_at", sa.DateTime(timezone=True)),
        sa.Column("correlation_id", sa.Uuid, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("packed_at", sa.DateTime(timezone=True)),
        sa.Column("shipped_at", sa.DateTime(timezone=True)),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('preparing', 'packed', 'shipped', 'delivered')",
            name="shipments_status_known",
        ),
    )
    op.create_index(
        "shipments_to_move",
        "shipments",
        ["next_change_at"],
        postgresql_where=sa.text("status != 'delivered'"),
    )
    op.create_table(
        "shipment_events",
        sa.Column("event_id", sa.Uuid, primary_key=True),
        sa.Column("shipment_id", sa.Uuid, sa.ForeignKey("shipments.id"), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "shipment_events_to_publish",
        "shipment_events",
        ["created_at"],
        postgresql_where=sa.text("published_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("shipment_events")
    op.drop_table("shipments")
