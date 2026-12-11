from logging.config import fileConfig

from alembic import context

from app import models  # noqa: F401  (registers tables on Base.metadata)
from app.config import get_settings
from app.db import Base, make_engine
from app.timeutil import UTCDateTime

config = context.config

# Logging setup only when run from the alembic CLI; the app configures its own.
if config.config_file_name is not None and not config.attributes.get("skip_logging"):
    if context.config.cmd_opts is not None:
        fileConfig(config.config_file_name)

if not config.get_main_option("sqlalchemy.url"):
    config.set_main_option("sqlalchemy.url", get_settings().database_url)

target_metadata = Base.metadata


def render_item(type_, obj, autogen_context):
    # UTCDateTime is stored as a plain DATETIME; write it that way in migrations so
    # migration files don't depend on app code.
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime()"
    return False


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
        render_item=render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # make_engine creates the data folder and applies the SQLite settings the app uses.
    connectable = make_engine(config.get_main_option("sqlalchemy.url"), foreign_keys=False)
    with connectable.connect() as connection:
        # render_as_batch: SQLite can't ALTER most columns; batch mode rebuilds tables instead.
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            render_item=render_item,
        )
        with context.begin_transaction():
            context.run_migrations()
            # Rebuilt tables must still be consistent before we commit.
            problems = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            if problems:
                raise RuntimeError(f"Migration left broken references: {problems[:5]}")
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
