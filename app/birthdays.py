"""Birthdays: who has one today, and whose is coming up."""

from dataclasses import dataclass
from datetime import date

from app.models import Member

SOON_DAYS = 30  # how far ahead the wall mentions the next birthday


def birthday_in(member: Member, year: int) -> date | None:
    """Their birthday in a given year. February 29 birthdays fall on the 28th in other years."""
    b = member.birthday
    if b is None:
        return None
    try:
        return b.replace(year=year)
    except ValueError:
        return date(year, 2, 28)


def is_birthday(member: Member, day: date) -> bool:
    return birthday_in(member, day.year) == day


def age_on(member: Member, day: date) -> int | None:
    """How old they turn on their birthday in day's year (None if the year isn't known or makes no sense)."""
    if member.birthday is None or member.birthday.year < 1900:
        return None
    age = day.year - member.birthday.year
    return age if 0 < age < 130 else None


@dataclass
class Upcoming:
    member: Member
    when: date
    days: int


def next_birthday(members: list[Member], today: date, within: int = SOON_DAYS) -> Upcoming | None:
    """The soonest birthday after today, within the next `within` days."""
    best = None
    for m in members:
        when = birthday_in(m, today.year)
        if when is None:
            continue
        if when <= today:
            when = birthday_in(m, today.year + 1)
        days = (when - today).days
        if days <= within and (best is None or days < best.days):
            best = Upcoming(m, when, days)
    return best


def birthday_news(members: list[Member], today: date) -> dict:
    """For the wall's banner: today's birthday people (with ages), and the next one coming up."""
    todays = [m for m in members if is_birthday(m, today)]
    return {
        "today": [{"member": m, "age": age_on(m, today)} for m in todays],
        "today_ids": {m.id for m in todays},
        "next": next_birthday(members, today),
    }
