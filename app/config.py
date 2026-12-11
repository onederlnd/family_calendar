"""App settings, read from environment variables (prefix FC_) or a .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FC_", env_file=PROJECT_ROOT / ".env", extra="ignore")

    database_url: str = f"sqlite:///{PROJECT_ROOT / 'data' / 'family.db'}"
    household_name: str = "Our Family"
    timezone: str = "America/New_York"
    # Parent portal locks itself after this many idle minutes.
    portal_idle_minutes_wall: int = 2
    portal_idle_minutes_other: int = 15


@lru_cache
def get_settings() -> Settings:
    return Settings()
