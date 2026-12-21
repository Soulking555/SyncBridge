"""Alembic runs this file to apply migrations."""

from integration_engine.tables import metadata
from syncbridge_common.postgres import run_migrations

run_migrations(metadata)
