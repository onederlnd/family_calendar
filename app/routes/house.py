"""Trash night, guest Wi-Fi and the babysitter page: the wall's Guests screen and the
parent portal's House pages."""

import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_db, is_wall, redirect, render, require_parent
from app.house import (
    WIFI_SECURITY,
    contacts,
    set_wifi_password,
    upcoming,
    wifi_password,
    wifi_qr_svg,
    wifi_ready,
)
from app.models import PICKUP_ICONS, GuestNote, Member, Pickup, Sitter, SitterContact
from app.security import PasscodeError, set_passcode, validate_passcode
from app.sitters import all_sitters, end_sitter_sessions, tonight_note
from app.timeutil import utcnow
from app.services import active_members, bump_version, get_household
from app.routes.wall import WALL_RETURN_SECONDS

router = APIRouter()

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_GUEST_NOTES = 20
PHONE_RE = re.compile(r"^[0-9+()\-. ]{3,30}$")
NOTICES = {
    "saved": ("Saved.", "ok"),
    "added": ("Added.", "ok"),
    "removed": ("Removed.", "ok"),
    "wifi_off": ("Wi-Fi code removed from the Welcome screen.", "ok"),
}


def _ctx(request: Request, parent: Member, **extra) -> dict:
    return {"parent": parent, "idle_seconds": request.state.idle_seconds, **extra}


def _today(db: Session) -> date:
    return datetime.now(ZoneInfo(get_household(db).timezone)).date()


def _kids(db: Session) -> list[Member]:
    return [m for m in active_members(db) if not m.is_parent]


# ---------- The wall's Guests screen ----------


@router.get("/guests")
def guests_page(request: Request, note: int = 0, db: Session = Depends(get_db)):
    """The open Welcome screen: anything a guest can see without a code."""
    settings = request.app.state.settings
    h = get_household(db)
    show_wifi = wifi_ready(h, settings)
    return render(
        request,
        "guests.html",
        {
            "household": h,
            "members": active_members(db),
            "wifi_qr": wifi_qr_svg(h, settings) if show_wifi else None,
            "wifi_pass": wifi_password(h, settings) if show_wifi else "",
            "note_sent": bool(note),
            "idle_seconds": WALL_RETURN_SECONDS if is_wall(request) else 0,
        },
    )


@router.post("/guests/note")
def guest_note(name: str = Form(""), text: str = Form(""), db: Session = Depends(get_db)):
    """A guest's note to the family. Anyone on the home network can send one, so they're
    short and only the newest MAX_GUEST_NOTES unread ones are kept."""
    text = text.strip()[:500]
    if text:
        db.add(GuestNote(household_id=get_household(db).id, name=name.strip()[:40] or None, text=text))
        db.flush()
        unread = list(db.scalars(select(GuestNote).where(GuestNote.seen.is_(False)).order_by(GuestNote.id.desc())))
        for old in unread[MAX_GUEST_NOTES:]:
            db.delete(old)
        db.commit()
    return redirect("/guests?note=1#note")


