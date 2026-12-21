"""Parent passcodes (hashing, lockout) and parent portal sessions."""

import hashlib
import math
import re
import secrets
import threading
from dataclasses import dataclass
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Member, ParentSession, Sitter
from app.timeutil import utcnow

SESSION_COOKIE = "fc_parent"
DEVICE_COOKIE = "fc_device"  # "wall" on the kiosk screen

PASSCODE_RE = re.compile(r"^\d{4,8}$")
FREE_ATTEMPTS = 5  # wrong tries allowed before lockouts start
BASE_LOCK_SECONDS = 30  # first lockout; doubles with each further wrong try
MAX_LOCK_SECONDS = 15 * 60
SESSION_MAX_AGE = timedelta(hours=12)  # even an active session ends after this

_hasher = PasswordHasher()


class PasscodeError(ValueError):
    pass


# Passcodes people try first. With 5 tries before a wait, these would open Parents for anyone.
COMMON_PASSCODES = {"1212", "1004", "2000", "2580", "0852", "6969", "1122", "1313", "4444", "7777",
                    "121212", "112233", "123123", "654321", "696969", "102030", "159753", "147258"}


def easy_to_guess(code: str) -> bool:
    """The same digit over and over (1111), a straight run (1234, 9876), or a common pick."""
    steps = {int(b) - int(a) for a, b in zip(code, code[1:])}
    return len(set(code)) == 1 or steps in ({1}, {-1}) or code in COMMON_PASSCODES


def validate_passcode(code: str, confirm: str | None = None) -> str:
    code = code.strip()
    if not PASSCODE_RE.fullmatch(code):
        raise PasscodeError("Passcodes must be 4 to 8 digits.")
    if easy_to_guess(code):
        raise PasscodeError("That one's too easy to guess. Try digits that aren't in a row or all the same.")
    if confirm is not None and confirm.strip() != code:
        raise PasscodeError("The two passcodes didn't match.")
    return code


def hash_passcode(code: str) -> str:
    return _hasher.hash(code)


def set_passcode(member: Member, code: str) -> None:
    member.passcode_hash = hash_passcode(code)
    member.failed_attempts = 0
    member.locked_until = None


@dataclass
class UnlockResult:
    ok: bool
    locked_seconds: int = 0  # > 0 when the parent is locked out
    attempts_left: int | None = None  # wrong tries left before a lockout


_one_at_a_time = threading.Lock()


def try_passcode(db: Session, who: Member | Sitter, code: str) -> UnlockResult:
    """Check a passcode and save the result before the next try is looked at. Guesses sent all
    at once would otherwise each see the same count of wrong tries and slip past the lockout."""
    with _one_at_a_time:
        db.commit()  # start afresh: see the count of wrong tries as saved by the try before this one
        db.refresh(who)
        result = check_passcode(who, code)
        db.commit()
    return result


def check_passcode(member: Member | Sitter, code: str) -> UnlockResult:
    """Check a passcode attempt (a parent's or a babysitter's) and update the lockout state. Caller commits."""
    now = utcnow()
    if member.locked_until and member.locked_until > now:
        return UnlockResult(False, locked_seconds=math.ceil((member.locked_until - now).total_seconds()))

    ok = False
    if member.passcode_hash:
        try:
            ok = _hasher.verify(member.passcode_hash, code)
        except (VerificationError, InvalidHashError):
            ok = False

    if ok:
        member.failed_attempts = 0
        member.locked_until = None
        if _hasher.check_needs_rehash(member.passcode_hash):
            member.passcode_hash = hash_passcode(code)
        return UnlockResult(True)

    member.failed_attempts += 1
    over = member.failed_attempts - FREE_ATTEMPTS
    if over >= 0:
        seconds = min(BASE_LOCK_SECONDS * 2 ** min(over, 10), MAX_LOCK_SECONDS)
        member.locked_until = now + timedelta(seconds=seconds)
        return UnlockResult(False, locked_seconds=seconds)
    return UnlockResult(False, attempts_left=FREE_ATTEMPTS - member.failed_attempts)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, member: Member, idle_minutes: int) -> str:
    """Create a portal session and return the token for the browser cookie."""
    now = utcnow()
    # Tidy up sessions that are long dead.
    db.execute(delete(ParentSession).where(ParentSession.last_seen_at < now - SESSION_MAX_AGE))
    token = secrets.token_urlsafe(32)
    db.add(ParentSession(token_hash=hash_token(token), member_id=member.id, idle_minutes=idle_minutes))
    db.commit()
    return token


def get_active_session(db: Session, token: str | None) -> ParentSession | None:
    """Return the session if it is still valid (and mark it as used); otherwise end it."""
    if not token:
        return None
    session = db.scalars(select(ParentSession).where(ParentSession.token_hash == hash_token(token))).first()
    if session is None:
        return None
    now = utcnow()
    expired = (
        now - session.last_seen_at > timedelta(minutes=session.idle_minutes)
        or now - session.created_at > SESSION_MAX_AGE
        or not session.member.active
        or not session.member.is_parent
    )
    if expired:
        db.delete(session)
        db.commit()
        return None
    session.last_seen_at = now
    db.commit()
    return session


def end_session(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(ParentSession).where(ParentSession.token_hash == hash_token(token)))
        db.commit()


def end_member_sessions(db: Session, member_id: int) -> None:
    db.execute(delete(ParentSession).where(ParentSession.member_id == member_id))
