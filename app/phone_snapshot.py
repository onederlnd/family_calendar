"""The copy of the calendar a phone keeps, so it works away from home.

Everything is worked out here rather than on the phone: repeating events come as separate
times, and chores and routines come as a list for each of the next two weeks. The phone only
has to show them. Private things the wall keeps behind a passcode (the babysitter page, the
Wi-Fi password, care notes, Google sign-ins) are never sent.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import lists as L
from app import pet_shop as shop
from app import stars as st
from app.agenda import events_between
from app.chores import balances, chores_for_day, is_due, pending_approvals
from app.homes import lines_for
from app.house import upcoming
from app.kid_day import icon_of
from app.models import (
    BEDTIME, MORNING, ONCE, PETS, Chore, ChoreInstance, Event, Household, Member, Phone, SavingsGoal,
)
from app.repeats import describe
from app.routines import custom_routines, routines_for
from app.school import school_notes
from app.services import active_members

FORMAT = 1  # goes up when the phone app has to change to read this
DAYS_AHEAD = 14  # chores and routines
EVENTS_BACK, EVENTS_AHEAD = 31, 180


def stamp(household: Household, today: date, who: Member | None) -> str:
    """Changes whenever a phone's copy would: new data, a new day, or another person using it."""
    return f"{FORMAT}.{household.data_version}.{today.isoformat()}.{who.id if who else 0}"


def edited(event: Event) -> datetime:
    """When someone last changed an event, here or in Google."""
    here = event.edited_at or (event.updated_at if event.calendar_id is None else event.created_at)
    return max(here, event.google_updated_at) if event.google_updated_at else here


def chore_key(chore_id: int, day: date, member_id: int | None) -> str:
    """Names one person's copy of a chore on one day; the phone makes the same keys."""
    return f"{chore_id}:{day.isoformat()}:{member_id or 0}"


def build(db: Session, household: Household, phone: Phone, now: datetime) -> dict:
    tz, today = ZoneInfo(household.timezone), now.date()
    who = phone.using
    members = active_members(db)
    today_chores = chores_for_day(db, today)  # first: this makes today's list, and saves it
    return {
        "format": FORMAT,
        "stamp": stamp(household, today, who),
        "today": today.isoformat(),
        "household": {"name": household.name, "timezone": household.timezone, "stars_on": household.stars_on,
                      "morning_until": household.morning_until, "bedtime_from": household.bedtime_from},
        "me": who.id if who else None,
        "needs_pin": bool(who and not who.is_parent and not who.passcode_hash),
        "members": _members(db, household, members, now),
        "events": _events(db, today, tz),
        "chores": _chores(db, today_chores, today),
        "approvals": [_approval(i) for i in pending_approvals(db)] if who and who.is_parent else [],
        "routines": _routines(db, household, members, today),
        "lists": _lists(db),
        "school": {d.isoformat(): [{"kind": n["kind"], "text": n["text"], "who": [m.name for m in n["members"]]} for n in notes]
                   for d, notes in school_notes(db, today, today + timedelta(days=DAYS_AHEAD)).items()},
        "pickups": [{"name": p.name, "icon": p.icon, "day": d.isoformat()} for p, d in upcoming(db, today)],
        "jar": st.jar(db, household, [m for m in members if not m.is_parent]) if household.stars_on else None,
        "pet_kinds": [{"kind": k, "label": label, "name": name} for k, (label, name) in PETS.items()],
        "shop": _shop(db, household, who, now) if who and not who.is_parent and household.stars_on else None,
    }


def _members(db: Session, household: Household, members: list[Member], now: datetime) -> list[dict]:
    totals, money = st.totals(db), balances(db)
    homes = lines_for(db, members, now)
    goals = {g.member_id: g for g in db.scalars(select(SavingsGoal))}
    out = []
    for m in members:
        row = {"id": m.id, "name": m.name, "color": m.color, "badge": "🐕" if m.avatar_image else m.badge,
               "picture": bool(m.avatar), "parent": m.is_parent, "can_switch": bool(m.passcode_hash),
               "birthday": m.birthday.strftime("%m-%d") if m.birthday else None, "home": homes.get(m.id),
               "balance": money.get(m.id, 0), "goal": None, "pet": None}
        if m.id in goals:
            row["goal"] = {"name": goals[m.id].name, "target": goals[m.id].target_cents}
        if not m.is_parent:
            row["shows_money"] = m.rewards in ("money", "both")
            row["shows_stars"] = household.stars_on and shop.shows_room(m)
            pet = st.pet_status(m, totals.get(m.id, 0))
            have = shop.owned(db, m)
            hat, neck = shop.worn(m, shop.HAT, have), shop.worn(m, shop.NECK, have)
            row["pet"] = {**pet, "to_spend": shop.balance(pet["stars"], shop.spent(db, m)),
                          "hat": shop.ITEMS[hat].pic if hat else None, "neck": shop.ITEMS[neck].pic if neck else None}
        out.append(row)
    return out


