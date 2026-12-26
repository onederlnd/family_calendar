"""Parents -> App -> Phones: connect a phone, or disconnect a lost one. And the small API the
phone app itself uses. See app/phones.py for how it fits together."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import phone_ops, phone_snapshot
from app import phones as P
from app.deps import get_db, redirect, render, require_parent
from app.models import Member, PairCode, Phone
from app.portal_home import ago
from app.security import PasscodeError, set_passcode, try_passcode
from app.services import active_members, get_active_member, get_household
from app.timeutil import utcnow

router = APIRouter()

# The code page stays open while someone walks off to find their phone, so it doesn't lock
# after the usual two minutes.
CODE_PAGE_IDLE_SECONDS = 6 * 60

NOTICES = {
    "gone": ("Disconnected. It stops syncing right away.", "ok"),
    "forgotten": ("Taken off the list.", "ok"),
}


def _ctx(request: Request, parent: Member, **extra) -> dict:
    return {"parent": parent, "idle_seconds": request.state.idle_seconds, **extra}


# ---------- Parents -> App -> Phones ----------


@router.get("/portal/phones")
def phones_page(request: Request, notice: str | None = None, parent: Member = Depends(require_parent),
                db: Session = Depends(get_db)):
    now = utcnow()
    rows = [{"phone": p, "synced": ago(p.last_synced_at, now) if p.last_synced_at else None} for p in P.connected(db)]
    return render(request, "portal/phones.html", _ctx(request, parent, rows=rows, notice=NOTICES.get(notice or "")))


@router.get("/portal/phones/new")
def phone_new(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return render(request, "portal/phone_who.html", _ctx(request, parent, members=active_members(db)))


@router.post("/portal/phones/new")
def phone_code(member_id: int = Form(...), parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    member = get_active_member(db, member_id)
    if member is None:
        return redirect("/portal/phones/new")
    P.tidy(db)
    code = P.new_code(db, member)
    db.commit()
    return redirect(f"/portal/phones/connect/{code.id}")


@router.get("/portal/phones/connect/{code_id}")
def phone_connect(request: Request, code_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    code = db.get(PairCode, code_id)
    if code is None:
        return redirect("/portal/phones")
    server = request.scope.get("server") or ("", None)
    urls = P.addresses(server[1] or 8000)
    context = _ctx(request, parent, code=code, member=code.member, state=P.code_state(code), urls=urls,
                   address=urls[0].removeprefix("http://") if urls else None, on_wifi=P.lan_address() is not None,
                   qr=P.qr_svg(code, urls), seconds=max(0, int((code.expires_at - utcnow()).total_seconds())))
    context["idle_seconds"] = max(request.state.idle_seconds, CODE_PAGE_IDLE_SECONDS)
    return render(request, "portal/phone_connect.html", context)


@router.get("/portal/phones/connect/{code_id}/state")
def phone_connect_state(code_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    """The code page asks this every couple of seconds, to move on when the phone does."""
    return {"state": P.code_state(db.get(PairCode, code_id))}


def _phone_or_404(db: Session, phone_id: int) -> Phone:
    phone = db.get(Phone, phone_id)
    if phone is None:
        raise HTTPException(404, "Phone not found")
    return phone


@router.get("/portal/phones/{phone_id}")
def phone_page(request: Request, phone_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    phone = _phone_or_404(db, phone_id)
    synced = ago(phone.last_synced_at, utcnow()) if phone.last_synced_at else None
    return render(request, "portal/phone.html", _ctx(request, parent, phone=phone, synced=synced))


@router.post("/portal/phones/{phone_id}/disconnect")
def phone_disconnect(phone_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    P.disconnect(_phone_or_404(db, phone_id))
    db.commit()
    return redirect("/portal/phones?notice=gone")


@router.post("/portal/members/{member_id}/pin")
def pin_save(member_id: int, pin: str = Form(""), clear: str = Form(""), parent: Member = Depends(require_parent),
             db: Session = Depends(get_db)):
    """A parent sets a kid's phone PIN, or clears a forgotten one so they can pick another."""
    kid = get_active_member(db, member_id)
    if kid is None or kid.is_parent:
        raise HTTPException(404, "Not found")
    if clear:
        P.clear_pin(kid)
    else:
        try:
            set_passcode(kid, P.validate_pin(pin))
        except PasscodeError:
            return redirect(f"/portal/members/{kid.id}?notice=pin_bad#pin")
    # Their own phone asks for a new PIN when there's none, so let it know.
    get_household(db).data_version += 1
    db.commit()
    return redirect(f"/portal/members/{kid.id}?notice={'pin_cleared' if clear else 'pin_saved'}#pin")


