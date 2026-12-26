"""First-run setup, unlocking the parent portal, and managing family members."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from app.deps import NEXT_COOKIE, after_add, get_db, is_https, is_wall, redirect, render, require_parent, safe_next
from app.phones import disconnect_member
from app.portal_home import needs_you, tiles
from app.homes import where
from app.models import (
    AVATAR_CHOICES, AVATAR_IMAGES, AVATARS, COLOR_VALUES, COLORS, HOME_PATTERNS, KID, PARENT, WEEK_ON_OFF, HomePlan,
    REWARDS, Member,
)
from app.security import (
    SESSION_COOKIE,
    PasscodeError,
    try_passcode,
    end_member_sessions,
    end_session,
    set_passcode,
    start_session,
    validate_passcode,
)
from app.services import active_members, active_parents, bump_version, get_active_member, get_household
from app.stars import pet_name

router = APIRouter()

KEYPAD_IDLE_SECONDS = 60  # keypad page returns to the wall if nobody finishes

# Messages shown after a redirect, keyed by ?notice=... (never echo raw query text).
NOTICES = {
    "welcome": ("You're all set. Next, add the rest of your family under Family.", "ok"),
    "add_done": ("Added.", "ok"),
    "approved": ("Approved.", "ok"),
    "approved_all": ("All approved.", "ok"),
    "sent_back": ("Sent back to the chore list.", "ok"),
    "added": ("Member added.", "ok"),
    "saved": ("Changes saved.", "ok"),
    "removed": ("Member removed.", "ok"),
    "pin_saved": ("Phone PIN saved.", "ok"),
    "pin_cleared": ("Phone PIN cleared. They pick a new one on their phone.", "ok"),
    "pin_bad": ("Pick 4 digits that aren't in a row or all the same.", "error"),
    "homes_saved": ("Two-home schedule saved.", "ok"),
    "cant_remove_self": ("You can't remove yourself. Ask another parent to do it.", "error"),
    "last_parent": ("There must always be at least one parent.", "error"),
}


def _login(request: Request, db: Session, member: Member, url: str):
    settings = request.app.state.settings
    idle = settings.portal_idle_minutes_wall if is_wall(request) else settings.portal_idle_minutes_other
    token = start_session(db, member, idle)
    response = redirect(url)
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict", secure=is_https(request))
    return response


def _clean_member_fields(name: str, color: str, avatar: str = "", birthday: str = "") -> tuple[dict, dict]:
    values = {"name": name.strip(), "color": color, "avatar": avatar, "birthday": birthday.strip()}
    errors = {}
    if not 1 <= len(values["name"]) <= 40:
        errors["name"] = "Enter a name (up to 40 characters)."
    if color not in COLOR_VALUES:
        errors["color"] = "Pick a color."
    if avatar and avatar not in AVATAR_CHOICES:
        errors["avatar"] = "Pick a picture from the list."
    if values["birthday"]:
        try:
            when = date.fromisoformat(values["birthday"])
        except ValueError:
            when = None
        if when is None or not date(1900, 1, 1) <= when <= date.today():
            errors["birthday"] = "Pick a date in the past."
    return values, errors


def _show_on(form_had_it: str, today: str, chores: str, chip: str) -> dict:
    """The "Show on the wall" ticks. A form without them (older pages, scripts) shows everyone."""
    if not form_had_it:
        return {"show_today": True, "show_chores": True, "show_chip": True}
    return {"show_today": bool(today), "show_chores": bool(chores), "show_chip": bool(chip)}


def _member_extras(values: dict) -> dict:
    """The optional fields, ready to save."""
    return {
        "avatar": values["avatar"] or None,
        "birthday": date.fromisoformat(values["birthday"]) if values["birthday"] else None,
        "show_today": values["show_today"],
        "show_chores": values["show_chores"],
        "show_chip": values["show_chip"],
    }


def _next_sort_order(db: Session) -> int:
    members = active_members(db)
    return (max(m.sort_order for m in members) + 1) if members else 0


# ---------- Unlock / lock ----------


@router.get("/portal/unlock")
def unlock_choose(request: Request, db: Session = Depends(get_db)):
    parents = active_parents(db)
    if not parents:
        return redirect("/setup")
    if len(parents) == 1:
        return redirect(f"/portal/unlock/{parents[0].id}")
    return render(request, "portal/unlock_choose.html", {"parents": parents, "idle_seconds": KEYPAD_IDLE_SECONDS})


def _keypad(request: Request, db: Session, parent: Member, message: str | None = None, status_code: int = 200):
    return render(
        request,
        "portal/keypad.html",
        {
            "parent": parent,
            "message": message,
            "idle_seconds": KEYPAD_IDLE_SECONDS,
            "other_parents": len(active_parents(db)) > 1,
        },
        status_code=status_code,
    )


@router.get("/portal/unlock/{member_id}")
def unlock_keypad(request: Request, member_id: int, db: Session = Depends(get_db)):
    parent = get_active_member(db, member_id)
    if parent is None or not parent.is_parent:
        return redirect("/portal/unlock")
    return _keypad(request, db, parent)


@router.post("/portal/unlock/{member_id}")
def unlock_submit(request: Request, member_id: int, passcode: str = Form(""), db: Session = Depends(get_db)):
    parent = get_active_member(db, member_id)
    if parent is None or not parent.is_parent:
        return redirect("/portal/unlock")

    result = try_passcode(db, parent, passcode.strip())
    if result.ok:
        # Unlocked part way through first-run setup (say, after a power cut): pick it back up.
        if not get_household(db).setup_done:
            return _login(request, db, parent, "/setup/kids")
        wanted = safe_next(request.cookies.get(NEXT_COOKIE), "/portal")
        response = _login(request, db, parent, wanted if wanted.startswith("/portal/") else "/portal")
        response.delete_cookie(NEXT_COOKIE)
        return response
    if result.locked_seconds:
        wait = result.locked_seconds
        when = f"{wait} seconds" if wait < 90 else f"{round(wait / 60)} minutes"
        return _keypad(request, db, parent, f"Too many wrong tries. Try again in {when}.", status_code=429)
    tries = "1 try" if result.attempts_left == 1 else f"{result.attempts_left} tries"
    return _keypad(request, db, parent, f"Wrong passcode. {tries} left.", status_code=401)


@router.post("/portal/lock")
def lock(request: Request, db: Session = Depends(get_db)):
    end_session(db, request.cookies.get(SESSION_COOKIE))
    response = redirect("/")
    response.delete_cookie(SESSION_COOKIE)
    return response


# ---------- Portal: members ----------


def _portal_context(request: Request, parent: Member, **extra) -> dict:
    return {"parent": parent, "idle_seconds": request.state.idle_seconds, **extra}


@router.get("/portal/add")
def portal_add(request: Request, parent: Member = Depends(require_parent)):
    """Everything the + button can add (the button opens this as a sheet; this page is for no-script browsers)."""
    return render(request, "portal/add.html", _portal_context(request, parent))


@router.get("/portal")
def portal_home(
    request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    waiting = needs_you(db)
    return render(
        request,
        "portal/home.html",
        _portal_context(
            request,
            parent,
            needs=waiting,
            today=datetime.now(ZoneInfo(get_household(db).timezone)).date(),
            tiles=tiles(db, request.app.state.settings, len(waiting["approvals"])),
            notice=NOTICES.get(notice or ""),
            show_intro=not parent.parents_intro_seen,
        ),
    )


@router.post("/portal/intro/seen")
def intro_seen(parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    """The first-time "how Parents works" is closed: don't show it to this parent again."""
    parent.parents_intro_seen = True
    db.commit()
    return redirect("/portal")


