"""Babysitter logins: each sitter has their own passcode (checked and locked out exactly like
a parent's, see app/security.py) and gets a session that opens only the babysitter page."""

import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Household, Sitter, SitterSession
from app.security import SESSION_MAX_AGE, hash_token
from app.timeutil import utcnow

SITTER_COOKIE = "fc_sitter"


def usable_sitters(db: Session) -> list[Sitter]:
    now = utcnow()
    return [s for s in db.scalars(select(Sitter).order_by(Sitter.name)) if s.usable(now) and s.passcode_hash]


def all_sitters(db: Session) -> list[Sitter]:
    return list(db.scalars(select(Sitter).order_by(Sitter.name)))


def start_sitter_session(db: Session, sitter: Sitter, idle_minutes: int) -> str:
    now = utcnow()
    db.execute(delete(SitterSession).where(SitterSession.last_seen_at < now - SESSION_MAX_AGE))
    token = secrets.token_urlsafe(32)
    db.add(SitterSession(token_hash=hash_token(token), sitter_id=sitter.id, idle_minutes=idle_minutes))
    sitter.last_unlocked_at = now
    db.commit()
    return token


def get_sitter_session(db: Session, token: str | None) -> SitterSession | None:
    """The session if it's still good: not idle too long, not too old, and the sitter's code
    still on and not past its end time. Otherwise it's ended."""
    if not token:
        return None
    session = db.scalars(select(SitterSession).where(SitterSession.token_hash == hash_token(token))).first()
    if session is None:
        return None
    now = utcnow()
    if (
        now - session.last_seen_at > timedelta(minutes=session.idle_minutes)
        or now - session.created_at > SESSION_MAX_AGE
        or not session.sitter.usable(now)
    ):
        db.delete(session)
        db.commit()
        return None
    session.last_seen_at = now
    db.commit()
    return session


def end_sitter_session(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(SitterSession).where(SitterSession.token_hash == hash_token(token)))
        db.commit()


def end_sitter_sessions(db: Session, sitter_id: int) -> None:
    db.execute(delete(SitterSession).where(SitterSession.sitter_id == sitter_id))


def tonight_note(household: Household, now: datetime) -> str | None:
    if household.tonight_note and household.tonight_note_until and now < household.tonight_note_until:
        return household.tonight_note
    return None
