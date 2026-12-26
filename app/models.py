"""Database models."""

from datetime import date, datetime
from urllib.parse import quote

from sqlalchemy import Boolean, Column, Date, Float, ForeignKey, Integer, String, Table, Text, UniqueConstraint
from sqlalchemy import false as sa_false
from sqlalchemy import true as sa_true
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
    ("#eab308", "Yellow"),  # light: shown with dark lettering (see css/wall-device.css)
    ("#a16207", "Gold"),
    ("#0e7490", "Teal"),
    ("#4b5563", "Gray"),
]
COLOR_VALUES = {hex_ for hex_, _ in COLORS}

# Pictures a family member can pick to show instead of their initial.
AVATARS: list[str] = [
    "🐶", "🐱", "🐰", "🦊", "🐻", "🐼", "🐨", "🐯", "🦁", "🐸", "🐵", "🐧",
    "🦄", "🐢", "🐙", "🐟", "🦋", "🐝", "🦖", "🐳", "🌻", "🌈", "⭐", "☀️",
    "🌙", "🍕", "🍓", "⚽", "🏀", "🎸", "🚀", "🎨",
]

# Drawn pictures (app/static/avatars/<name>.svg), for animals emoji don't have.
# Saved as "img:<name>".
AVATAR_IMAGES: dict[str, str] = {"husky": "Brown husky"}
AVATAR_CHOICES = set(AVATARS) | {f"img:{name}" for name in AVATAR_IMAGES}

# Pets a kid can pick, with the name they start with (a parent can rename them).
PETS: dict[str, tuple[str, str]] = {
    "puppy": ("Puppy", "Biscuit"),
    "kitten": ("Kitten", "Whiskers"),
    "bunny": ("Bunny", "Clover"),
    "fish": ("Fish", "Bubbles"),
    "dragon": ("Dragon", "Ember"),
}

MORNING = "morning"
BEDTIME = "bedtime"
BOTH = "both"  # a routine step done morning and bedtime, like brushing teeth


