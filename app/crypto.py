"""Encryption for secrets stored in the database (Google tokens).

The key lives in a file next to the database (data/secret.key), created on first use and
readable only by this user. It is git-ignored along with the rest of data/. Losing it only
means family members have to reconnect their Google accounts.
"""

import os
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.config import Settings

__all__ = ["InvalidToken", "fernet_for"]


def key_path(settings: Settings) -> Path:
    if settings.database_url.startswith("sqlite:///"):
        return Path(settings.database_url.removeprefix("sqlite:///")).parent / "secret.key"
    return Path("data") / "secret.key"


@lru_cache
def _fernet(path: str) -> Fernet:
    p = Path(path)
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(Fernet.generate_key())
    return Fernet(p.read_bytes().strip())


def fernet_for(settings: Settings) -> Fernet:
    return _fernet(str(key_path(settings)))
