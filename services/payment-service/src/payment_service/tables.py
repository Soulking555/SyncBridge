"""Tables as the code uses them. The migrations create them; a test checks that both agree."""

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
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


payments = Table(
    "payments",
    metadata,
    Column("id", Uuid(as_uuid=False), primary_key=True),
    Column("order_id", Uuid(as_uuid=False), nullable=False, unique=True),
    Column("amount_minor", BigInteger, nullable=False),
    Column("currency", CHAR(3), nullable=False),
    Column("payment_token", String(32), nullable=False),
    Column("status", String(16), nullable=False),
    Column("failure_code", String(64)),
    moment("settle_after"),
    Column("correlation_id", Uuid(as_uuid=False), nullable=False),
    moment("created_at"),
    moment("updated_at"),
    moment("refunded_at", nullable=True),
    CheckConstraint("amount_minor > 0", name="payments_amount_positive"),
    CheckConstraint(
        "status IN ('pending', 'succeeded', 'failed', 'refunded')", name="payments_status_known"
    ),
)
Index(
    "payments_to_settle",
    payments.c.settle_after,
    postgresql_where=text("status = 'pending'"),
)

webhook_deliveries = Table(
    "webhook_deliveries",
    metadata,
    Column("event_id", Uuid(as_uuid=False), primary_key=True),
    Column("payment_id", Uuid(as_uuid=False), ForeignKey("payments.id"), nullable=False),
    Column("event_type", String(32), nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("status", String(16), nullable=False),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    moment("next_attempt_at", nullable=True),
    Column("last_response_code", Integer),
    moment("created_at"),
    moment("delivered_at", nullable=True),
    CheckConstraint(
        "status IN ('pending', 'delivered', 'exhausted', 'suppressed')",
        name="webhook_deliveries_status_known",
    ),
)
Index(
    "webhook_deliveries_to_send",
    webhook_deliveries.c.next_attempt_at,
    postgresql_where=text("status = 'pending'"),
)
