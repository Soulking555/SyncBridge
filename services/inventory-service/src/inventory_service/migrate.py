"""Creates and changes the database tables."""

from pathlib import Path

from alembic import command
from alembic.config import Config


def get_config(database_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    config.set_main_option("path_separator", "os")
    config.attributes["database_url"] = database_url
    return config


def upgrade(database_url: str, revision: str = "head") -> None:
    """Safe to repeat: finished migrations are skipped."""
    command.upgrade(get_config(database_url), revision)


def downgrade(database_url: str, revision: str) -> None:
    command.downgrade(get_config(database_url), revision)