class Household(Base):
    __tablename__ = "household"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # Goes up by one whenever family data changes; the wall polls it to know when to refresh.
    data_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Night mode: the wall goes dark between these times (household time, "HH:MM").
    night_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    night_start: Mapped[str] = mapped_column(String(5), default="21:30", server_default="21:30")
    night_end: Mapped[str] = mapped_column(String(5), default="06:30", server_default="06:30")
    # Weather in the wall's header (off until a place is picked). Units: "F" or "C".
    weather_place: Mapped[str | None] = mapped_column(String(120), default=None)
    weather_lat: Mapped[float | None] = mapped_column(Float, default=None)
    weather_lon: Mapped[float | None] = mapped_column(Float, default=None)
    weather_units: Mapped[str] = mapped_column(String(1), default="F", server_default="F")
    # Routines: morning ones show from morning_from until morning_until; bedtime ones from bedtime_from.
    morning_from: Mapped[str] = mapped_column(String(5), default="00:00", server_default="00:00")
    morning_until: Mapped[str] = mapped_column(String(5), default="12:00", server_default="12:00")
    bedtime_from: Mapped[str] = mapped_column(String(5), default="17:00", server_default="17:00")
    # Trash night: the wall's reminder shows from this time the evening before a pickup.
    pickup_reminder_from: Mapped[str] = mapped_column(String(5), default="17:00", server_default="17:00")
    # Guest Wi-Fi for the QR code on the Guests screen. The password is encrypted (app/crypto.py)
    # so it isn't readable in a downloaded backup.
    wifi_name: Mapped[str | None] = mapped_column(String(64), default=None)
    wifi_password_enc: Mapped[str | None] = mapped_column(Text, default=None)
    wifi_security: Mapped[str] = mapped_column(String(6), default="WPA", server_default="WPA")  # WPA, WEP or nopass
    wifi_hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    # For the babysitter: the address (to give 911) and house rules.
    home_address: Mapped[str | None] = mapped_column(String(200), default=None)
    sitter_notes: Mapped[str | None] = mapped_column(Text, default=None)
    # A note for tonight's sitter ("Pizza money's on the counter"); hidden after tonight_note_until.
    tonight_note: Mapped[str | None] = mapped_column(Text, default=None)
    tonight_note_until: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    # The open Guests screen (no code): one optional "Good to know" note beside the Wi-Fi.
    good_to_know: Mapped[str | None] = mapped_column(Text, default=None)
    # Stars and pets for kids (app/stars.py). The family jar fills with every kid's stars from
    # jar_base (the family's star total when this jar started) up to jar_goal.
    stars_on: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    star_sound: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    jar_goal: Mapped[int] = mapped_column(Integer, default=100, server_default="100")
    jar_reward: Mapped[str] = mapped_column(String(60), default="A family treat", server_default="A family treat")
    jar_base: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # False while the first-run setup steps (app/routes/setup.py) are under way.
    setup_done: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # The optional "Set up more" steps finished so far, comma-separated ("school,chores").
    setup_extras: Mapped[str] = mapped_column(String(200), default="", server_default="")
    # The pet shop (app/pet_shop.py) closes from bedtime until morning, and on school mornings
    # if a parent wants. The room and playing stay open.
    shop_closed_bedtime: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    shop_closed_school_mornings: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    # Google sign-in credentials pasted in Parents -> Google (app/google/client_setup.py), used
    # instead of FC_GOOGLE_CLIENT_ID / _SECRET in .env. The secret is encrypted like the tokens.
    google_client_id: Mapped[str | None] = mapped_column(String(200), default=None)
    google_client_secret_enc: Mapped[str | None] = mapped_column(Text, default=None)
    # Nightly backups (Parents -> App -> Backups, and the setup wizard). On unless turned off.
    nightly_backups: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    # Parents -> App: copy each night's backup to a USB stick when one is plugged in, and
    # install a new version overnight (after the nightly backup).
    backup_to_usb: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    auto_update: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    # How a phone knows it's talking to its own family's calendar, not another one at the same
    # address on someone else's Wi-Fi. Made when the first phone asks (app/phones.py).
    phone_uid: Mapped[str | None] = mapped_column(String(36), default=None)

    members: Mapped[list["Member"]] = relationship(back_populates="household")


