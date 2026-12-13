"""The wall's Today board: one card per person with their events, then their chores as a
tap-to-check list, then a Morning section and a Bedtime section holding the routine steps.
Under a kid's name: which home they're at (two-home schedules) and "No school today/tomorrow". With stars on,
each kid's card also has their pet, today's stars and a streak. With nothing on today, a card
peeks at the person's next event this week."""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app import pet_shop as shop
from app import stars as st
from app.agenda import events_between, is_for, is_for_everyone, items_for_day
from app.birthdays import is_birthday
from app.chores import chores_for_day
from app.homes import lines_for
from app.models import APPROVED, BEDTIME, DONE, MORNING, Household, Member
from app.routines import current_period, routines_for
from app.school import card_line, days_off_between

PEEK_DAYS = 7  # how far ahead "Nothing planned" looks for the next thing


def today_board(db: Session, household: Household, members: list[Member], now: datetime) -> dict:
    tz = now.tzinfo
    today = now.date()
    events = events_between(db, today, today + timedelta(days=1), tz)
    chores = chores_for_day(db, today)
    period = current_period(household, now)
    morning = routines_for(db, MORNING, today, members)
    bedtime = routines_for(db, BEDTIME, today, members)
    ahead = events_between(db, today + timedelta(days=1), today + timedelta(days=PEEK_DAYS + 1), tz)
    ahead_days = [(today + timedelta(days=n), items_for_day(ahead, today + timedelta(days=n), tz))
                  for n in range(1, PEEK_DAYS + 1)]
    game = household.stars_on
    kids = [m for m in members if not m.is_parent]
    totals = st.totals(db) if game else {}
    today_stars = st.earned_today(db, now) if game else {}
    homes = lines_for(db, members, now)
    off = days_off_between(db, today, today + timedelta(days=1))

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
            "birthday": is_birthday(m, today),
            "game": game and not m.is_parent,
            "home": homes.get(m.id),  # "At Mom's · Dad picks up Fri 5 PM"
            "school": card_line(m.id, today, off),  # "No school today"
        }
        day_routine, night_routine = morning.get(m.id), bedtime.get(m.id)
        card["day"] = _section(0, 0, day_routine)  # routines only; chores have their own list
        card["night"] = _section(0, 0, night_routine)
        # In the afternoon neither routine is open: both sections fold to one line.
        card["open"] = {MORNING: "day", BEDTIME: "night"}.get(period)
        if not card["items"]:
            card["next"] = _next_up(m, ahead_days, today)
        if card["game"]:
            card["pet"] = st.pet_status(m, totals.get(m.id, 0))
            card["gift"] = shop.gift_waiting(db, household, m, card["pet"]["level"], now)
            card["stars_today"] = today_stars.get(m.id, 0)
            card["streak"] = st.best_streak(st.streaks(db, m, today))
        cards.append(card)
    return {
        "period": period,
        "today": today,
        "cards": cards,
        "family": items_for_day([e for e in events if is_for_everyone(e)], today, tz),
        "open_jobs": sum(1 for c in chores if c.member_id is None and c.status not in (DONE, APPROVED)),
        "jar": st.jar(db, household, kids) if game and kids else None,
    }


def _section(chores_total: int, chores_done: int, routine: dict | None) -> dict:
    """One of a card's two sections: how many things to tap, and how many are done."""
    total = chores_total + (routine["total"] if routine else 0)
    done = chores_done + (routine["done"] if routine else 0)
    return {"routine": routine, "total": total, "done": done, "finished": total > 0 and done == total}


def _next_up(member: Member, ahead_days: list, today) -> dict | None:
    """The first thing on someone's calendar in the coming week, for an empty day."""
    for day, items in ahead_days:
        mine = [i for i in items if is_for(i.event, member)]
        if mine:
            when = "Tomorrow" if day == today + timedelta(days=1) else day.strftime("%A")
            return {"when": when, "item": mine[0]}
    return None