# ---------- The phone app's API ----------


class ApiError(HTTPException):
    """An answer the phone app shows as it is: {"detail": {"code": ..., "message": ...}}."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(status, {"code": code, "message": message})


class CodeIn(BaseModel):
    secret: str = Field("", max_length=64)
    number: str = Field("", max_length=20)


class PairIn(CodeIn):
    pin: str = Field("", max_length=8)
    device: str = Field("", max_length=80)


class SyncIn(BaseModel):
    now: datetime  # the phone's clock, to allow for one that's off
    stamp: str = Field("", max_length=80)  # the copy it has
    ops: list[dict] = Field([], max_length=200)


class SwitchIn(BaseModel):
    member_id: int
    pin: str = Field("", max_length=8)


class PinIn(BaseModel):
    pin: str = Field("", max_length=8)


def this_phone(request: Request, db: Session = Depends(get_db)) -> Phone:
    kind, _, token = request.headers.get("authorization", "").partition(" ")
    phone = P.phone_for(db, token.strip()) if kind.lower() == "bearer" else None
    if phone is None:
        raise ApiError(401, "unknown", "The touch screen doesn't know this phone. Connect it again.")
    if phone.revoked_at is not None:
        raise ApiError(410, "erase", "This phone was disconnected.")
    return phone


def _need(member: Member) -> str:
    """What to type to become someone on a phone."""
    return "passcode" if member.is_parent else "pin" if member.passcode_hash else "new_pin"


def _check_pin(db: Session, member: Member, pin: str) -> None:
    result = try_passcode(db, member, pin.strip())  # shares its lockout with the wall's keypad
    if result.ok:
        return
    word = "passcode" if member.is_parent else "PIN"
    if result.locked_seconds:
        wait = result.locked_seconds
        raise ApiError(429, "locked", "Too many wrong tries. Try again in "
                       + (f"{wait} seconds." if wait < 90 else f"{round(wait / 60)} minutes."))
    left = result.attempts_left
    raise ApiError(403, "wrong_pin", f"Wrong {word}. {left} {'try' if left == 1 else 'tries'} left.")


def _snapshot(db: Session, phone: Phone) -> dict:
    household = get_household(db)
    return phone_snapshot.build(db, household, phone, datetime.now(ZoneInfo(household.timezone)))


def _where(request: Request) -> list[str]:
    return P.addresses((request.scope.get("server") or ("", 8000))[1] or 8000)


@router.get("/api/phone/hello")
def hello(db: Session = Depends(get_db)):
    """Is this my family's calendar? Asked before a phone sends anything that matters."""
    household = get_household(db)
    if not household.phone_uid:
        P.calendar_uid(household)
        db.commit()
    return {"app": "family-calendar", "calendar": household.phone_uid}


@router.post("/api/phone/code")
def check_code(data: CodeIn, db: Session = Depends(get_db)):
    """A phone scanned the QR code, or someone typed its number: say whose phone it will be."""
    try:
        code = P.find_code(db, data.secret, data.number)
    except P.PairError as e:
        raise ApiError(400, "code", str(e))
    code.found = True
    db.commit()
    m = code.member
    return {"secret": code.secret, "need": _need(m),
            "member": {"id": m.id, "name": m.name, "color": m.color, "badge": "🐕" if m.avatar_image else m.badge,
                       "picture": bool(m.avatar), "parent": m.is_parent}}


