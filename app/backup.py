"""Database backups: nightly, before every database upgrade or restore, and on demand.

Backups are complete copies of the SQLite database made with SQLite's own backup API, so
they're consistent even while the app is running. They live in data/backups/ (or
FC_BACKUP_DIR), with a copy of the key that unlocks the saved Google sign-ins
(data/secret.key) beside them. Each night's copy also goes to a USB stick when one is
plugged in and the family left that on.

"Save a copy to this device" downloads a zip of the database and the key, which restores
on a new device too. Restoring always backs up the current data first.

Run `uv run python -m app.backup` to make one by hand.
"""

import asyncio
import getpass
import io
import logging
import os
import re
import shutil
import sqlite3
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import Settings, get_settings

log = logging.getLogger(__name__)

NIGHTLY, MANUAL, BEFORE_UPGRADE, BEFORE_RESTORE = "nightly", "manual", "before-upgrade", "before-restore"
KEEP_BEFORE_UPGRADE = 5
NAME_RE = re.compile(r"^family-\d{4}-\d{2}-\d{2}-\d{6}-(nightly|manual|before-upgrade|before-restore)\.db$")
KEY_NAME = "secret.key"
USB_FOLDER = "Family Calendar Backups"
STALE_AFTER = timedelta(days=2)  # no backup for this long: Parents says so
MAX_UPLOAD = 200 * 1024 * 1024
SQLITE_HEADER = b"SQLite format 3\x00"


class RestoreError(Exception):
    """Something a parent should read: why that file can't be restored."""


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
    copy_key(source.parent / KEY_NAME, folder)
    log.info("Database backed up to %s", target)
    return target


def copy_key(key: Path, folder: Path) -> None:
    """Keep a copy of the key beside the backups (it only changes on a restore)."""
    if not key.is_file():
        return
    dest = folder / KEY_NAME
    data = key.read_bytes()
    if dest.is_file() and dest.read_bytes() == data:
        return
    dest.unlink(missing_ok=True)
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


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
    keep = KEEP_BEFORE_UPGRADE if kind in (BEFORE_UPGRADE, BEFORE_RESTORE) else keep
    for old in [b for b in list_backups(folder) if b.kind == kind][keep:]:
        old.path.unlink(missing_ok=True)


def find_backup(folder: Path, name: str) -> BackupFile | None:
    """Look a backup up by file name, only ever inside the backup folder."""
    if not NAME_RE.match(name):
        return None
    return next((b for b in list_backups(folder) if b.name == name), None)


# ---------- USB sticks ----------


def usb_drives() -> list[Path]:
    """Removable drives plugged in right now: on Windows by drive type, elsewhere the
    usual places a desktop or the Pi mounts them (/media/<user>/*, /run/media/<user>/*, /media/*)."""
    if os.name == "nt":
        import ctypes

        found, mask = [], ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            root = f"{chr(65 + i)}:\\"
            if mask >> i & 1 and i > 1 and ctypes.windll.kernel32.GetDriveTypeW(root) == 2:  # DRIVE_REMOVABLE
                found.append(Path(root))
        return found
    user = getpass.getuser()
    bases = [Path("/media") / user, Path("/run/media") / user, Path("/media")]
    found = []
    for base in bases:
        try:
            found += [p for p in sorted(base.iterdir()) if p.is_dir() and os.path.ismount(p) and p not in found]
        except OSError:
            continue
    return found


def usb_label(drive: Path) -> str:
    if os.name == "nt":
        import ctypes

        buf = ctypes.create_unicode_buffer(261)
        if ctypes.windll.kernel32.GetVolumeInformationW(str(drive), buf, 261, None, None, None, None, 0) and buf.value:
            return f"{buf.value} ({str(drive).rstrip(chr(92))})"
        return str(drive).rstrip("\\")
    return drive.name


def copy_to_usb(backup: Path, keep: int, drives: list[Path] | None = None) -> Path | None:
    """Copy one backup (and the key) to the first USB stick, keeping the newest `keep` there.
    Returns the folder on the stick, or None when no stick is plugged in or it failed."""
    drives = usb_drives() if drives is None else drives
    if not drives:
        return None
    folder = drives[0] / USB_FOLDER
    try:
        folder.mkdir(exist_ok=True)
        shutil.copyfile(backup, folder / backup.name)
        copy_key(backup.parent / KEY_NAME, folder)
        for old in [b for b in list_backups(folder) if b.kind == NIGHTLY][max(keep, 1):]:
            old.path.unlink(missing_ok=True)
    except OSError as e:
        log.warning("Couldn't copy the backup to the USB stick at %s: %s", drives[0], e)
        return None
    log.info("Backup copied to %s", folder)
    return folder


# ---------- Status, download, restore ----------


