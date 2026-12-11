"""Run Alembic migrations from code, so the app upgrades its own database on startup."""

from alembic import command
from alembic.config import Config

from app.config import PROJECT_ROOT


def upgrade_database(database_url: str) -> None:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")