@router.get("/portal/family")
def family_page(
    request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    return render(
        request,
        "portal/family.html",
        _portal_context(request, parent, members=active_members(db), notice=NOTICES.get(notice or "")),
    )


@router.get("/portal/members/new")
def member_new_form(request: Request, role: str = KID, parent: Member = Depends(require_parent)):
    role = PARENT if role == PARENT else KID
    return render(
        request,
        "portal/member_form.html",
        _portal_context(
            request, parent, member=None, values={"role": role, "color": COLORS[0][0], "show_today": True, "show_chores": True, "show_chip": True}, errors={}, colors=COLORS,
            avatars=AVATARS, avatar_images=AVATAR_IMAGES,
        ),
    )


@router.post("/portal/members/new")
def member_create(
    request: Request,
    name: str = Form(""),
    role: str = Form(KID),
    color: str = Form(""),
    avatar: str = Form(""),
    birthday: str = Form(""),
    show_today: str = Form(""),
    show_chores: str = Form(""),
    show_chip: str = Form(""),
    show_on_form: str = Form(""),
    passcode: str = Form(""),
    passcode_confirm: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    values, errors = _clean_member_fields(name, color, avatar, birthday)
    values.update(_show_on(show_on_form, show_today, show_chores, show_chip))
    values["role"] = PARENT if role == PARENT else KID
    code = None
    if values["role"] == PARENT:
        try:
            code = validate_passcode(passcode, passcode_confirm)
        except PasscodeError as e:
            errors["passcode"] = str(e)
    if errors:
        return render(
            request,
            "portal/member_form.html",
            _portal_context(request, parent, member=None, values=values, errors=errors, colors=COLORS, avatars=AVATARS, avatar_images=AVATAR_IMAGES),
            status_code=400,
        )

    member = Member(
        household_id=parent.household_id,
        name=values["name"],
        color=values["color"],
        role=values["role"],
        sort_order=_next_sort_order(db),
        **_member_extras(values),
    )
    if code:
        set_passcode(member, code)
    db.add(member)
    bump_version(db)
    db.commit()
    return after_add(request, "/portal/family?notice=added")


def _member_or_404(db: Session, member_id: int) -> Member:
    member = get_active_member(db, member_id)
    if member is None:
        raise HTTPException(404, "Member not found")
    return member


def member_page(request: Request, db: Session, parent: Member, member: Member, *, values: dict | None = None,
                errors: dict | None = None, home: dict | None = None, home_errors: dict | None = None,
                notice: tuple | None = None, status_code: int = 200):
    """A member's edit page. Kids' pages also have the two-homes form (app.routes.homes)."""
    if values is None:
        values = {
            "name": member.name, "color": member.color, "role": member.role, "avatar": member.avatar or "",
            "birthday": member.birthday.isoformat() if member.birthday else "",
            "pet_name": pet_name(member),
            "show_today": member.show_today, "show_chores": member.show_chores, "show_chip": member.show_chip,
            "rewards": member.rewards,
            "pet_gifts": member.pet_gifts,
        }
    extra = {}
    if not member.is_parent:
        now = datetime.now(ZoneInfo(get_household(db).timezone))
        extra = {"home": home or home_values(db.get(HomePlan, member.id), now.date()),
                 "home_errors": home_errors or {}, "patterns": HOME_PATTERNS,
                 "home_now": home_line(db.get(HomePlan, member.id), now)}
    return render(
        request,
        "portal/member_form.html",
        _portal_context(request, parent, member=member, values=values, errors=errors or {}, colors=COLORS,
                        avatars=AVATARS, avatar_images=AVATAR_IMAGES, notice=notice, rewards=REWARDS, **extra),
        status_code=status_code,
    )


def home_values(plan: HomePlan | None, today: date) -> dict:
    if plan is None:
        return {"enabled": False, "home1": "Mom's", "home2": "Dad's", "pattern": WEEK_ON_OFF,
                "start": today.isoformat(), "handoff": "17:00", "custom": ""}
    return {"enabled": plan.enabled, "home1": plan.home1, "home2": plan.home2, "pattern": plan.pattern,
            "start": plan.start.isoformat(), "handoff": plan.handoff, "custom": plan.custom or ""}


def home_line(plan: HomePlan | None, now: datetime) -> str | None:
    w = where(plan, now)
    return w.line(now) if w else None


@router.get("/portal/members/{member_id}")
def member_edit_form(
    request: Request, member_id: int, notice: str | None = None, parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    return member_page(request, db, parent, _member_or_404(db, member_id), notice=NOTICES.get(notice or ""))


@router.post("/portal/members/{member_id}")
def member_update(
    request: Request,
    member_id: int,
    name: str = Form(""),
    color: str = Form(""),
    avatar: str = Form(""),
    birthday: str = Form(""),
    pet_name_text: str = Form("", alias="pet_name"),
    show_today: str = Form(""),
    show_chores: str = Form(""),
    show_chip: str = Form(""),
    show_on_form: str = Form(""),
    rewards: str = Form(""),
    gifts_form: str = Form(""),
    pet_gifts: str = Form(""),
    passcode: str = Form(""),
    passcode_confirm: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    member = _member_or_404(db, member_id)
    values, errors = _clean_member_fields(name, color, avatar, birthday)
    values["role"] = member.role
    values.update(_show_on(show_on_form, show_today, show_chores, show_chip))
    values["pet_name"] = pet_name_text.strip()
    values["rewards"] = rewards if rewards in REWARDS else member.rewards
    values["pet_gifts"] = bool(pet_gifts) if gifts_form else member.pet_gifts  # older forms leave it as is
    if len(values["pet_name"]) > 20:
        errors["pet_name"] = "Up to 20 characters."
    code = None
    if member.is_parent and (passcode or passcode_confirm):
        try:
            code = validate_passcode(passcode, passcode_confirm)
        except PasscodeError as e:
            errors["passcode"] = str(e)
    if errors:
        return member_page(request, db, parent, member, values=values, errors=errors, status_code=400)

    member.name = values["name"]
    member.color = values["color"]
    for key, value in _member_extras(values).items():
        setattr(member, key, value)
    if not member.is_parent:
        member.rewards = values["rewards"]
        member.pet_gifts = values["pet_gifts"]
    if member.pet_kind and values["pet_name"] != pet_name(member):
        member.pet_name = values["pet_name"] or None  # empty: back to the pet's own name
    if code:
        set_passcode(member, code)  # also clears any lockout
    bump_version(db)
    db.commit()
    return redirect("/portal/family?notice=saved")


@router.post("/portal/members/{member_id}/remove")
def member_remove(
    request: Request, member_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    member = _member_or_404(db, member_id)
    if member.id == parent.id:
        return redirect("/portal/family?notice=cant_remove_self")
    if member.is_parent and len(active_parents(db)) <= 1:
        return redirect("/portal/family?notice=last_parent")
    member.active = False
    end_member_sessions(db, member.id)
    disconnect_member(db, member)
    bump_version(db)
    db.commit()
    return redirect("/portal/family?notice=removed")