class Member(Base):
    __tablename__ = "member"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(40))
    color: Mapped[str] = mapped_column(String(7))
    role: Mapped[str] = mapped_column(String(10))  # PARENT or KID
    # A parent's passcode, or a kid's PIN for switching people on a phone (app/phones.py). A kid's
    # opens nothing on the wall. Argon2 hash; the passcode itself is never stored.
    passcode_hash: Mapped[str | None] = mapped_column(String(255), default=None)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    avatar: Mapped[str | None] = mapped_column(String(16), default=None)  # one of AVATARS, or None for the initial
    birthday: Mapped[date | None] = mapped_column(Date, default=None)
    # For the babysitter page: bedtime ("HH:MM") and allergies, medicine and the like.
    bedtime: Mapped[str | None] = mapped_column(String(5), default=None)
    care_notes: Mapped[str | None] = mapped_column(Text, default=None)
    # A kid's pet, which grows with their stars: one of PETS, or None until they pick one.
    pet_kind: Mapped[str | None] = mapped_column(String(10), default=None)
    pet_name: Mapped[str | None] = mapped_column(String(20), default=None)
    # What a kid's stars are for: the pet room and shop (stars), money only (money), or both.
    rewards: Mapped[str] = mapped_column(String(6), default="stars", server_default="stars")
    # A free gift for the pet every Sunday (app/pet_shop.py); a parent can turn it off.
    pet_gifts: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    # What the pet is wearing and the room's wallpaper: item ids from app/pet_shop.py, or None.
    pet_wall: Mapped[str | None] = mapped_column(String(20), default=None)
    pet_hat: Mapped[str | None] = mapped_column(String(20), default=None)
    pet_neck: Mapped[str | None] = mapped_column(String(20), default=None)
    # Where they appear on the wall. Hiding (say, a parent from Chores) changes nothing else.
    show_today: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    show_chores: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    show_chip: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())  # name button up top
    # Removed members are deactivated rather than deleted, so their chore and
    # money history (later steps) stays intact.
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # A parent added later sees a short "how Parents works" the first time they open it.
    parents_intro_seen: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_true())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    household: Mapped[Household] = relationship(back_populates="members")

    @property
    def is_parent(self) -> bool:
        return self.role == PARENT

    @property
    def initial(self) -> str:
        return self.name[:1].upper()

    @property
    def badge(self) -> str:
        """What shows in their circle: their emoji, or their initial (drawn pictures use avatar_image)."""
        return self.avatar if self.avatar and not self.avatar.startswith("img:") else self.initial

    @property
    def avatar_image(self) -> str | None:
        """The static path of their drawn picture, if they picked one."""
        if self.avatar and self.avatar.startswith("img:") and self.avatar[4:] in AVATAR_IMAGES:
            return f"avatars/{self.avatar[4:]}.svg"
        return None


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

    # --- Google sync. calendar_id is None for events that live only on the wall.
    calendar_id: Mapped[int | None] = mapped_column(
        ForeignKey("google_calendar.id", ondelete="CASCADE"), default=None, index=True
    )
    google_event_id: Mapped[str | None] = mapped_column(String(1024), default=None)
    google_updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    # When someone last changed it here (not when sync touched it). Used for "latest edit wins".
    edited_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    # Changed here and not yet sent to Google.
    needs_push: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Deleted here; hidden, and removed for good once Google confirms.
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Moved here from another Google calendar of the same account; Google is told on the next sync.
    moved_from_id: Mapped[int | None] = mapped_column(
        ForeignKey("google_calendar.id", ondelete="SET NULL"), default=None
    )

    # The picture shown with it; empty means one is picked from the title.
    icon: Mapped[str] = mapped_column(String(16), default="", server_default="")

    # --- Repeating. A repeating event is stored once, with a rule like "FREQ=WEEKLY;BYDAY=MO"
    # (the RRULE of iCalendar and Google). exdates lists the times it's skipped, comma-separated
    # occurrence keys: "20261218T150000Z" (UTC) for timed events, "20261218" for all-day ones.
    rrule: Mapped[str | None] = mapped_column(String(500), default=None)
    exdates: Mapped[str | None] = mapped_column(Text, default=None)
    # One changed (or cancelled, if deleted) time of a repeating Google event: the Google id of
    # the repeating event, and the key of the time it replaces.
    recurring_google_id: Mapped[str | None] = mapped_column(String(1024), default=None, index=True)
    original_start: Mapped[str | None] = mapped_column(String(32), default=None)

    calendar: Mapped["GoogleCalendar | None"] = relationship(lazy="joined", foreign_keys=[calendar_id])

    occ = None  # the occurrence key; set on a single time of a repeating event (app/repeats.py)

    @property
    def repeats(self) -> bool:
        return bool(self.rrule)

    def link(self, next_url: str = "") -> str:
        """The address of its page (for one time of a repeating event, of that time)."""
        params = ([f"occ={self.occ}"] if self.occ else []) + ([f"next={quote(next_url, safe='')}"] if next_url else [])
        return f"/events/{self.id}" + ("?" + "&".join(params) if params else "")

    # No members means the event is for everyone.
    members: Mapped[list[Member]] = relationship(
        secondary=event_members, lazy="selectin", order_by=lambda: (Member.sort_order, Member.id)
    )


class GoogleAccount(Base):
    """A Google account a family member connected. Tokens are encrypted (see app/crypto.py)."""

    __tablename__ = "google_account"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    member_id: Mapped[int | None] = mapped_column(ForeignKey("member.id", ondelete="SET NULL"), default=None)
    email: Mapped[str] = mapped_column(String(320))
    refresh_token_enc: Mapped[str] = mapped_column(Text)
    access_token_enc: Mapped[str | None] = mapped_column(Text, default=None)
    access_token_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    status: Mapped[str] = mapped_column(String(20), default="ok")  # ok | reconnect
    last_error: Mapped[str | None] = mapped_column(String(500), default=None)
    last_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    # What Google allowed at the last sign-in (space-separated); accounts connected before the
    # app could manage calendars need to reconnect for that.
    scopes: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    member: Mapped[Member | None] = relationship()
    calendars: Mapped[list["GoogleCalendar"]] = relationship(
        back_populates="account",
        cascade="all, delete-orphan",
        order_by="(GoogleCalendar.is_primary.desc(), GoogleCalendar.name)",
    )


