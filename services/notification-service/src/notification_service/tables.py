"""Tables as the code uses them. The migrations create them; a test checks that both agree."""

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    Uuid,
    text,
)

metadata = MetaData()


def moment(name: str, nullable: bool = False) -> Column:
    return Column(name, DateTime(timezone=True), nullable=nullable)


notifications = Table(
    "notifications",
    metadata,
    Column("id", Uuid(as_uuid=False), primary_key=True),
    Column("order_id", Uuid(as_uuid=False), nullable=False),
    Column("customer_id", Uuid(as_uuid=False), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("total_minor", BigInteger, nullable=False),
    Column("currency", CHAR(3), nullable=False),
    Column("reason", String(64)),
    Column("refunded", Boolean, nullable=False),
    Column("tracking_number", String(32)),
    Column("status", String(16), nullable=False),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    moment("next_attempt_at", nullable=True),
    Column("last_error", String(200)),
    Column("correlation_id", Uuid(as_uuid=False), nullable=False),
    moment("created_at"),
    moment("sent_at", nullable=True),
    # The durable key that makes a repeated request send nothing more.
    UniqueConstraint("order_id", "kind", name="notifications_one_per_kind"),
    CheckConstraint(
        "status IN ('pending', 'sent', 'exhausted')", name="notifications_status_known"
    ),
)
Index(
    "notifications_to_send",
    notifications.c.next_attempt_at,
    postgresql_where=text("status = 'pending'"),
)
