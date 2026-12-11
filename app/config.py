"""App settings, read from environment variables (prefix FC_) or a .env file."""

import os
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def system_timezone() -> str:
    """This computer's timezone (as set in Linux / Raspberry Pi OS), or UTC if unknown."""
    candidates = []
    try:
        candidates.append(Path("/etc/timezone").read_text().strip())
    except OSError:
        pass
    target = os.path.realpath("/etc/localtime")
    if "zoneinfo/" in target:
        candidates.append(target.split("zoneinfo/", 1)[1])
    for name in candidates:
        try:
            ZoneInfo(name)
            return name
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return "UTC"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FC_", env_file=PROJECT_ROOT / ".env", extra="ignore")

    database_url: str = f"sqlite:///{PROJECT_ROOT / 'data' / 'family.db'}"
    household_name: str = "Our Family"
    # Defaults to this computer's timezone; set FC_TIMEZONE to override.
    timezone: str = Field(default_factory=system_timezone)
    # Parent portal locks itself after this many idle minutes.
    portal_idle_minutes_wall: int = 2
    portal_idle_minutes_other: int = 15

    # Google Calendar (see docs/google-setup.md). Sync is off until a client ID is set.
    google_client_id: str = ""
    google_client_secret: str = ""
    # The address Google sends people back to after they sign in. Must match the
    # redirect URI registered with Google: {public_url}/portal/google/callback
    public_url: str = "http://localhost:8000"
    google_sync_minutes: int = 5  # 0 turns off background sync (tests)

    # Backups (see app/backup.py). Empty backup_dir means data/backups next to the database.
    backup_dir: str = ""
    backup_keep: int = 14  # nightly copies to keep; 0 turns nightly backups off
    backup_hour: int = 3  # 3 AM

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
