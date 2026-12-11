"""Run Alembic migrations from code, so the app upgrades its own database on startup.
Before changing an existing database, it makes a backup copy."""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from app.config import PROJECT_ROOT
from app.db import make_engine

log = logging.getLogger(__name__)


def _config(database_url: str) -> Config:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def needs_upgrade(database_url: str, cfg: Config) -> bool:
    """True if this database already has data and is behind the code."""
    engine = make_engine(database_url)
    try:
        with engine.connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()
    return current is not None and current != ScriptDirectory.from_config(cfg).get_current_head()


def upgrade_database(database_url: str, backup_folder: Path | None = None) -> None:
    from app.backup import BEFORE_UPGRADE, database_file, make_backup

    cfg = _config(database_url)
    db = database_file(database_url)
    if db is not None and db.exists() and needs_upgrade(database_url, cfg):
        folder = backup_folder or db.parent / "backups"
        path = make_backup(database_url, folder, BEFORE_UPGRADE, keep=0)
        log.info("Backed up the database before upgrading it: %s", path)
    command.upgrade(cfg, "head")
