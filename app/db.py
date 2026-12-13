"""Database engine, session factory and the declarative base for models."""

import os
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def make_engine(database_url: str, foreign_keys: bool = True) -> Engine:
    """foreign_keys=False is for migrations: rebuilding a table must not cascade-delete
    the rows that point at it."""
    if database_url.startswith("sqlite:///"):
        db_path = Path(database_url.removeprefix("sqlite:///"))
        db_path.parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(database_url, connect_args={"check_same_thread": False})

    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute(f"PRAGMA foreign_keys={'ON' if foreign_keys else 'OFF'}")
            # WAL lets the web app read while the calendar sync job writes,
            # and is gentler on SD cards.
            cur.execute("PRAGMA journal_mode=WAL")
            # The background sync and web requests both write; wait for each other briefly.
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()
            # Let SQLAlchemy control transactions (Python's sqlite3 module otherwise skips
            # them for schema changes), so a failed migration is undone completely.
            # https://docs.sqlalchemy.org/en/20/dialects/sqlite.html#serializable-isolation-savepoints-transactional-ddl
            dbapi_conn.isolation_level = None

        @event.listens_for(engine, "begin")
        def _sqlite_begin(conn):
            conn.exec_driver_sql("BEGIN")

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def session_dependency(factory: sessionmaker[Session]):
    def get_db() -> Iterator[Session]:
        with factory() as session:
            yield session

    return get_db


def keep_private(db_file: Path) -> None:
    """Only this user can read the database (the family's details) and secret.key (which
    unlocks Google sign-ins), and only this user can open the data folder they're in. Linux and
    Mac; on Windows a user's own folders are private already."""
    if os.name == "nt":
        return
    folder = db_file.parent
    targets = [(db_file, 0o600), (folder / "secret.key", 0o600)]
    targets += [(Path(f"{db_file}{end}"), 0o600) for end in ("-wal", "-shm")]
    if folder.name == "data":  # the app's own folder (not, say, a home folder someone pointed it at)
        targets.append((folder, 0o700))
    for path, mode in targets:
        try:
            if path.exists():
                path.chmod(mode)
        except OSError:
            pass  # someone else's file, or a read-only disk: leave it as it is