class GoogleCalendar(Base):
    __tablename__ = "google_calendar"
    __table_args__ = (UniqueConstraint("account_id", "google_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("google_account.id", ondelete="CASCADE"))
    google_id: Mapped[str] = mapped_column(String(320))
    name: Mapped[str] = mapped_column(String(200))
    color: Mapped[str] = mapped_column(String(7), default="#2f6f5e")
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    writable: Mapped[bool] = mapped_column(Boolean, default=False)
    # The account owns it, so it can be renamed or deleted (shared calendars can't).
    is_owner: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    # Only enabled calendars are synced and shown.
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # New events made on the wall go to the household's default calendar.
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    # Whose calendar this is: its events get that member's color. None = everyone's.
    member_id: Mapped[int | None] = mapped_column(ForeignKey("member.id", ondelete="SET NULL"), default=None)
    sync_token: Mapped[str | None] = mapped_column(Text, default=None)
    last_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)

    account: Mapped[GoogleAccount] = relationship(back_populates="calendars")
    member: Mapped[Member | None] = relationship()


# ---------- Chores and money ----------

ONCE, DAILY, WEEKLY = "once", "daily", "weekly"
TODO, DONE, APPROVED = "todo", "done", "approved"
EARNED, BONUS, PAYOUT, ADJUSTMENT = "chore", "bonus", "payout", "adjustment"


class Chore(Base):
    """A job to do. Each day it's due, a ChoreInstance tracks whether it got done."""

    __tablename__ = "chore"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(100))
    reward_cents: Mapped[int] = mapped_column(Integer, default=0)
    stars: Mapped[int] = mapped_column(Integer, default=1, server_default="1")  # earned when done
    schedule: Mapped[str] = mapped_column(String(10), default=DAILY)  # once | daily | weekly
    # Weekly chores: days as digits, Monday=0 ... Sunday=6, e.g. "024" = Mon, Wed, Fri.
    weekdays: Mapped[str] = mapped_column(String(7), default="")
    # One-time chores: the day it's due (it stays on the list until done).
    due_date: Mapped[date | None] = mapped_column(Date, default=None)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    # Who it's for: each of them does their own copy. Nobody = an open job anyone can claim.
    assignees: Mapped[list[Member]] = relationship(
        secondary=lambda: chore_member, order_by=lambda: (Member.sort_order, Member.id), lazy="selectin"
    )


chore_member = Table(
    "chore_member",
    Base.metadata,
    Column("chore_id", ForeignKey("chore.id", ondelete="CASCADE"), primary_key=True),
    Column("member_id", ForeignKey("member.id", ondelete="CASCADE"), primary_key=True),
)


