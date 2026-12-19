"""Create products, stock levels, stock deductions and stock movements.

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
        "products",
        sa.Column("sku", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("unit_price_minor", sa.BigInteger, nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("unit_price_minor >= 0", name="products_price_not_negative"),
    )
    op.create_table(
        "stock_levels",
        sa.Column("sku", sa.String(64), sa.ForeignKey("products.sku"), primary_key=True),
        sa.Column("on_hand", sa.Integer, nullable=False),
        sa.Column("reorder_level", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("on_hand >= 0", name="stock_levels_on_hand_not_negative"),
        sa.CheckConstraint("reorder_level >= 0", name="stock_levels_reorder_level_not_negative"),
    )
    op.create_table(
        "stock_deductions",
        sa.Column("order_id", sa.Uuid, primary_key=True),
        sa.Column("items", JSONB, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("rejection_details", JSONB),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('applied', 'rejected')", name="stock_deductions_status_known"
        ),
    )
    op.create_table(
        "stock_movements",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("sku", sa.String(64), sa.ForeignKey("products.sku"), nullable=False),
        sa.Column("quantity_delta", sa.Integer, nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("reference", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "sku", "reason", "reference", name="stock_movements_once_per_reference"
        ),
        sa.CheckConstraint("quantity_delta <> 0", name="stock_movements_not_zero"),
        sa.CheckConstraint(
            "reason IN ('initial', 'restock', 'correction', 'order')",
            name="stock_movements_reason_known",
        ),
    )
    op.create_index(
        "stock_movements_newest_first", "stock_movements", ["sku", sa.text("created_at DESC")]
    )


def downgrade() -> None:
    for table in ("stock_movements", "stock_deductions", "stock_levels", "products"):
        op.drop_table(table)