def status(settings: Settings, usb_on: bool, now: datetime | None = None) -> dict:
    """What the Backups pane shows: the newest backup, whether it's too old, and the stick."""
    now = (now or datetime.now()).replace(tzinfo=None)
    backups = [b for b in list_backups(backup_dir(settings)) if b.kind in (NIGHTLY, MANUAL)]
    last = backups[0] if backups else None
    drives = usb_drives()
    on_usb = list_backups(drives[0] / USB_FOLDER) if drives else []
    return {
        "last": last.created.isoformat(timespec="minutes") if last else None,
        "last_name": last.name if last else None,
        "stale": last is None or now - last.created > STALE_AFTER,
        "count": len(backups),
        "keep": settings.backup_keep,
        "usb_on": usb_on,
        "usb_drive": usb_label(drives[0]) if drives else None,
        "usb_last": on_usb[0].created.isoformat(timespec="minutes") if on_usb else None,
    }


def zip_backup(backup: Path) -> bytes:
    """A backup and its key in one zip, to keep somewhere else or restore on a new device."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(backup, backup.name)
        key = backup.parent / KEY_NAME
        if key.is_file():
            z.write(key, KEY_NAME)
    return out.getvalue()


def read_upload(data: bytes) -> tuple[bytes, bytes | None]:
    """A chosen file: a zip this app made (database + key), or a bare database file."""
    if len(data) > MAX_UPLOAD:
        raise RestoreError("That file is too big to be a backup.")
    if data.startswith(SQLITE_HEADER):
        return data, None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            dbs = [i for i in z.infolist() if i.filename.endswith(".db") and "/" not in i.filename]
            if len(dbs) != 1 or dbs[0].file_size > MAX_UPLOAD:
                raise RestoreError("That zip doesn't hold a calendar backup.")
            db = z.read(dbs[0])
            key = z.read(KEY_NAME) if KEY_NAME in z.namelist() else None
    except (zipfile.BadZipFile, KeyError):
        raise RestoreError("That isn't a calendar backup. Choose a file from Save a Copy, or a .db backup.")
    if not db.startswith(SQLITE_HEADER):
        raise RestoreError("That zip doesn't hold a calendar backup.")
    if key is not None and len(key) > 1024:
        raise RestoreError("That zip doesn't hold a calendar backup.")
    return db, key


def check_backup(path: Path) -> None:
    """A real, whole calendar database, or RestoreError."""
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        raise RestoreError("That backup is damaged and can't be restored.")
    if ok != "ok":
        raise RestoreError("That backup is damaged and can't be restored.")
    if not {"household", "member", "alembic_version"} <= tables:
        raise RestoreError("That file isn't a calendar backup.")


def restore(settings: Settings, source: Path, key: bytes | None = None, before: Callable[[], None] | None = None) -> Path:
    """Replace the family's data with a backup. Backs up the current data first and returns
    that safety copy. `before` runs just before the copy (the app closes its connections).
    A key from a zip replaces this device's key; the old one is kept beside it."""
    check_backup(source)
    db = database_file(settings.database_url)
    if db is None:
        raise RestoreError("This calendar doesn't keep its data in a file, so it can't restore.")
    folder = backup_dir(settings)
    safety = make_backup(settings.database_url, folder, BEFORE_RESTORE, keep=KEEP_BEFORE_UPGRADE)
    if before:
        before()
    src, dst = sqlite3.connect(f"file:{source}?mode=ro", uri=True), sqlite3.connect(db)
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()
    if key:
        current = db.parent / KEY_NAME
        if not current.is_file() or current.read_bytes() != key:
            if current.is_file():
                current.replace(current.with_name(f"{KEY_NAME}.before-restore-{datetime.now():%Y%m%d%H%M%S}"))
            fd = os.open(current, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(key)
    from app.migrate import (
        upgrade_database,  # an older backup gets this version's tables
    )

    upgrade_database(settings.database_url, folder)
    log.info("Restored the database from %s (the data before it is in %s)", source.name, safety.name)
    return safety


class BackupRunner:
    """Makes the nightly backup at settings.backup_hour (household time). If the computer
    was off then, makes one soon after starting instead. after_nightly(path) runs next
    (the USB copy and overnight updates)."""

    def __init__(self, settings: Settings, after_nightly: Callable[[Path], None] | None = None,
                 wanted: Callable[[], bool] | None = None):
        self.settings = settings
        self.after_nightly = after_nightly
        self.wanted = wanted or (lambda: True)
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
                if self.wanted() and self.due(datetime.now()):
                    path = await asyncio.to_thread(self.backup_now)
                    if self.after_nightly:
                        await asyncio.to_thread(self.after_nightly, path)
            except Exception:
                log.exception("Nightly backup failed")
            await asyncio.sleep(self.seconds_until_next(datetime.now(tz)) + 5)


if __name__ == "__main__":
    s = get_settings()
    print(make_backup(s.database_url, backup_dir(s), MANUAL, s.backup_keep))
