"""A family member's own page: just their calendar, chores and money."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agenda import agenda_for
from app.chores import balance, chores_for_day, pending_approvals
from app.deps import get_db, is_wall, render
from app.homes import lines_for
from app.models import SavingsGoal
from app.routines import current_period, routines_for
from app.routes.chores import WALL_RETURN_SECONDS
from app.school import card_line, days_off_between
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
    routine = routines_for(db, current_period(household, now), today, [member]).get(member.id)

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
            "chores": mine,
            "routine": routine,
            "open_jobs": open_jobs,
            "balance": money,
            "goal": goal,
            "home_line": lines_for(db, [member], now).get(member.id),
            "school_line": card_line(member.id, today, days_off_between(db, today, today + timedelta(days=1))),
            "show_money": not member.is_parent or money != 0 or goal is not None,
            "to_approve": len(pending_approvals(db)) if member.is_parent else 0,
            "today": today,
            "here": f"/people/{member.id}",
            "idle_seconds": WALL_RETURN_SECONDS if is_wall(request) else 0,
        },
    )
