"""Database models. Chores and the money ledger arrive in later steps."""

from datetime import date, datetime

from sqlalchemy import Boolean, Column, Date, ForeignKey, Integer, String, Table, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.timeutil import UTCDateTime, utcnow

PARENT = "parent"
KID = "kid"

# Member colors. All are dark enough for white text on them.
COLORS: list[tuple[str, str]] = [
    ("#2f6f5e", "Green"),
    ("#2563eb", "Blue"),
    ("#7c3aed", "Purple"),
    ("#db2777", "Pink"),
    ("#dc2626", "Red"),
    ("#ea580c", "Orange"),
    ("#a16207", "Gold"),
    ("#0e7490", "Teal"),
    ("#4b5563", "Gray"),
]
COLOR_VALUES = {hex_ for hex_, _ in COLORS}


class Household(Base):
    __tablename__ = "household"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # Goes up by one whenever family data changes; the wall polls it to know when to refresh.
    data_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    members: Mapped[list["Member"]] = relationship(back_populates="household")


class Member(Base):
    __tablename__ = "member"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(40))
    color: Mapped[str] = mapped_column(String(7))
    role: Mapped[str] = mapped_column(String(10))  # PARENT or KID
    # Parents only. Argon2 hash; the passcode itself is never stored.
    passcode_hash: Mapped[str | None] = mapped_column(String(255), default=None)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    # Removed members are deactivated rather than deleted, so their chore and
    # money history (later steps) stays intact.
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    household: Mapped[Household] = relationship(back_populates="members")

    @property
    def is_parent(self) -> bool:
        return self.role == PARENT

    @property
    def initial(self) -> str:
        return self.name[:1].upper()


class ParentSession(Base):
    """An unlocked parent portal. The browser holds a random token; we store only its hash."""

    __tablename__ = "parent_session"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("member.id", ondelete="CASCADE"))
    idle_minutes: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    member: Mapped[Member] = relationship(lazy="joined")


event_members = Table(
    "event_member",
    Base.metadata,
    Column("event_id", ForeignKey("event.id", ondelete="CASCADE"), primary_key=True),
    Column("member_id", ForeignKey("member.id", ondelete="CASCADE"), primary_key=True),
)


class Event(Base):
    """A calendar event.

    Timed events use starts_at/ends_at (UTC instants). All-day events use
    start_date/end_date, where end_date is *exclusive* (the day after the last day),
    which is how Google Calendar stores them too.
    """

    __tablename__ = "event"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(200), default=None)
    notes: Mapped[str | None] = mapped_column(Text, default=None)
    all_day: Mapped[bool] = mapped_column(Boolean, default=False)
    starts_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None, index=True)
    ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    start_date: Mapped[date | None] = mapped_column(Date, default=None, index=True)
    end_date: Mapped[date | None] = mapped_column(Date, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    # No members means the event is for everyone.
    members: Mapped[list[Member]] = relationship(
        secondary=event_members, lazy="selectin", order_by=lambda: (Member.sort_order, Member.id)
    )
