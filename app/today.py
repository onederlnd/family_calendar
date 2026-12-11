"""The wall's Today board: one card per person with their events, chores and routine."""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.agenda import events_between, is_for, is_for_everyone, items_for_day
from app.birthdays import is_birthday
from app.chores import chores_for_day
from app.models import APPROVED, DONE, Household, Member
from app.routines import current_period, routines_for


def today_board(db: Session, household: Household, members: list[Member], now: datetime) -> dict:
    tz = now.tzinfo
    today = now.date()
    events = events_between(db, today, today + timedelta(days=1), tz)
    chores = chores_for_day(db, today)
    period = current_period(household, now)
    routines = routines_for(db, period, today, members) if period else {}

    cards = []
    for m in members:
        mine = [c for c in chores if c.member_id == m.id and c.day <= today]
        done = sum(1 for c in mine if c.status in (DONE, APPROVED))
        cards.append({
            "member": m,
            "items": items_for_day([e for e in events if is_for(e, m)], today, tz),
            "chores_done": done,
            "chores_left": len(mine) - done,
            "routine": routines.get(m.id),
            "birthday": is_birthday(m, today),
        })
    return {
        "today": today,
        "cards": cards,
        "family": items_for_day([e for e in events if is_for_everyone(e)], today, tz),
        "open_jobs": sum(1 for c in chores if c.member_id is None and c.status not in (DONE, APPROVED)),
    }
