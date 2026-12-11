"""Trash night, guest Wi-Fi and the babysitter page: the wall's Guests screen and the
parent portal's House pages."""

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from app.deps import get_db, is_wall, redirect, render, require_parent
from app.house import (
    WIFI_SECURITY,
    contacts,
    set_wifi_password,
    sitter_ready,
    upcoming,
    wifi_password,
    wifi_qr_svg,
    wifi_ready,
)
from app.models import PICKUP_ICONS, Member, Pickup, SitterContact
from app.services import active_members, bump_version, get_household
from app.routes.wall import WALL_RETURN_SECONDS

router = APIRouter()

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
PHONE_RE = re.compile(r"^[0-9+()\-. ]{3,30}$")
NOTICES = {
    "saved": ("Saved.", "ok"),
    "added": ("Added.", "ok"),
    "removed": ("Removed.", "ok"),
    "wifi_off": ("Wi-Fi code removed from the Guests screen.", "ok"),
}


def _ctx(request: Request, parent: Member, **extra) -> dict:
    return {"parent": parent, "idle_seconds": request.state.idle_seconds, **extra}


def _today(db: Session) -> date:
    return datetime.now(ZoneInfo(get_household(db).timezone)).date()


def _kids(db: Session) -> list[Member]:
    return [m for m in active_members(db) if not m.is_parent]


# ---------- The wall's Guests screen ----------


@router.get("/guests")
def guests_page(request: Request, db: Session = Depends(get_db)):
    settings = request.app.state.settings
    h = get_household(db)
    kids = _kids(db)
    show_wifi = wifi_ready(h, settings)
    return render(
        request,
        "guests.html",
        {
            "household": h,
            "members": active_members(db),
            "kids": [k for k in kids if k.bedtime or k.care_notes],
            "contacts": contacts(db),
            "wifi_qr": wifi_qr_svg(h, settings) if show_wifi else None,
            "wifi_pass": wifi_password(h, settings) if show_wifi else "",
            "has_sitter": sitter_ready(db, h, kids),
            "idle_seconds": WALL_RETURN_SECONDS if is_wall(request) else 0,
        },
    )


# ---------- Portal: House ----------


@router.get("/portal/house")
def house_page(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    settings = request.app.state.settings
    h = get_household(db)
    return render(
        request,
        "portal/house.html",
        _ctx(request, parent, household=h, next_up=upcoming(db, _today(db)), contacts=contacts(db),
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