class ChoreInstance(Base):
    """One chore on one day."""

    __tablename__ = "chore_instance"
    __table_args__ = (UniqueConstraint("chore_id", "day", "member_id", name="uq_chore_instance_chore_day_member"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    chore_id: Mapped[int] = mapped_column(ForeignKey("chore.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date, index=True)
    # Whose copy this is. None = an open job (whoever does it is in done_by).
    member_id: Mapped[int | None] = mapped_column(
        ForeignKey("member.id", ondelete="CASCADE", name="fk_chore_instance_member_id"), default=None
    )
    # Reward fixed when the day's chore is created, so later edits don't change it.
    reward_cents: Mapped[int] = mapped_column(Integer, default=0)
    stars: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    status: Mapped[str] = mapped_column(String(10), default=TODO)  # todo | done | approved
    done_by_id: Mapped[int | None] = mapped_column(ForeignKey("member.id", ondelete="SET NULL"), default=None)
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("member.id", ondelete="SET NULL"), default=None)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)

    chore: Mapped[Chore] = relationship(lazy="joined")
    done_by: Mapped[Member | None] = relationship(foreign_keys=[done_by_id])
    member: Mapped[Member | None] = relationship(foreign_keys=[member_id], lazy="joined")


class LedgerEntry(Base):
    """Money owed to a family member. Earnings and bonuses are positive, payouts negative.
    A member's balance is the sum of their entries."""

    __tablename__ = "ledger_entry"

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("member.id", ondelete="CASCADE"), index=True)
    amount_cents: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(12))  # chore | bonus | payout | adjustment
    note: Mapped[str] = mapped_column(String(200), default="")
    chore_instance_id: Mapped[int | None] = mapped_column(
        ForeignKey("chore_instance.id", ondelete="SET NULL"), default=None
    )
    recorded_by_id: Mapped[int | None] = mapped_column(ForeignKey("member.id", ondelete="SET NULL"), default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    recorded_by: Mapped[Member | None] = relationship(foreign_keys=[recorded_by_id])


REWARDS = {"stars": "Stars", "money": "Money", "both": "Both"}


class PetItem(Base):
    """Something a kid bought for their pet with stars. Room things have a spot in the room
    (x and y in percent) while placed. What it cost is kept, so spent stars add up even if a
    price changes later."""

    __tablename__ = "pet_item"
    __table_args__ = (UniqueConstraint("member_id", "item", name="uq_pet_item_member_item"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("member.id", ondelete="CASCADE"), index=True)
    item: Mapped[str] = mapped_column(String(20))
    price: Mapped[int] = mapped_column(Integer)
    placed: Mapped[bool] = mapped_column(Boolean, default=False)
    x: Mapped[float] = mapped_column(Float, default=40.0)
    y: Mapped[float] = mapped_column(Float, default=70.0)
    bought_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SavingsGoal(Base):
    __tablename__ = "savings_goal"

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("member.id", ondelete="CASCADE"), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    target_cents: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# ---------- Lists (groceries, to-dos) ----------


class FamilyList(Base):
    __tablename__ = "family_list"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(40))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    sections: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())  # sort by store section
    # The store being shopped: its aisles sort the list. None: plain store sections.
    store_id: Mapped[int | None] = mapped_column(ForeignKey("store.id", ondelete="SET NULL"), default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ListItem(Base):
    __tablename__ = "list_item"

    id: Mapped[int] = mapped_column(primary_key=True)
    list_id: Mapped[int] = mapped_column(ForeignKey("family_list.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(String(120))
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    section: Mapped[str | None] = mapped_column(String(20), default=None)  # "dairy"; None: not sorted
    member_id: Mapped[int | None] = mapped_column(ForeignKey("member.id", ondelete="SET NULL"), default=None, index=True)
    member: Mapped["Member | None"] = relationship()


class Store(Base):
    """A store the family shops at, for aisle numbers (Parents → Lists → Stores)."""

    __tablename__ = "store"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(40))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    aisles: Mapped[list["StoreAisle"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)


class StoreAisle(Base):
    """Where something is in a store: a whole section ("dairy" → "12") or one item
    ("peanut butter" → "6"; it wins over its section)."""

    __tablename__ = "store_aisle"
    __table_args__ = (UniqueConstraint("store_id", "kind", "key", name="uq_store_aisle"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("store.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(8))  # "section" or "item"
    key: Mapped[str] = mapped_column(String(120))  # section key, or the item's casefolded text
    text: Mapped[str] = mapped_column(String(120), default="")  # the item as typed (items only)
    aisle: Mapped[str] = mapped_column(String(12))


class ListUsual(Base):
    """Things added to a list before, for the quick-add chips: how often, and which section."""

    __tablename__ = "list_usual"
    __table_args__ = (UniqueConstraint("list_id", "key", name="uq_list_usual_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    list_id: Mapped[int] = mapped_column(ForeignKey("family_list.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(120))  # casefolded text
    text: Mapped[str] = mapped_column(String(120))
    uses: Mapped[int] = mapped_column(Integer, default=1)
    section: Mapped[str | None] = mapped_column(String(20), default=None)
    last_used: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    staple: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())  # "Add staples" adds it


routine_step_member = Table(
    "routine_step_member",
    Base.metadata,
    Column("step_id", ForeignKey("routine_step.id", ondelete="CASCADE"), primary_key=True),
    Column("member_id", ForeignKey("member.id", ondelete="CASCADE"), primary_key=True),
)


class RoutineStep(Base):
    """One step of a morning or bedtime routine ("Brush teeth"), for one or more people.
    Ticked off each day; never paid."""

    __tablename__ = "routine_step"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(60))
    period: Mapped[str] = mapped_column(String(10))  # MORNING, BEDTIME, BOTH or a Routine.key
    # A picture shown on the wall instead of the words (see app.routines.ROUTINE_ICONS); "" = words.
    icon: Mapped[str] = mapped_column(String(16), default="", server_default="")
    # Only on school days: hidden on weekends and on a kid's days off (app.school).
    school_days_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    members: Mapped[list[Member]] = relationship(
        secondary=routine_step_member, order_by=lambda: (Member.sort_order, Member.id), lazy="selectin"
    )


class Routine(Base):
    """A routine the family made besides Morning and Bedtime ("After School"). Its steps carry
    period = its key ("r<id>"), and it shows on the wall from from_time until until_time on its days."""

    __tablename__ = "routine"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(30))
    icon: Mapped[str] = mapped_column(String(16), default="", server_default="")
    from_time: Mapped[str] = mapped_column(String(5))  # "15:30"
    until_time: Mapped[str] = mapped_column(String(5))  # "17:30"
    # "every", "school" (a kid's school days), "weekends", or weekday digits ("024" = Mon, Wed, Fri).
    days: Mapped[str] = mapped_column(String(10), default="every", server_default="every")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    @property
    def key(self) -> str:
        return f"r{self.id}"


class RoutineCheck(Base):
    """Someone ticked a routine step on a day, in the morning or at bedtime
    (a step in both is ticked separately for each)."""

    __tablename__ = "routine_check"

    step_id: Mapped[int] = mapped_column(ForeignKey("routine_step.id", ondelete="CASCADE"), primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("member.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)  # MORNING, BEDTIME or a Routine.key


PICKUP_ICONS = ["🗑️", "♻️", "🍂", "📦", "🧴", "📰"]


class Pickup(Base):
    """A curbside pickup (trash, recycling, yard waste) every week or every other week.
    `next_date` is any pickup day; the rest follow from it."""

    __tablename__ = "pickup"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(30))
    icon: Mapped[str] = mapped_column(String(8))
    next_date: Mapped[date] = mapped_column(Date)
    every_weeks: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SitterContact(Base):
    """A phone number for the babysitter page ("Mom's cell", "Grandma", "Poison control")."""

    __tablename__ = "sitter_contact"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(60))
    phone: Mapped[str] = mapped_column(String(30))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class Sitter(Base):
    """A babysitter with their own passcode, for the locked babysitter page. Parents can turn
    a code off, or have it work only until a set time. Lockout fields work like a parent's."""

    __tablename__ = "sitter"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(40))
    passcode_hash: Mapped[str | None] = mapped_column(String(255), default=None)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    works_until: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)  # None: no end
    last_unlocked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    def usable(self, now: datetime) -> bool:
        return self.enabled and (self.works_until is None or now < self.works_until)


class SitterSession(Base):
    """An unlocked babysitter page. Separate from parent sessions: it opens nothing else."""

    __tablename__ = "sitter_session"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    sitter_id: Mapped[int] = mapped_column(ForeignKey("sitter.id", ondelete="CASCADE"))
    idle_minutes: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    sitter: Mapped[Sitter] = relationship(lazy="joined")



# Two-home schedules (shared custody): see app.homes for what the patterns mean.
WEEK_ON_OFF = "week"
TWO_TWO_THREE = "223"
ALT_WEEKENDS = "weekends"
CUSTOM_DATES = "custom"
HOME_PATTERNS = {
    WEEK_ON_OFF: "Week On, Week Off",
    TWO_TWO_THREE: "2-2-3",
    ALT_WEEKENDS: "Every Other Weekend",
    CUSTOM_DATES: "Custom Dates",
}


class HomePlan(Base):
    """A kid who lives in two homes: which pattern, from when, and the handoff time.
    `custom` holds the date ranges at the second home, one per line ("2026-12-20 to 2026-12-27")."""

    __tablename__ = "home_plan"

    member_id: Mapped[int] = mapped_column(ForeignKey("member.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    home1: Mapped[str] = mapped_column(String(20), default="Mom's")
    home2: Mapped[str] = mapped_column(String(20), default="Dad's")
    pattern: Mapped[str] = mapped_column(String(10), default=WEEK_ON_OFF)
    start: Mapped[date] = mapped_column(Date)
    handoff: Mapped[str] = mapped_column(String(5), default="17:00")
    custom: Mapped[str] = mapped_column(Text, default="")

    member: Mapped[Member] = relationship()


school_calendar_member = Table(
    "school_calendar_member",
    Base.metadata,
    Column("calendar_id", ForeignKey("school_calendar.id", ondelete="CASCADE"), primary_key=True),
    Column("member_id", ForeignKey("member.id", ondelete="CASCADE"), primary_key=True),
)


class SchoolCalendar(Base):
    """A school's calendar (an iCal link), for the kids who go there. Days off are read
    from it a few times a day and kept in school_day_off."""

    __tablename__ = "school_calendar"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("household.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(60))
    url: Mapped[str] = mapped_column(String(500))  # "" for a school without a calendar link
    # School hours ("08:10", "15:00"); empty when not set.
    day_from: Mapped[str] = mapped_column(String(5), default="", server_default="")
    day_until: Mapped[str] = mapped_column(String(5), default="", server_default="")
    # The school year. Weekdays before the first day or after the last are days off (summer).
    first_day: Mapped[date | None] = mapped_column(Date, default=None)
    last_day: Mapped[date | None] = mapped_column(Date, default=None)
    fetched_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)  # last good load
    failed: Mapped[bool] = mapped_column(Boolean, default=False)  # the last try didn't load
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    members: Mapped[list[Member]] = relationship(
        secondary=school_calendar_member, order_by=lambda: (Member.sort_order, Member.id), lazy="selectin"
    )
    days_off: Mapped[list["SchoolDayOff"]] = relationship(
        cascade="all, delete-orphan", order_by=lambda: SchoolDayOff.day, passive_deletes=True
    )
    # Days off a parent picked by hand; the calendar link never changes these.
    picked_off: Mapped[list["SchoolPickedOff"]] = relationship(
        cascade="all, delete-orphan", order_by=lambda: SchoolPickedOff.day, passive_deletes=True
    )
    # Days the calendar link marks off that a parent unticked (school is on after all).
    skipped: Mapped[list["SchoolSkippedDay"]] = relationship(
        cascade="all, delete-orphan", order_by=lambda: SchoolSkippedDay.day, passive_deletes=True
    )


class SchoolPickedOff(Base):
    """A day off a parent tapped by hand, for every kid at the school or just one."""

    __tablename__ = "school_picked_off"

    id: Mapped[int] = mapped_column(primary_key=True)
    calendar_id: Mapped[int] = mapped_column(ForeignKey("school_calendar.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date)
    member_id: Mapped[int | None] = mapped_column(ForeignKey("member.id", ondelete="CASCADE"), default=None)
    reason: Mapped[str] = mapped_column(String(120), default="")


class SchoolDayOff(Base):
    """A weekday with no school, and the calendar's words for why ("Winter break")."""

    __tablename__ = "school_day_off"

    calendar_id: Mapped[int] = mapped_column(ForeignKey("school_calendar.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    reason: Mapped[str] = mapped_column(String(120), default="")


class SchoolSkippedDay(Base):
    """A day the school's calendar marks off that a parent unticked: there's school after all.
    Kept by day, so it stays unticked when the calendar is read again."""

    __tablename__ = "school_skipped_day"

    calendar_id: Mapped[int] = mapped_column(ForeignKey("school_calendar.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)


alarm_member = Table(
    "alarm_member",
    Base.metadata,
    Column("alarm_id", ForeignKey("alarm.id", ondelete="CASCADE"), primary_key=True),
    Column("member_id", ForeignKey("member.id", ondelete="CASCADE"), primary_key=True),
)


class Alarm(Base):
    """An alarm that rings on the wall ("☀️ Wake Up!" at 6:45 on school days). Parents set these."""

    __tablename__ = "alarm"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[str] = mapped_column(String(5))  # "06:45", the household's own clock
    name: Mapped[str] = mapped_column(String(60))
    icon: Mapped[str] = mapped_column(String(16), default="⏰")
    # "school", "every", "weekdays", "weekends", "once", or weekday numbers "0,2,4" (Monday is 0)
    days: Mapped[str] = mapped_column(String(20), default="every")
    once_on: Mapped[date | None] = mapped_column(Date, default=None)  # the day of a "once" alarm
    sound: Mapped[str] = mapped_column(String(20), default="rooster")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    skip_on: Mapped[date | None] = mapped_column(Date, default=None)  # "skip the next one"
    # Ringing: the day it was stopped ("I'm Up!" or ten minutes passed), and a snooze.
    handled_on: Mapped[date | None] = mapped_column(Date, default=None)
    snooze_until: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    members: Mapped[list[Member]] = relationship(
        secondary=alarm_member, order_by=lambda: (Member.sort_order, Member.id), lazy="selectin"
    )


class AlarmTimer(Base):
    """A quick timer anyone at the wall can start ("10 more minutes")."""

    __tablename__ = "alarm_timer"

    id: Mapped[int] = mapped_column(primary_key=True)
    minutes: Mapped[int] = mapped_column(Integer)
    ends_at: Mapped[datetime] = mapped_column(UTCDateTime)
    stopped: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# ---------- Phones (the phone app; see app/phones.py) ----------


class Phone(Base):
    """A phone connected to this calendar. It holds a random token; we store only its hash."""

    __tablename__ = "phone"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("member.id", ondelete="CASCADE"))  # whose phone it is
    # Who's using it now, after switching people with a PIN. None: nobody yet (that person was removed).
    using_id: Mapped[int | None] = mapped_column(ForeignKey("member.id", ondelete="SET NULL"), default=None)
    device: Mapped[str] = mapped_column(String(40), default="", server_default="")  # "iPhone", "Pixel 9"
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    # Disconnected by a parent. The row stays until the phone hears about it and erases its copy.
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)

    member: Mapped[Member] = relationship(foreign_keys=[member_id], lazy="joined")
    using: Mapped[Member | None] = relationship(foreign_keys=[using_id], lazy="joined")


class PairCode(Base):
    """A code on the touch screen for connecting one phone. Works once, for a few minutes."""

    __tablename__ = "pair_code"

    id: Mapped[int] = mapped_column(primary_key=True)
    secret: Mapped[str] = mapped_column(String(64), unique=True)  # in the QR code
    number: Mapped[str] = mapped_column(String(6))  # to type if the camera won't scan
    member_id: Mapped[int] = mapped_column(ForeignKey("member.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    wrong_tries: Mapped[int] = mapped_column(Integer, default=0)  # numbers typed that matched nothing
    found: Mapped[bool] = mapped_column(Boolean, default=False)  # a phone scanned it
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)

    member: Mapped[Member] = relationship(lazy="joined")


class PhoneOp(Base):
    """A change a phone sent, and what came of it. A phone that lost the answer (the Wi-Fi
    dropped) sends the change again, and this keeps it from happening twice."""

    __tablename__ = "phone_op"

    phone_id: Mapped[int] = mapped_column(ForeignKey("phone.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # made on the phone
    result: Mapped[str] = mapped_column(Text)  # JSON
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
