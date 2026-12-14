"""The Chores screen on the wall: anyone can mark a chore done (no passcode)."""

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chores import board, mark_done, undo_done
from app.deps import get_db, is_wall, redirect, render, safe_next
from app.models import APPROVED, ChoreInstance, SavingsGoal
from app.routines import current_period, routines_for
from app.services import active_members, bump_version, get_active_member, get_household

router = APIRouter()

WALL_RETURN_SECONDS = 180  # the wall goes back to the calendar after this long untouched


@router.get("/chores")
def chores_page(request: Request, db: Session = Depends(get_db)):
    household = get_household(db)
    now = datetime.now(ZoneInfo(household.timezone))
    today = now.date()
    members = active_members(db)
    shown = [m for m in members if m.show_chores]
    routines = routines_for(db, current_period(household, now, db), today, shown)
    columns, open_jobs = board(db, today, shown, also=set(routines))
    goals = {g.member_id: g for g in db.scalars(select(SavingsGoal))}
    return render(
        request,
        "chores/wall.html",
        {
            "household": household,
            "members": members,
            "kids": [m for m in shown if not m.is_parent],
            "columns": columns,
            "open_jobs": open_jobs,
            "goals": goals,
            "routines": routines,
            "today": today,
            "idle_seconds": WALL_RETURN_SECONDS if is_wall(request) else 0,
        },
    )


def _instance_or_404(db: Session, instance_id: int) -> ChoreInstance:
    inst = db.get(ChoreInstance, instance_id)
    if inst is None or not inst.chore.active:
        raise HTTPException(404, "Chore not found")
    return inst


@router.post("/chores/{instance_id}/done")
def chore_done(instance_id: int, member_id: str = Form(""), next: str = Form(""), db: Session = Depends(get_db)):
    back = safe_next(next, "/chores")
    inst = _instance_or_404(db, instance_id)
    if inst.status == APPROVED:
        return redirect(back)
    if inst.member_id is not None:
        member = inst.member  # someone's own copy is always credited to them
    else:
        member = get_active_member(db, int(member_id)) if member_id.isdigit() else None
    if member is None or not member.active:
        return redirect(back)
    mark_done(inst, member)
    bump_version(db)
    db.commit()
    return redirect(back)


@router.post("/chores/{instance_id}/undo")
def chore_undo(instance_id: int, next: str = Form(""), db: Session = Depends(get_db)):
    inst = _instance_or_404(db, instance_id)
    undo_done(inst)
    bump_version(db)
    db.commit()
    return redirect(safe_next(next, "/chores"))