@router.post("/portal/notes/{note_id}/seen")
def note_seen(note_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    note = db.get(GuestNote, note_id)
    if note is not None:
        db.delete(note)  # read and done: nothing to keep
        db.commit()
    return redirect("/portal")


# ---------- Portal: House ----------


@router.get("/portal/house")
def house_page(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    settings = request.app.state.settings
    h = get_household(db)
    return render(
        request,
        "portal/house.html",
        _ctx(request, parent, household=h, next_up=upcoming(db, _today(db)), contacts=contacts(db), sitters=all_sitters(db),
             wifi_on=wifi_ready(h, settings)),
    )


# ---------- Pickups ----------


def _pickups_page(request, db, parent, notice=None, values=None, errors=None, status=200):
    h = get_household(db)
    return render(
        request,
        "portal/pickups.html",
        _ctx(request, parent, household=h, pickups=upcoming(db, _today(db)), icons=PICKUP_ICONS,
             values=values or {"name": "", "icon": PICKUP_ICONS[0], "next_date": "", "every_weeks": "1"},
             errors=errors or {}, notice=NOTICES.get(notice or "")),
        status,
    )


@router.get("/portal/pickups")
def pickups_page(
    request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    return _pickups_page(request, db, parent, notice)


@router.post("/portal/pickups/new")
def pickup_add(
    request: Request,
    name: str = Form(""),
    icon: str = Form(""),
    next_date: str = Form(""),
    every_weeks: str = Form("1"),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    values = {"name": name.strip()[:30], "icon": icon, "next_date": next_date, "every_weeks": every_weeks}
    errors = {}
    if not values["name"]:
        errors["name"] = "Give it a name, like Trash or Recycling."
    if icon not in PICKUP_ICONS:
        errors["icon"] = "Pick a picture."
    try:
        day = date.fromisoformat(next_date)
    except ValueError:
        day = None
        errors["next_date"] = "Pick the next pickup day."
    if every_weeks not in ("1", "2"):
        errors["every_weeks"] = "Pick how often."
    if errors:
        return _pickups_page(request, db, parent, values=values, errors=errors, status=400)
    db.add(Pickup(household_id=get_household(db).id, name=values["name"], icon=icon, next_date=day,
                  every_weeks=int(every_weeks)))
    bump_version(db)
    db.commit()
    return redirect("/portal/pickups?notice=added")


@router.post("/portal/pickups/time")
def pickup_time(reminder_from: str = Form(""), parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    if TIME_RE.match(reminder_from):
        get_household(db).pickup_reminder_from = reminder_from
        bump_version(db)
        db.commit()
    return redirect("/portal/pickups?notice=saved")


@router.post("/portal/pickups/{pickup_id}/remove")
def pickup_remove(pickup_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    p = db.get(Pickup, pickup_id)
    if p is None:
        raise HTTPException(404)
    db.delete(p)
    bump_version(db)
    db.commit()
    return redirect("/portal/pickups?notice=removed")


# ---------- Guest Wi-Fi ----------


@router.get("/portal/wifi")
def wifi_page(
    request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    h = get_household(db)
    values = {"name": h.wifi_name or "", "security": h.wifi_security, "hidden": h.wifi_hidden}
    return render(request, "portal/wifi.html",
                  _ctx(request, parent, values=values, has_password=bool(h.wifi_password_enc), security=WIFI_SECURITY,
                       errors={}, notice=NOTICES.get(notice or "")))


@router.post("/portal/wifi")
def wifi_save(
    request: Request,
    name: str = Form(""),
    password: str = Form(""),
    security: str = Form("WPA"),
    hidden: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    h = get_household(db)
    values = {"name": name.strip(), "security": security, "hidden": bool(hidden)}
    errors = {}
    if not values["name"] or len(values["name"]) > 32:
        errors["name"] = "Type your Wi-Fi network's name (up to 32 characters)."
    if security not in WIFI_SECURITY:
        errors["security"] = "Pick one."
    keeping = security != "nopass" and not password and h.wifi_password_enc
    if security == "WPA" and not keeping and not 8 <= len(password) <= 63:
        errors["password"] = "WPA passwords are 8 to 63 characters."
    elif security == "WEP" and not keeping and not password:
        errors["password"] = "Type the password."
    if errors:
        return render(request, "portal/wifi.html",
                      _ctx(request, parent, values=values, has_password=bool(h.wifi_password_enc),
                           security=WIFI_SECURITY, errors=errors, notice=None), 400)
    h.wifi_name, h.wifi_security, h.wifi_hidden = values["name"], security, values["hidden"]
    if security == "nopass":
        h.wifi_password_enc = None
    elif password:  # blank keeps the saved one
        set_wifi_password(h, request.app.state.settings, password)
    bump_version(db)
    db.commit()
    return redirect("/portal/wifi?notice=saved")


@router.post("/portal/wifi/off")
def wifi_off(parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    h = get_household(db)
    h.wifi_name = h.wifi_password_enc = None
    h.wifi_security, h.wifi_hidden = "WPA", False
    bump_version(db)
    db.commit()
    return redirect("/portal/wifi?notice=wifi_off")


# ---------- Babysitter info ----------


def _sitter_page(request, db, parent, notice=None, errors=None, contact=None, status=200):
    return render(
        request,
        "portal/sitter.html",
        _ctx(request, parent, household=get_household(db), kids=_kids(db), contacts=contacts(db),
             sitters=all_sitters(db), now=utcnow(), note=tonight_note(get_household(db), utcnow()),
             contact=contact or {"name": "", "phone": ""}, errors=errors or {}, notice=NOTICES.get(notice or "")),
        status,
    )


@router.get("/portal/sitter")
def sitter_page(
    request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    return _sitter_page(request, db, parent, notice)


@router.post("/portal/sitter")
async def sitter_save(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    form = await request.form()
    h = get_household(db)
    h.home_address = (str(form.get("home_address", "")).strip()[:200]) or None
    h.sitter_notes = (str(form.get("sitter_notes", "")).strip()[:2000]) or None
    for kid in _kids(db):
        bedtime = str(form.get(f"bedtime_{kid.id}", "")).strip()
        kid.bedtime = bedtime if TIME_RE.match(bedtime) else None
        kid.care_notes = str(form.get(f"care_notes_{kid.id}", "")).strip()[:500] or None
    bump_version(db)
    db.commit()
    return redirect("/portal/sitter?notice=saved")


@router.post("/portal/sitter/contacts/new")
def contact_add(
    request: Request,
    name: str = Form(""),
    phone: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    contact = {"name": name.strip()[:60], "phone": phone.strip()}
    errors = {}
    if not contact["name"]:
        errors["name"] = "Who is it? Like Mom's cell or Grandma."
    if not PHONE_RE.match(contact["phone"]) or not any(c.isdigit() for c in contact["phone"]):
        errors["phone"] = "Type a phone number."
    if errors:
        return _sitter_page(request, db, parent, errors=errors, contact=contact, status=400)
    db.add(SitterContact(household_id=get_household(db).id, name=contact["name"], phone=contact["phone"],
                         sort_order=len(contacts(db))))
    bump_version(db)
    db.commit()
    return redirect("/portal/sitter?notice=added#contacts")


@router.post("/portal/sitter/contacts/{contact_id}/remove")
def contact_remove(contact_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    c = db.get(SitterContact, contact_id)
    if c is None:
        raise HTTPException(404)
    db.delete(c)
    bump_version(db)
    db.commit()
    return redirect("/portal/sitter?notice=removed#contacts")


# ---------- Welcome screen text ----------

WELCOME_FIELDS = {"welcome_message": 500, "where_things": 2000, "how_things": 2000, "pet_notes": 2000}


@router.get("/portal/welcome")
def welcome_page(
    request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    return render(request, "portal/welcome.html",
                  _ctx(request, parent, household=get_household(db), notice=NOTICES.get(notice or "")))


@router.post("/portal/welcome")
async def welcome_save(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    form = await request.form()
    h = get_household(db)
    for field, limit in WELCOME_FIELDS.items():
        setattr(h, field, str(form.get(field, "")).strip()[:limit] or None)
    bump_version(db)
    db.commit()
    return redirect("/portal/welcome?notice=saved")


# ---------- Tonight's note ----------


@router.post("/portal/sitter/tonight")
def tonight_save(note: str = Form(""), parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    """Shows on the babysitter page until noon tomorrow, then clears itself."""
    h = get_household(db)
    note = note.strip()[:1000]
    if note:
        tz = ZoneInfo(h.timezone)
        tomorrow = datetime.now(tz).date() + timedelta(days=1)
        h.tonight_note = note
        h.tonight_note_until = datetime.combine(tomorrow, time(12, 0), tzinfo=tz).astimezone(timezone.utc)
    else:
        h.tonight_note = h.tonight_note_until = None
    db.commit()
    return redirect("/portal/sitter?notice=saved")


# ---------- Babysitter codes ----------


def _sitter_or_404(db: Session, sitter_id: int) -> Sitter:
    s = db.get(Sitter, sitter_id)
    if s is None:
        raise HTTPException(404)
    return s


def _sitter_form(request, db, parent, sitter=None, values=None, errors=None, status=200):
    if values is None:
        tz = ZoneInfo(get_household(db).timezone)
        until = sitter.works_until.astimezone(tz) if sitter and sitter.works_until else None
        values = {
            "name": sitter.name if sitter else "",
            "enabled": sitter.enabled if sitter else True,
            "limit": "until" if until else "always",
            "until_date": until.date().isoformat() if until else (datetime.now(tz).date() + timedelta(days=1)).isoformat(),
            "until_time": until.strftime("%H:%M") if until else "12:00",
        }
    return render(request, "portal/sitter_form.html",
                  _ctx(request, parent, sitter=sitter, values=values, errors=errors or {}), status)


@router.get("/portal/sitters/new")
def sitter_new(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _sitter_form(request, db, parent)


@router.get("/portal/sitters/{sitter_id}")
def sitter_edit(request: Request, sitter_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _sitter_form(request, db, parent, _sitter_or_404(db, sitter_id))


def _save_sitter(request, db, parent, sitter, name, passcode, passcode_confirm, limit, until_date, until_time, enabled):
    values = {"name": name.strip(), "enabled": bool(enabled), "limit": limit,
              "until_date": until_date, "until_time": until_time}
    errors = {}
    if not 1 <= len(values["name"]) <= 40:
        errors["name"] = "Type their name."
    code = None
    if passcode or sitter is None:
        try:
            code = validate_passcode(passcode, passcode_confirm)
        except PasscodeError as e:
            errors["passcode"] = str(e)
    until = None
    if limit == "until":
        tz = ZoneInfo(get_household(db).timezone)
        try:
            until = datetime.combine(date.fromisoformat(until_date), time.fromisoformat(until_time), tzinfo=tz)
        except ValueError:
            errors["until"] = "Pick a day and time."
        else:
            if until <= datetime.now(tz):
                errors["until"] = "Pick a time that hasn't passed yet."
    elif limit != "always":
        errors["until"] = "Pick one."
    if errors:
        return _sitter_form(request, db, parent, sitter, values, errors, 400)

    if sitter is None:
        sitter = Sitter(household_id=get_household(db).id, name=values["name"])
        db.add(sitter)
    sitter.name = values["name"]
    sitter.enabled = values["enabled"] if sitter.id else True
    sitter.works_until = until.astimezone(timezone.utc) if until else None
    if code:
        set_passcode(sitter, code)
        if sitter.id:
            end_sitter_sessions(db, sitter.id)  # a new code signs out anyone using the old one
    db.commit()
    return redirect("/portal/sitter?notice=saved#codes")


@router.post("/portal/sitters/new")
def sitter_create(
    request: Request,
    name: str = Form(""),
    passcode: str = Form(""),
    passcode_confirm: str = Form(""),
    limit: str = Form("always"),
    until_date: str = Form(""),
    until_time: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    return _save_sitter(request, db, parent, None, name, passcode, passcode_confirm, limit, until_date, until_time, "1")


@router.post("/portal/sitters/{sitter_id}")
def sitter_update(
    request: Request,
    sitter_id: int,
    name: str = Form(""),
    passcode: str = Form(""),
    passcode_confirm: str = Form(""),
    limit: str = Form("always"),
    until_date: str = Form(""),
    until_time: str = Form(""),
    enabled: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    sitter = _sitter_or_404(db, sitter_id)
    return _save_sitter(request, db, parent, sitter, name, passcode, passcode_confirm, limit, until_date, until_time, enabled)


@router.post("/portal/sitters/{sitter_id}/remove")
def sitter_remove(sitter_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    db.delete(_sitter_or_404(db, sitter_id))  # their sessions go with them
    db.commit()
    return redirect("/portal/sitter?notice=removed#codes")
