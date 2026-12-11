"""Database backups: nightly, before every database upgrade, and on demand.

Backups are complete copies of the SQLite database made with SQLite's own backup API, so
they're consistent even while the app is running. They live in data/backups/ (or
FC_BACKUP_DIR). The Google sign-in key (data/secret.key) is NOT inside them: restoring a
backup on the same device keeps Google connected; on a new device, copy secret.key too or
reconnect Google.

Run `uv run python -m app.backup` to make one by hand.
"""

import asyncio
import logging
import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import Settings, get_settings

log = logging.getLogger(__name__)

NIGHTLY, MANUAL, BEFORE_UPGRADE = "nightly", "manual", "before-upgrade"
KEEP_BEFORE_UPGRADE = 5
NAME_RE = re.compile(r"^family-\d{4}-\d{2}-\d{2}-\d{6}-(nightly|manual|before-upgrade)\.db$")


@dataclass
class BackupFile:
    path: Path
    kind: str
    created: datetime  # local time of the computer, from the file name
    size: int

    @property
    def name(self) -> str:
        return self.path.name


def database_file(database_url: str) -> Path | None:
    if database_url.startswith("sqlite:///"):
        return Path(database_url.removeprefix("sqlite:///"))
    return None


def backup_dir(settings: Settings) -> Path:
    if settings.backup_dir:
        return Path(settings.backup_dir)
    db = database_file(settings.database_url)
    return (db.parent if db else Path("data")) / "backups"


def make_backup(database_url: str, folder: Path, kind: str, keep: int) -> Path:
    """Copy the database into folder, then delete the oldest of this kind beyond `keep`."""
    source = database_file(database_url)
    if source is None or not source.exists():
        raise FileNotFoundError(f"No database file at {source}")
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)  # family data: only this user
    when = datetime.now()
    target = folder / f"family-{when:%Y-%m-%d-%H%M%S}-{kind}.db"
    while target.exists():  # two in the same second: use the next second's name
        when += timedelta(seconds=1)
        target = folder / f"family-{when:%Y-%m-%d-%H%M%S}-{kind}.db"
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    src = sqlite3.connect(source)
    dst = sqlite3.connect(target)
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()
    prune(folder, kind, keep)
    log.info("Database backed up to %s", target)
    return target


def list_backups(folder: Path) -> list[BackupFile]:
    if not folder.is_dir():
        return []
    found = []
    for p in folder.iterdir():
        m = NAME_RE.match(p.name)
        if not m or not p.is_file():
            continue
        created = datetime.strptime(p.name[len("family-") : len("family-") + 17], "%Y-%m-%d-%H%M%S")
        found.append(BackupFile(p, m.group(1), created, p.stat().st_size))
    return sorted(found, key=lambda b: (b.created, b.name), reverse=True)


def prune(folder: Path, kind: str, keep: int) -> None:
    keep = KEEP_BEFORE_UPGRADE if kind == BEFORE_UPGRADE else keep
    for old in [b for b in list_backups(folder) if b.kind == kind][keep:]:
        old.path.unlink(missing_ok=True)


def find_backup(folder: Path, name: str) -> BackupFile | None:
    """Look a backup up by file name, only ever inside the backup folder."""
    if not NAME_RE.match(name):
        return None
    return next((b for b in list_backups(folder) if b.name == name), None)


class BackupRunner:
    """Makes the nightly backup at settings.backup_hour (household time). If the computer
    was off then, makes one soon after starting instead."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self.settings.backup_keep <= 0 or database_file(self.settings.database_url) is None:
            return
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def due(self, now: datetime) -> bool:
        """True if no nightly backup was made in the last 24 hours."""
        nightly = [b for b in list_backups(backup_dir(self.settings)) if b.kind == NIGHTLY]
        return not nightly or now.replace(tzinfo=None) - nightly[0].created > timedelta(hours=24)

    def seconds_until_next(self, now: datetime) -> float:
        nxt = now.replace(hour=self.settings.backup_hour, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        return (nxt - now).total_seconds()

    def backup_now(self) -> Path:
        return make_backup(self.settings.database_url, backup_dir(self.settings), NIGHTLY, self.settings.backup_keep)

    async def _run(self) -> None:
        tz = ZoneInfo(self.settings.timezone)
        await asyncio.sleep(60)  # let startup (and any upgrade) settle
        while True:
            try:
                if self.due(datetime.now()):
                    await asyncio.to_thread(self.backup_now)
            except Exception:
                log.exception("Nightly backup failed")
            await asyncio.sleep(self.seconds_until_next(datetime.now(tz)) + 5)


if __name__ == "__main__":
    s = get_settings()
    print(make_backup(s.database_url, backup_dir(s), MANUAL, s.backup_keep))