def _events(db: Session, today: date, tz: ZoneInfo) -> list[dict]:
    out = []
    for e in events_between(db, today - timedelta(days=EVENTS_BACK), today + timedelta(days=EVENTS_AHEAD), tz):
        source = getattr(e, "event", e)  # the stored event behind one time of a repeating one
        row = {"id": source.id, "occ": e.occ, "title": e.title, "icon": icon_of(e), "picked_icon": e.icon or "",
               "location": e.location or "", "notes": e.notes or "", "all_day": e.all_day,
               "member_ids": [m.id for m in e.members if m.active],
               "owner": e.calendar.member_id if e.calendar else None,
               "repeats": describe(source.rrule, tz), "read_only": bool(e.calendar and not e.calendar.writable),
               "edited": edited(source).isoformat()}
        if e.all_day:
            row.update(start_date=e.start_date.isoformat(), end_date=(e.end_date - timedelta(days=1)).isoformat(),
                       start_time="", end_time="")
        else:
            start, end = e.starts_at.astimezone(tz), e.ends_at.astimezone(tz)
            row.update(start_date=start.date().isoformat(), start_time=start.strftime("%H:%M"),
                       end_date=end.date().isoformat(), end_time=end.strftime("%H:%M"))
        out.append(row)
    return out


def _chore(chore: Chore, day: date, member_id: int | None, reward: int, stars: int, status: str = "todo",
           done_by: int | None = None) -> dict:
    return {"key": chore_key(chore.id, day, member_id), "chore_id": chore.id, "day": day.isoformat(),
            "member_id": member_id, "title": chore.title, "reward": reward, "stars": stars, "status": status,
            "done_by": done_by, "once": chore.schedule == ONCE}


def _chores(db: Session, today_list: list[ChoreInstance], today: date) -> dict[str, list[dict]]:
    """Each day's chores. Today's are real; later days' are what will be due, not saved yet."""
    out = {today.isoformat(): [_chore(i.chore, i.day, i.member_id, i.reward_cents, i.stars, i.status, i.done_by_id)
                               for i in today_list]}
    chores = db.scalars(select(Chore).where(Chore.active.is_(True)).order_by(Chore.title)).all()
    for n in range(1, DAYS_AHEAD):
        day = today + timedelta(days=n)
        rows = []
        for c in chores:
            if is_due(c, day):
                people = [m.id for m in c.assignees if m.active] if c.assignees else [None]
                rows += [_chore(c, day, m, c.reward_cents, c.stars) for m in people]
        out[day.isoformat()] = rows
    return out


def _approval(i: ChoreInstance) -> dict:
    return {"key": chore_key(i.chore_id, i.day, i.member_id), "chore_id": i.chore_id, "day": i.day.isoformat(),
            "member_id": i.member_id, "done_by": i.done_by_id, "title": i.chore.title, "reward": i.reward_cents}


def _routines(db: Session, household: Household, members: list[Member], today: date) -> dict[str, list[dict]]:
    """Each day's routines for everyone, in the order they come: morning, the family's own, bedtime."""
    periods = [(MORNING, household.morning_from)]
    periods += [(r.key, r.from_time) for r in custom_routines(db)] + [(BEDTIME, household.bedtime_from)]
    periods.sort(key=lambda p: p[1])
    out = {}
    for n in range(DAYS_AHEAD):
        day = today + timedelta(days=n)
        rows = []
        for period, _ in periods:
            for member_id, r in routines_for(db, period, day, members).items():
                rows.append({"period": period, "name": r["name"], "icon": r["icon"], "member_id": member_id,
                             "steps": [{"id": s.id, "title": s.title, "icon": s.icon, "done": done}
                                       for s, done in r["steps"]]})
        out[day.isoformat()] = rows
    return out


def _lists(db: Session) -> list[dict]:
    out = []
    for fl in L.all_lists(db):
        todo, done = L.items_of(db, fl)
        if fl.sections:
            groups = L.by_section(todo)
            rows = [_item(i, g["name"], g["pic"]) for g in groups for i in g["items"]]
        else:
            rows = [_item(i) for i in todo]
        out.append({"id": fl.id, "name": fl.name, "items": rows + [_item(i) for i in done[:30]],
                    "quick": [u.text for u in L.quick_adds(db, fl, todo)]})
    return out


def _item(i, section: str = "", pic: str = "") -> dict:
    return {"id": i.id, "text": i.text, "done": i.done, "section": section, "pic": pic, "member_id": i.member_id}


def _shop(db: Session, household: Household, kid: Member, now: datetime) -> dict | None:
    """The pet shop for the kid using this phone: what they have, and what they could get."""
    if not (shop.shows_room(kid) and kid.pet_kind):
        return None
    have = shop.owned(db, kid)
    level = st.level_for(st.totals(db).get(kid.id, 0))
    items = []
    for item in shop.CATALOG:
        mine = have.get(item.id)
        if not shop.fits(item, kid.pet_kind):
            continue
        on = mine.placed if mine and item.kind == shop.ROOM else shop.worn(kid, item.kind, have) == item.id \
            if item.kind != shop.ROOM else False
        items.append({"id": item.id, "name": item.name, "pic": item.pic, "kind": item.kind, "price": item.price,
                      "level": item.level, "own": mine is not None, "on": bool(on)})
    return {"items": items, "gift": shop.gift_waiting(db, household, kid, level, now)}
