"""The wall's Today board: one card per person with their events, chores and routine. With
stars on, each kid's card also has their pet, today's stars, a streak and their chores to tap."""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app import stars as st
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
    game = household.stars_on
    kids = [m for m in members if not m.is_parent]
    totals = st.totals(db) if game else {}
    today_stars = st.earned_today(db, now) if game else {}

    cards = []
    for m in members:
        if not m.show_today:
            continue
        mine = [c for c in chores if c.member_id == m.id and c.day <= today]
        done = sum(1 for c in mine if c.status in (DONE, APPROVED))
        card = {
            "member": m,
            "items": items_for_day([e for e in events if is_for(e, m)], today, tz),
            "chores": mine,
            "chores_done": done,
            "chores_left": len(mine) - done,
            "routine": routines.get(m.id),
            "birthday": is_birthday(m, today),
            "game": game and not m.is_parent,
        }
        if card["game"]:
            card["pet"] = st.pet_status(m, totals.get(m.id, 0))
            card["stars_today"] = today_stars.get(m.id, 0)
            card["streak"] = st.best_streak(st.streaks(db, m, today))
        cards.append(card)
    return {
        "today": today,
        "cards": cards,
        "family": items_for_day([e for e in events if is_for_everyone(e)], today, tz),
        "open_jobs": sum(1 for c in chores if c.member_id is None and c.status not in (DONE, APPROVED)),
        "jar": st.jar(db, household, kids) if game and kids else None,
    }
