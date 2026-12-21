"""Three setup steps that can be skipped, between Routines and Weather:

- Google: connect a Google account and say who each calendar is for (Google returns here).
- School: hours, who goes, and the days-off link (or tap the days later).
- Backups: nightly backups, a copy on a USB stick, and installing updates overnight.
"""

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy import select
from starlette.datastructures import FormData
from sqlalchemy.orm import Session

from app.backup import usb_drives, usb_label
from app.deps import get_db, redirect, require_parent
from app.google import oauth
from app.models import KID, GoogleAccount, Member, SchoolCalendar
from app.routes import google as google_routes
from app.routes import school as school_routes
from app.routes.setup import _page
from app.services import active_members, bump_version, get_household

router = APIRouter()

SETUP_NOTICES = {
    "connected": ("Connected. Now say who each calendar is for.", "ok"),
    "cal_made": ("Made a new calendar in Google.", "ok"),
    "make_failed": ("Google didn't make the calendar. Check the internet connection and try again.", "error"),
    "cant_make": ("To make calendars from here, connect again and allow it.", "error"),
    "name_needed": ("Give the new calendar a name first.", "error"),
    "not_configured": ("Google sign-in isn't set up on this calendar yet. You can skip this for now.", "error"),
    "relay_address": ("Google can only send you back to a home address (like 192.168.1.50 or a Tailscale name). "
                      "Open setup by one of those, or skip this for now.", "error"),
    "saved": ("Saved.", "ok"),
}


def _kids(db: Session) -> list[Member]:
    return [m for m in active_members(db) if m.role == KID]


# ---------- Google ----------


@router.get("/setup/google")
def google_step(request: Request, notice: str | None = None, parent: Member = Depends(require_parent),
                db: Session = Depends(get_db)):
    settings = request.app.state.settings
    accounts = list(db.scalars(select(GoogleAccount).order_by(GoogleAccount.id)))
    return _page(request, "google", "google", household=get_household(db), parent=parent, accounts=accounts,
                 members=active_members(db), can_manage=oauth.can_manage, configured=settings.google_configured,
                 one_tap=settings.google_use_relay, notice=SETUP_NOTICES.get(notice or ""),
                 next_url="/setup/google")


@router.post("/setup/google")
async def google_step_save(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    google_routes._apply_who(db, await request.form())
    bump_version(db)
    db.commit()
    request.app.state.sync.trigger()
    return redirect("/setup/school")


# ---------- School ----------


def _school_page(request, db, values=None, errors=None, status_code=200):
    kids = _kids(db)
    cal = db.scalars(select(SchoolCalendar).order_by(SchoolCalendar.id)).first()
    if values is None:
        values = {"name": cal.name if cal else "", "url": cal.url if cal else "",
                  "member_ids": [str(m.id) for m in (cal.members if cal else kids)],
                  "day_from": cal.day_from if cal else "08:00", "day_until": cal.day_until if cal else "15:00"}
    return _page(request, "school", "school", household=get_household(db), kids=kids, values=values,
                 errors=errors or {}, existing=cal, status_code=status_code)


@router.get("/setup/school")
def school_step(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    if not _kids(db):
        return redirect("/setup/backups")
    return _school_page(request, db)


@router.post("/setup/school")
async def school_step_save(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    form = await request.form()
    # The name is optional here: "School" until the parent names it in Parents -> School.
    items = [(k, v) for k, v in form.multi_items() if k != "name"]
    items.append(("name", str(form.get("name") or "").strip() or "School"))
    values, errors, people = school_routes._clean(db, FormData(items))
    if errors:
        return _school_page(request, db, values, errors, status_code=400)
    cal = db.scalars(select(SchoolCalendar).order_by(SchoolCalendar.id)).first()
    if cal is None:  # going Back and Next again changes the same school
        cal = SchoolCalendar(household_id=parent.household_id, name=values["name"], url="")
        db.add(cal)
    cal.name, cal.members = values["name"], people
    school_routes._apply_year_and_hours(cal, values)
    db.flush()
    loaded = school_routes._relink(request, db, cal, values["url"])
    bump_version(db)
    db.commit()
    if not loaded:
        return _school_page(request, db, values,
                            {"url": "Saved, but that link didn't load. Check it, or leave it empty and tap the days "
                                    "off later in Parents → School."}, status_code=400)
    return redirect("/setup/backups")


# ---------- Backups ----------


@router.get("/setup/backups")
def backups_step(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    drives = usb_drives()
    return _page(request, "backups", "backups", household=get_household(db),
                 usb_drive=usb_label(drives[0]) if drives else None, hour=request.app.state.settings.backup_hour)


@router.post("/setup/backups")
def backups_step_save(nightly: str = Form(""), usb: str = Form(""), overnight: str = Form(""),
                      parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    h = get_household(db)
    h.nightly_backups, h.backup_to_usb, h.auto_update = nightly == "1", usb == "1", overnight == "1"
    db.commit()
    return redirect("/setup/weather")
