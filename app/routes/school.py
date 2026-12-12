"""School calendars in the parent portal: add a school's iCal link, pick its kids, and check
the days off it found."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_db, redirect, render, require_parent
from app.models import Member, SchoolCalendar
from app.school import refresh
from app.services import active_members, bump_version, get_household

router = APIRouter()

UPCOMING_DAYS = 14
NOTICES = {
    "added": ("School calendar added.", "ok"),
    "saved": ("Saved.", "ok"),
    "removed": ("School calendar removed.", "ok"),
    "refreshed": ("Read the school calendar again.", "ok"),
}


def _now(db: Session) -> datetime:
    return datetime.now(ZoneInfo(get_household(db).timezone))


def _page(request, db, parent, *, values=None, errors=None, notice=None, status_code=200):
    kids = [m for m in active_members(db) if not m.is_parent]
    today = _now(db).date()
    calendars = []
    for cal in db.scalars(select(SchoolCalendar).order_by(SchoolCalendar.id)):
        days = [o for o in cal.days_off if today <= o.day <= today + timedelta(days=UPCOMING_DAYS)]
        later = next((o for o in cal.days_off if o.day > today + timedelta(days=UPCOMING_DAYS)), None)
        calendars.append({"cal": cal, "days": days, "later": later, "ids": [str(m.id) for m in cal.members]})
    return render(
        request,
        "portal/school.html",
        {
            "parent": parent,
            "idle_seconds": request.state.idle_seconds,
            "kids": kids,
            "calendars": calendars,
            "values": values or {"name": "", "url": "", "member_ids": [str(k.id) for k in kids]},
            "errors": errors or {},
            "notice": NOTICES.get(notice or ""),
        },
        status_code=status_code,
    )


def _clean(db: Session, form) -> tuple[dict, dict, list[Member]]:
    values = {"name": (form.get("name") or "").strip(), "url": (form.get("url") or "").strip(),
              "member_ids": form.getlist("member_ids")}
    errors = {}
    if not values["name"]:
        errors["name"] = "Name the school."
    elif len(values["name"]) > 60:
        errors["name"] = "Up to 60 characters."
    url = values["url"]
    if not url.lower().startswith(("https://", "http://", "webcal://")):
        errors["url"] = "Paste the calendar's link. It starts with https:// or webcal://"
    elif len(url) > 500:
        errors["url"] = "That link is too long."
    kids = {str(m.id): m for m in active_members(db) if not m.is_parent}
    people = [kids[i] for i in values["member_ids"] if i in kids]
    if not people:
        errors["member_ids"] = "Pick who goes to this school."
    return values, errors, people


def _load(request: Request, db: Session, cal: SchoolCalendar) -> None:
    now = _now(db)
    refresh(db, request.app.state.school_http, cal, now.tzinfo, now.date())


@router.get("/portal/school")
def school_page(request: Request, notice: str | None = None, parent: Member = Depends(require_parent),
                db: Session = Depends(get_db)):
    return _page(request, db, parent, notice=notice)


@router.post("/portal/school/new")
async def school_add(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    values, errors, people = _clean(db, await request.form())
    if errors:
        return _page(request, db, parent, values=values, errors=errors, status_code=400)
    cal = SchoolCalendar(household_id=parent.household_id, name=values["name"], url=values["url"], members=people)
    db.add(cal)
    db.flush()
    _load(request, db, cal)  # read it now, so the parent sees right away whether it worked
    bump_version(db)
    db.commit()
    return redirect("/portal/school?notice=added")


def _cal_or_404(db: Session, cal_id: int) -> SchoolCalendar:
    cal = db.get(SchoolCalendar, cal_id)
    if cal is None:
        raise HTTPException(404, "Not found")
    return cal


@router.post("/portal/school/{cal_id}/kids")
async def school_kids(request: Request, cal_id: int, parent: Member = Depends(require_parent),
                      db: Session = Depends(get_db)):
    cal = _cal_or_404(db, cal_id)
    form = await request.form()
    kids = {str(m.id): m for m in active_members(db) if not m.is_parent}
    people = [kids[i] for i in form.getlist("member_ids") if i in kids]
    if people:
        cal.members = people
        bump_version(db)
        db.commit()
    return redirect("/portal/school?notice=saved")


@router.post("/portal/school/{cal_id}/refresh")
def school_refresh(request: Request, cal_id: int, parent: Member = Depends(require_parent),
                   db: Session = Depends(get_db)):
    _load(request, db, _cal_or_404(db, cal_id))
    db.commit()
    return redirect("/portal/school?notice=refreshed")


@router.post("/portal/school/{cal_id}/remove")
def school_remove(cal_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    db.delete(_cal_or_404(db, cal_id))
    bump_version(db)
    db.commit()
    return redirect("/portal/school?notice=removed")
