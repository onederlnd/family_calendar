"""Small database queries shared by routes."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.lists import add_default_lists
from app.models import PARENT, Household, Member


def ensure_household(db: Session, settings: Settings) -> Household:
    household = get_household(db)
    if household is None:
        household = Household(name=settings.household_name, timezone=settings.timezone)
        db.add(household)
        db.flush()
        add_default_lists(db, household)
        db.commit()
    return household


def get_household(db: Session) -> Household | None:
    return db.scalars(select(Household).order_by(Household.id)).first()


def active_members(db: Session) -> list[Member]:
    return list(
        db.scalars(select(Member).where(Member.active.is_(True)).order_by(Member.sort_order, Member.id))
    )


def active_parents(db: Session) -> list[Member]:
    return [m for m in active_members(db) if m.role == PARENT]


def get_active_member(db: Session, member_id: int) -> Member | None:
    member = db.get(Member, member_id)
    return member if member is not None and member.active else None


def bump_version(db: Session) -> None:
    """Record that family data changed so walls refresh. Caller commits."""
    household = get_household(db)
    household.data_version = (household.data_version or 0) + 1
