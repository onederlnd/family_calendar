"""A kid's two-home schedule (shared custody), set on their page in Parents → Family."""

from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from app.deps import get_db, redirect, require_parent
from app.homes import RangeError, parse_ranges
from app.models import CUSTOM_DATES, HOME_PATTERNS, HomePlan, Member
from app.routes.portal import member_page
from app.routes.routines import TIME_RE
from app.services import bump_version, get_active_member

router = APIRouter()


@router.post("/portal/members/{member_id}/homes")
def homes_save(
    request: Request,
    member_id: int,
    enabled: str = Form(""),
    home1: str = Form(""),
    home2: str = Form(""),
    pattern: str = Form(""),
    start: str = Form(""),
    handoff: str = Form(""),
    custom: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    member = get_active_member(db, member_id)
    if member is None or member.is_parent:
        raise HTTPException(404, "Not found")
    values = {"enabled": bool(enabled), "home1": home1.strip(), "home2": home2.strip(), "pattern": pattern,
              "start": start.strip(), "handoff": handoff.strip(), "custom": custom.strip()}
    errors = {}
    for key in ("home1", "home2"):
        if not values[key]:
            errors[key] = "Name the home."
        elif len(values[key]) > 20:
            errors[key] = "Up to 20 characters."
    if pattern not in HOME_PATTERNS:
        errors["pattern"] = "Pick how they switch."
    try:
        start_day = date.fromisoformat(values["start"])
    except ValueError:
        start_day = None
        errors["start"] = "Pick a date."
    if not TIME_RE.match(values["handoff"]):
        errors["handoff"] = "Pick a time."
    if pattern == CUSTOM_DATES:
        try:
            if not parse_ranges(values["custom"]) and values["enabled"]:
                errors["custom"] = "Add at least one stay, like 2026-12-20 to 2026-12-27."
        except RangeError as e:
            errors["custom"] = str(e)
    if errors:
        return member_page(request, db, parent, member, home=values, home_errors=errors, status_code=400)

    plan = db.get(HomePlan, member.id) or HomePlan(member_id=member.id)
    plan.enabled = values["enabled"]
    plan.home1, plan.home2, plan.pattern = values["home1"], values["home2"], pattern
    plan.start, plan.handoff, plan.custom = start_day, values["handoff"], values["custom"]
    db.add(plan)
    bump_version(db)
    db.commit()
    return redirect(f"/portal/members/{member.id}?notice=homes_saved")
