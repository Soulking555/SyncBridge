"""Alembic runs this file to apply migrations."""

from payment_service.tables import metadata
from syncbridge_common.postgres import run_migrations

run_migrations(metadata)
