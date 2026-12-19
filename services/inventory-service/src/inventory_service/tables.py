"""Tables as the code uses them. The migrations create them; a test checks that both agree."""

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()


def moment(name: str) -> Column:
    return Column(name, DateTime(timezone=True), nullable=False)


products = Table(
    "products",
    metadata,
    Column("sku", String(64), primary_key=True),
    Column("name", String(200), nullable=False),
    Column("unit_price_minor", BigInteger, nullable=False),
    Column("currency", CHAR(3), nullable=False),
    Column("is_active", Boolean, nullable=False, server_default=text("true")),
    moment("created_at"),
    moment("updated_at"),
    CheckConstraint("unit_price_minor >= 0", name="products_price_not_negative"),
)

stock_levels = Table(
    "stock_levels",
    metadata,
    Column("sku", String(64), ForeignKey("products.sku"), primary_key=True),
    Column("on_hand", Integer, nullable=False),
    Column("reorder_level", Integer, nullable=False, server_default=text("0")),
    moment("updated_at"),
    CheckConstraint("on_hand >= 0", name="stock_levels_on_hand_not_negative"),
    CheckConstraint("reorder_level >= 0", name="stock_levels_reorder_level_not_negative"),
)

stock_deductions = Table(
    "stock_deductions",
    metadata,
    Column("order_id", Uuid(as_uuid=False), primary_key=True),
    Column("items", JSONB, nullable=False),
    Column("status", String(16), nullable=False),
    Column("rejection_details", JSONB),
    moment("created_at"),
    CheckConstraint("status IN ('applied', 'rejected')", name="stock_deductions_status_known"),
)

stock_movements = Table(
    "stock_movements",
    metadata,
    Column("id", Uuid(as_uuid=False), primary_key=True),
    Column("sku", String(64), ForeignKey("products.sku"), nullable=False),
    Column("quantity_delta", Integer, nullable=False),
    Column("reason", String(32), nullable=False),
    Column("reference", String(100), nullable=False),
    moment("created_at"),
    UniqueConstraint("sku", "reason", "reference", name="stock_movements_once_per_reference"),
    CheckConstraint("quantity_delta <> 0", name="stock_movements_not_zero"),
    CheckConstraint(
        "reason IN ('initial', 'restock', 'correction', 'order')",
        name="stock_movements_reason_known",
    ),
)
Index("stock_movements_newest_first", stock_movements.c.sku, stock_movements.c.created_at.desc())
