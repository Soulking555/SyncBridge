"""Add the tracking number, for shipping emails (M12)."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notifications", sa.Column("tracking_number", sa.String(32)))


def downgrade() -> None:
    op.drop_column("notifications", "tracking_number")