@router.post("/api/phone/connect")
def connect(request: Request, data: PairIn, db: Session = Depends(get_db)):
    """The last step: the PIN (a kid's first time, the one they picked), and the phone is in."""
    try:
        code = P.find_code(db, data.secret, data.number)
    except P.PairError as e:
        raise ApiError(400, "code", str(e))
    member = code.member
    if _need(member) == "new_pin":
        try:
            set_passcode(member, P.validate_pin(data.pin))
        except PasscodeError as e:
            raise ApiError(400, "bad_pin", str(e))
    else:
        _check_pin(db, member, data.pin)
    try:
        P.use_code(db, code)
    except P.PairError as e:
        db.rollback()
        raise ApiError(400, "code", str(e))
    phone, token = P.connect(db, member, data.device)
    phone.last_synced_at = utcnow()
    calendar = P.calendar_uid(get_household(db))
    db.commit()
    return {"token": token, "calendar": calendar, "urls": _where(request), "snapshot": _snapshot(db, phone)}


@router.post("/api/phone/sync")
def sync(request: Request, data: SyncIn, phone: Phone = Depends(this_phone), db: Session = Depends(get_db)):
    """The phone sends its changes, and gets answers and a fresh copy (if its own is out of date)."""
    household = get_household(db)
    answers: list[dict] = []
    if data.ops and phone.using is not None:
        sent = data.now if data.now.tzinfo else utcnow()
        answers, google = phone_ops.apply_all(db, household, phone, data.ops, utcnow() - sent)
        if google:
            request.app.state.sync.trigger()
    phone.last_synced_at = utcnow()
    db.commit()
    today = datetime.now(ZoneInfo(household.timezone)).date()
    fresh = data.stamp == phone_snapshot.stamp(household, today, phone.using)
    return {"answers": answers, "urls": _where(request), "snapshot": None if fresh else _snapshot(db, phone)}


@router.post("/api/phone/switch")
def switch(data: SwitchIn, phone: Phone = Depends(this_phone), db: Session = Depends(get_db)):
    """Someone else picks up the phone. Checked here, not on the phone: a copy of a four-digit
    PIN on a phone could be guessed in no time, so switching only works at home."""
    member = get_active_member(db, data.member_id)
    if member is None:
        raise ApiError(404, "gone", "That person isn't in the family anymore.")
    if not member.passcode_hash:
        raise ApiError(400, "no_pin", f"{member.name} doesn't have a PIN yet. A parent can set one under Parents → Family.")
    _check_pin(db, member, data.pin)
    phone.using_id = member.id
    db.commit()
    db.refresh(phone)
    return {"snapshot": _snapshot(db, phone)}


@router.post("/api/phone/pin")
def pick_pin(data: PinIn, phone: Phone = Depends(this_phone), db: Session = Depends(get_db)):
    """A kid picks a new PIN after a parent cleared the old one."""
    kid = phone.using
    if kid is None or kid.is_parent or kid.passcode_hash:
        raise ApiError(400, "has_pin", "Ask a parent to clear your PIN first.")
    try:
        set_passcode(kid, P.validate_pin(data.pin))
    except PasscodeError as e:
        raise ApiError(400, "bad_pin", str(e))
    get_household(db).data_version += 1
    db.commit()
    return {"snapshot": _snapshot(db, phone)}


@router.post("/api/phone/erased")
def erased(request: Request, db: Session = Depends(get_db)):
    """The phone has erased its copy (it was disconnected, or its owner did it): forget it."""
    kind, _, token = request.headers.get("authorization", "").partition(" ")
    phone = P.phone_for(db, token.strip()) if kind.lower() == "bearer" else None
    if phone is not None:
        db.delete(phone)
        db.commit()
    return {"ok": True}
