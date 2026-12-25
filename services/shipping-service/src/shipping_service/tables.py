"""Tables as the code uses them. The migrations create them; a test checks that both agree."""

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    Table,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()


def moment(name: str, nullable: bool = False) -> Column:
    return Column(name, DateTime(timezone=True), nullable=nullable)


shipments = Table(
    "shipments",
    metadata,
    Column("id", Uuid(as_uuid=False), primary_key=True),
    # The durable key: one shipment per order, however often it is asked for.
    Column("order_id", Uuid(as_uuid=False), nullable=False, unique=True),
    Column("customer_id", Uuid(as_uuid=False), nullable=False),
    Column("tracking_number", String(16), nullable=False, unique=True),
    Column("status", String(16), nullable=False),
    moment("next_change_at", nullable=True),
    Column("correlation_id", Uuid(as_uuid=False), nullable=False),
    moment("created_at"),
    moment("updated_at"),
    moment("packed_at", nullable=True),
    moment("shipped_at", nullable=True),
    moment("delivered_at", nullable=True),
    CheckConstraint(
        "status IN ('preparing', 'packed', 'shipped', 'delivered')",
        name="shipments_status_known",
    ),
)
Index(
    "shipments_to_move",
    shipments.c.next_change_at,
    postgresql_where=text("status != 'delivered'"),
)

shipment_events = Table(
    "shipment_events",
    metadata,
    Column("event_id", Uuid(as_uuid=False), primary_key=True),
    Column("shipment_id", Uuid(as_uuid=False), ForeignKey("shipments.id"), nullable=False),
    Column("payload", JSONB, nullable=False),
    moment("created_at"),
    moment("published_at", nullable=True),
)
Index(
    "shipment_events_to_publish",
    shipment_events.c.created_at,
    postgresql_where=text("published_at IS NULL"),
)
