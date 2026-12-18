"""A family member's own page: just their calendar, chores and money."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import kid_day
from app import lists as family_lists
from app import pet_shop as shop
from app import stars as st
from app.agenda import agenda_for
from app.chores import balance, chores_for_day, pending_approvals
from app.deps import get_db, is_wall, render
from app.homes import lines_for, picker, where
from app.models import HomePlan, SavingsGoal
from app.routines import current_period, routines_for
from app.routes.chores import WALL_RETURN_SECONDS
from app.school import card_line, days_off_between, school_hours, school_notes
from app.services import active_members, get_active_member, get_household

router = APIRouter()

AGENDA_DAYS = 14


@router.get("/people/{member_id}")
def profile(request: Request, member_id: int, db: Session = Depends(get_db)):
    member = get_active_member(db, member_id)
    if member is None:
        raise HTTPException(404, "Not found")
    household = get_household(db)
    tz = ZoneInfo(household.timezone)
    now = datetime.now(tz)
    today = now.date()
    if not member.is_parent:
        return _kid_page(request, db, household, member, now)
    routine = routines_for(db, current_period(household, now, db), today, [member]).get(member.id)

    instances = chores_for_day(db, today)
    mine = [i for i in instances if i.member_id == member.id]
    open_jobs = [] if member.is_parent else [i for i in instances if i.member_id is None]
    money = balance(db, member.id)
    goal = db.scalar(select(SavingsGoal).where(SavingsGoal.member_id == member.id))

    return render(
        request,
        "profile.html",
        {
            "household": household,
            "members": active_members(db),
            "member": member,
            "agenda": agenda_for(db, member, today, AGENDA_DAYS, tz),
            "schools": school_notes(db, today, today + timedelta(days=AGENDA_DAYS), [member]),
            "chores": mine,
            "routine": routine,
            "open_jobs": open_jobs,
            "balance": money,
            "goal": goal,
            "home_line": lines_for(db, [member], now).get(member.id),
            "school_line": _school_line(db, member, today),
            "show_money": not member.is_parent or money != 0 or goal is not None,
            "to_approve": len(pending_approvals(db)) if member.is_parent else 0,
            "today": today,
            "here": f"/people/{member.id}",
            "my_items": family_lists.for_member(db, member.id),
            "idle_seconds": WALL_RETURN_SECONDS if is_wall(request) else 0,
        },
    )


def _school_line(db: Session, member, today) -> str | None:
    """ "School 8:10 to 3:00", "No School Today 🎉" or "No school tomorrow" for a person's header."""
    off = days_off_between(db, today, today + timedelta(days=1))
    return card_line(member.id, today, off, school_hours(db, today, off))


def _kid_page(request: Request, db: Session, household, member, now: datetime):
    """A kid's page: their day as a path, what's next, their pet, and the week ahead."""
    tz = ZoneInfo(household.timezone)
    today = now.date()
    here = f"/people/{member.id}"
    stops = kid_day.path_for(db, household, member, now)
    instances = chores_for_day(db, today)
    open_jobs = [i for i in instances if i.member_id is None and i.status not in ("done", "approved")]
    pet = st.pet_status(member, st.totals(db).get(member.id, 0))
    off_all = days_off_between(db, today, today + timedelta(days=kid_day.WEEK_AHEAD))
    off = off_all.get(member.id, {})

    switch = None
    plan = db.scalar(select(HomePlan).where(HomePlan.member_id == member.id, HomePlan.enabled.is_(True)))
    w = where(plan, now) if plan else None
    if w and w.switch_at:
        who = picker(w.next_home)
        switch = {"day": w.switch_at.date(), "text": f"{who} picks up" if who else f"To {w.next_home}"}

    money = balance(db, member.id)
    goal = db.scalar(select(SavingsGoal).where(SavingsGoal.member_id == member.id))
    period = current_period(household, now, db)
    now_routine = next((s.routine for s in stops if s.routine and s.period == period), None)
    left = sum(1 for s in stops if not s.done and s.kind != "event")
    return render(
        request,
        "kid_day.html",
        {
            "household": household,
            "members": active_members(db),
            "member": member,
            "now": now,
            "stops": stops,
            "left": left,
            "next_up": kid_day.next_up(stops, now),
            "now_routine": now_routine,
            "open_jobs": open_jobs,
            "pet": pet,
            "stars_left": shop.balance(pet["stars"], shop.spent(db, member)),
            "gift": shop.gift_waiting(db, household, member, pet["level"], now),
            "pet_says": kid_day.pet_says(stops, pet["name"]),
            "week": kid_day.week_ahead(db, member, today, tz, off, switch),
            "home_line": lines_for(db, [member], now).get(member.id),
            "school_line": _school_line(db, member, today),
            "show_money": member.rewards in ("money", "both"),
            "show_stars": household.stars_on and member.rewards in ("stars", "both"),
            "hat": shop.ITEMS.get(shop.worn(member, shop.HAT, shop.owned(db, member)) or ""),
            "balance": money,
            "goal": goal,
            "today": today,
            "here": here,
            "my_items": family_lists.for_member(db, member.id),
            "idle_seconds": WALL_RETURN_SECONDS if is_wall(request) else 0,
        },
    )
