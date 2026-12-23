"""Parent portal: connect Google accounts, choose calendars, sync now, and create, rename or
delete calendars in Google."""

import json
import logging
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.crypto import InvalidToken, fernet_for
from app.deps import get_db, redirect, render, require_parent, safe_next
from app import google_client as built_in_client
from app.google import client_setup, oauth
from app.google.errors import GoogleError
from app.google.sync import api_for, refresh_calendar_list, remove_calendar_events
from app.models import Event, GoogleAccount, GoogleCalendar, Member
from app.services import active_members, bump_version, get_active_member, get_household
from app.timeutil import utcnow

router = APIRouter()
log = logging.getLogger(__name__)

OAUTH_COOKIE = "fc_oauth"
OAUTH_TTL_SECONDS = 600

NOTICES = {
    "connected": ("Google account connected. Its main calendar is now on the wall.", "ok"),
    "saved": ("Calendar settings saved.", "ok"),
    "removed": ("Google account disconnected.", "ok"),
    "synced": ("Synced with Google.", "ok"),
    "sync_problem": ("Sync finished with problems. See the account below.", "error"),
    "not_configured": ("Google sign-in isn't set up yet. See the steps below.", "error"),
    "relay_address": ("Google can only send you back to a home address (like 192.168.1.50 or a Tailscale name). "
                      "Open the app by one of those and try again.", "error"),
    "client_saved": ("Google sign-in is set up. Now connect an account below.", "ok"),
    "client_saved_offline": ("Saved. Google couldn't be reached to check it, so try connecting an account.", "ok"),
    "cal_added": ("Calendar added in Google. It's on the wall now.", "ok"),
    "cal_renamed": ("Calendar renamed.", "ok"),
    "cal_deleted": ("Calendar deleted from Google.", "ok"),
    "cal_made": ("Made a new calendar in Google. Their events will go there.", "ok"),
    "make_failed": ("Google didn't make the calendar. Check the internet connection and try again.", "error"),
    "cant_make": ("To make calendars from here, reconnect your Google account and allow it.", "error"),
    "name_needed": ("Give the new calendar a name first.", "error"),
}
MAX_CALENDAR_NAME = 100


def _all_calendars(db: Session) -> list[GoogleCalendar]:
    return list(db.scalars(select(GoogleCalendar)))


def _setup_context(request: Request, db: Session) -> dict:
    """What the step-by-step Google sign-in setup shows."""
    settings = request.app.state.settings
    here = client_setup.base_url(settings, str(request.url))
    uris = [oauth.redirect_uri(settings)]
    if here != settings.public_url.rstrip("/"):
        uris.append(oauth.redirect_uri(settings, here))
    return {
        "redirect_uris": uris,
        "home_page": settings.public_url.rstrip("/"),
        "here_works": here != settings.public_url.rstrip("/") or urlsplit(str(request.url)).hostname in client_setup.LOCAL_NAMES,
        "from_env": client_setup.from_env(settings, db),
        "client_id": settings.google_client_id,
        "one_tap": settings.google_use_relay,
        "built_in": client_setup.built_in(settings),
    }


def _settings_page(request: Request, db: Session, parent: Member, notice=None, new_values=None, new_error=None,
                   status_code=200, client_error=None, client_values=None, show_setup=False):
    settings = request.app.state.settings
    accounts = list(db.scalars(select(GoogleAccount).order_by(GoogleAccount.id)))
    return render(
        request,
        "portal/google.html",
        {
            "parent": parent,
            "idle_seconds": request.state.idle_seconds,
            "notice": notice,
            "configured": settings.google_configured,
            "redirect_uri": oauth.redirect_uri(settings),
            "setup": _setup_context(request, db),
            "show_setup": show_setup or not settings.google_configured,
            "client_error": client_error,
            "client_values": client_values or {"client_id": "", "client_secret": ""},
            "accounts": accounts,
            "members": active_members(db),
            "can_manage": oauth.can_manage,
            "new_values": new_values or {"account_id": "", "name": "", "member_id": ""},
            "new_error": new_error,
        },
        status_code=status_code,
    )


@router.get("/portal/google")
def google_settings(
    request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    return _settings_page(request, db, parent, NOTICES.get(notice or ""))


@router.get("/portal/google/setup")
def google_setup(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    """The step-by-step setup again, to change the client."""
    return _settings_page(request, db, parent, show_setup=True)


@router.post("/portal/google/client")
def google_client(
    request: Request,
    client_id: str = Form(""),
    client_secret: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    client_id, client_secret = client_setup.clean(client_id), client_setup.clean(client_secret)
    values = {"client_id": client_id, "client_secret": ""}
    problem = client_setup.problem_with(client_id, client_secret)
    if not problem:
        problem = client_setup.check(request.app.state.google_http, client_id, client_secret,
                                     oauth.redirect_uri(settings))
    if problem and problem != "offline":
        return _settings_page(request, db, parent, client_error=problem, client_values=values,
                              show_setup=True, status_code=400)
    client_setup.save(settings, db, client_id, client_secret)
    request.app.state.sync.trigger()
    return redirect("/portal/google?notice=" + ("client_saved_offline" if problem else "client_saved"))


@router.post("/portal/google/connect")
def google_connect(
    request: Request, member_id: str = Form(""), next: str = Form(""), parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    member = get_active_member(db, int(member_id)) if member_id.isdigit() else parent
    return _sign_in(request, member, back_to=next)


@router.post("/portal/google/accounts/{account_id}/reconnect")
def google_reconnect(
    request: Request, account_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    """Sign in to an account again: after Google asks it to, or to allow managing calendars."""
    account = db.get(GoogleAccount, account_id)
    return _sign_in(request, account.member if account else None, account.email if account else None)


# Where people land after Google sends them back: Parents -> Calendars, or the setup wizard's
# Google step (so the wizard carries on where it was).
RETURN_PAGES = ("/portal/google", "/setup/google")


def _return_page(value: str | None) -> str:
    return value if value in RETURN_PAGES else "/portal/google"


def _sign_in(request: Request, member: Member | None, login_hint: str | None = None, back_to: str | None = None):
    settings = request.app.state.settings
    page = _return_page(back_to)
    if not settings.google_configured:
        return redirect(f"{page}?notice=not_configured")

    state = secrets.token_urlsafe(24)
    verifier, challenge = oauth.new_pkce()
    if settings.google_use_relay:
        # One-tap Connect: Google returns to the fixed page, which forwards to this address.
        home = client_setup.here(str(request.url))
        if not client_setup.return_ok(home):
            return redirect(f"{page}?notice=relay_address")
        state = client_setup.relay_state(state, home)
        back = built_in_client.RELAY_URL
    else:
        # Google sends people back to the address they started from (a Tailscale https link
        # works on phones and tablets too), as long as it's in the client's redirect URIs.
        back = oauth.redirect_uri(settings, client_setup.base_url(settings, str(request.url)))
    payload = json.dumps({"state": state, "verifier": verifier, "member_id": member.id if member else None,
                          "redirect": back, "page": page})
    response = RedirectResponse(oauth.authorization_url(settings, state, challenge, login_hint, back), status_code=303)
    # Lax (not Strict) so the browser sends it when Google sends the person back.
    # It's encrypted, so it can't be forged, and only an unlocked parent can get one.
    response.set_cookie(
        OAUTH_COOKIE,
        fernet_for(settings).encrypt(payload.encode()).decode(),
        max_age=OAUTH_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        path="/portal/google",
    )
    return response


def _finish(request: Request, notice: str | None = None, error: str | None = None, page: str | None = None):
    """Page shown after Google sends the person back.

    Google's redirect arrives from another site, so the browser withholds the parent
    portal's (Strict) cookie. This page then moves on by itself, as a same-site
    navigation, and the portal cookie is sent again.
    """
    response = render(
        request,
        "portal/google_return.html",
        {"error": error, "next": f"{_return_page(page)}?notice={notice}" if notice else _return_page(page)},
        status_code=400 if error else 200,
    )
    response.delete_cookie(OAUTH_COOKIE, path="/portal/google")
    return response


@router.get("/portal/google/callback")
def google_callback(
    request: Request,
    state: str = "",
    code: str = "",
    error: str = "",
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    http = request.app.state.google_http
    cookie = request.cookies.get(OAUTH_COOKIE)
    try:
        payload = json.loads(fernet_for(settings).decrypt(cookie.encode(), ttl=OAUTH_TTL_SECONDS)) if cookie else None
    except (InvalidToken, ValueError):
        payload = None
    page = payload.get("page") if isinstance(payload, dict) else None
    if not payload or not state or not secrets.compare_digest(payload["state"], state):
        return _finish(request, error="That sign-in link expired or didn't match. Please try connecting again.", page=page)
    if error:
        return _finish(request, error="Google sign-in was cancelled.", page=page)
    if not code:
        return _finish(request, error="Google didn't send a sign-in code. Please try again.", page=page)

    try:
        tokens = oauth.exchange_code(http, settings, code, payload["verifier"], payload.get("redirect"))
        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            return _finish(request, error="Google didn't grant ongoing access. Please try connecting again.", page=page)
        email = oauth.fetch_email(http, tokens["access_token"])
    except GoogleError as e:
        return _finish(request, error=str(e), page=page)

    f = fernet_for(settings)
    household = get_household(db)
    member = get_active_member(db, payload["member_id"]) if payload.get("member_id") else None
    account = db.scalars(select(GoogleAccount).where(GoogleAccount.email == email)).first()
    if account is None:
        account = GoogleAccount(household_id=household.id, email=email, refresh_token_enc="")
        db.add(account)
    account.member_id = member.id if member else account.member_id
    account.refresh_token_enc = f.encrypt(refresh_token.encode()).decode()
    account.access_token_enc = f.encrypt(tokens["access_token"].encode()).decode()
    account.access_token_expires_at = utcnow() + timedelta(seconds=int(tokens.get("expires_in", 3600)))
    account.status = "ok"
    account.last_error = None
    account.scopes = tokens.get("scope") or None
    db.flush()

    try:
        refresh_calendar_list(db, api_for(db, http, settings, account), account)
    except GoogleError as e:
        account.last_error = str(e)[:500]
    _ensure_default_calendar(db)
    db.commit()
    request.app.state.sync.trigger()
    return _finish(request, notice="connected", page=page)


def _ensure_default_calendar(db: Session) -> None:
    """If no calendar is the default for new events, pick an enabled, writable primary one."""
    calendars = _all_calendars(db)
    if any(c.is_default and c.enabled and c.writable for c in calendars):
        return
    for c in calendars:
        c.is_default = False
    choice = next((c for c in calendars if c.enabled and c.writable and c.is_primary), None) or next(
        (c for c in calendars if c.enabled and c.writable), None
    )
    if choice:
        choice.is_default = True


def _apply_who(db: Session, form) -> None:
    """Who each calendar is for: who_<id> is a person's id, "all" (Everyone) or "hide" (Don't
    Show); with show_boxes, show_<id> is its Show switch. Older forms send enabled_<id> and
    member_<id> instead."""
    members = {m.id: m for m in active_members(db)}
    default_id = str(form.get("default_calendar", ""))
    for cal in _all_calendars(db):
        who = form.get(f"who_{cal.id}")
        if who is not None:
            who = str(who)
            enabled = who != "hide"
            if form.get("show_boxes"):  # the table: its Show switch says whether it's on the wall
                enabled = enabled and form.get(f"show_{cal.id}") == "1"
            owner = int(who) if who.isdigit() and int(who) in members else None
        else:
            enabled = form.get(f"enabled_{cal.id}") == "1"
            raw = str(form.get(f"member_{cal.id}", ""))
            owner = int(raw) if raw.isdigit() and int(raw) in members else None
        if cal.enabled and not enabled:
            remove_calendar_events(db, cal)
        elif enabled and not cal.enabled:
            cal.sync_token = None  # first sync downloads everything
        cal.enabled = enabled
        cal.member_id = owner if enabled else cal.member_id
        if default_id:
            cal.is_default = enabled and cal.writable and default_id == str(cal.id)
        elif not enabled:
            cal.is_default = False
    _ensure_default_calendar(db)


def _back(form, notice: str):
    nxt = safe_next(str(form.get("next", "")), "/portal/google")
    if not (nxt.startswith("/portal/google") or nxt.startswith("/setup")):
        nxt = "/portal/google"
    sep = "&" if "?" in nxt else "?"
    return redirect(f"{nxt}{sep}notice={notice}")


def _match_colors(request: Request, db: Session) -> None:
    """Each calendar that's one person's takes that person's color in Google too. Best effort:
    an account connected before this could ask for it, or a calendar Google won't let us color,
    just keeps its color."""
    members = {m.id: m for m in active_members(db)}
    for cal in _all_calendars(db):
        member = members.get(cal.member_id) if cal.enabled else None
        if member is None or (cal.color or "").lower() == member.color.lower():
            continue
        if not oauth.can_color(cal.account.scopes) or cal.account.status == "reconnect":
            continue
        try:
            _api(request, db, cal.account).set_calendar_color(cal.google_id, member.color)
        except GoogleError as e:
            log.warning("Couldn't color a Google calendar: %s", e)
            continue
        cal.color = member.color


@router.post("/portal/google/calendars")
async def google_save_calendars(
    request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    form = await request.form()
    _apply_who(db, form)
    _match_colors(request, db)
    bump_version(db)
    db.commit()
    request.app.state.sync.trigger()
    return _back(form, "saved")


@router.post("/portal/google/accounts/{account_id}/remove")
def google_remove_account(
    request: Request, account_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    account = db.get(GoogleAccount, account_id)
    if account is not None:
        try:
            refresh_token = fernet_for(request.app.state.settings).decrypt(account.refresh_token_enc.encode()).decode()
            oauth.revoke(request.app.state.google_http, refresh_token)
        except InvalidToken:
            pass
        for cal in account.calendars:
            remove_calendar_events(db, cal)
        db.delete(account)
        db.flush()
        _ensure_default_calendar(db)
        bump_version(db)
        db.commit()
    return redirect("/portal/google?notice=removed")


# ---------- Creating, renaming and deleting calendars in Google ----------


def _clean_name(name: str) -> str | None:
    name = " ".join(name.split())
    return name if 1 <= len(name) <= MAX_CALENDAR_NAME else None


def _api(request: Request, db: Session, account: GoogleAccount):
    return api_for(db, request.app.state.google_http, request.app.state.settings, account)


@router.post("/portal/google/calendars/new")
def google_calendar_new(
    request: Request,
    account_id: str = Form(""),
    name: str = Form(""),
    member_id: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    values = {"account_id": account_id, "name": name, "member_id": member_id}
    account = db.get(GoogleAccount, int(account_id)) if account_id.isdigit() else None
    clean = _clean_name(name)
    error = None
    if account is None or not oauth.can_manage(account.scopes):
        error = "Pick an account that's allowed to manage calendars."
    elif clean is None:
        error = f"Give the calendar a name (up to {MAX_CALENDAR_NAME} characters)."
    if error is None:
        try:
            created = _api(request, db, account).create_calendar(clean, get_household(db).timezone)
        except GoogleError as e:
            error = str(e)
    if error:
        db.rollback()
        return _settings_page(request, db, parent, new_values=values, new_error=error, status_code=400)

    owner = get_active_member(db, int(member_id)) if member_id.isdigit() else None
    cal = GoogleCalendar(google_id=created["id"], name=clean[:200], is_primary=False, writable=True, is_owner=True,
                         enabled=True, member_id=owner.id if owner else None)
    account.calendars.append(cal)
    try:  # pick up the color Google gave it
        refresh_calendar_list(db, _api(request, db, account), account)
    except GoogleError:
        pass
    _ensure_default_calendar(db)
    bump_version(db)
    db.commit()
    request.app.state.sync.trigger()
    return redirect("/portal/google?notice=cal_added")


def _make_calendar(request: Request, db: Session, form, name: str, member: Member | None):
    """Make a Google calendar in the first account allowed to, keeping the page's choices so far,
    and go back to the page with how it went."""
    account = next((a for a in db.scalars(select(GoogleAccount).order_by(GoogleAccount.id))
                    if oauth.can_manage(a.scopes) and a.status != "reconnect"), None)
    if account is None:
        db.commit()
        return _back(form, "cant_make")
    try:
        created = _api(request, db, account).create_calendar(name, get_household(db).timezone)
    except GoogleError as e:
        db.commit()
        log.warning("Couldn't make a calendar: %s", e)
        return _back(form, "make_failed")
    cal = GoogleCalendar(google_id=created["id"], name=name[:200], is_primary=False, writable=True, is_owner=True,
                         enabled=True, member_id=member.id if member else None, color="")
    account.calendars.append(cal)
    _match_colors(request, db)  # their color in Google too, when allowed
    cal.color = cal.color or (member.color if member else "#2f6f5e")  # the next sync brings Google's
    _ensure_default_calendar(db)
    bump_version(db)
    db.commit()
    request.app.state.sync.trigger()
    return _back(form, "cal_made")


@router.post("/portal/google/calendars/for/{member_id}")
async def google_calendar_for(
    request: Request, member_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    """+ Make a Calendar for [Name]: a new Google calendar "[Name] · Family Calendar", set to them."""
    form = await request.form()
    _apply_who(db, form)  # keep the choices made on the page so far
    member = get_active_member(db, member_id)
    if member is None:
        raise HTTPException(404, "Not found")
    return _make_calendar(request, db, form, f"{member.name} · Family Calendar"[:MAX_CALENDAR_NAME], member)


@router.post("/portal/google/calendars/make")
async def google_calendar_make(
    request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    """Setup's "Make a calendar": a name (Family, Soccer…) and who it's for, from the calendar list."""
    form = await request.form()
    _apply_who(db, form)
    name = _clean_name(str(form.get("new_name", "")))
    if name is None:
        db.commit()
        return _back(form, "name_needed")
    raw = str(form.get("new_member_id", ""))
    member = get_active_member(db, int(raw)) if raw.isdigit() else None
    return _make_calendar(request, db, form, name, member)


def _managed_calendar_or_404(db: Session, calendar_id: int) -> GoogleCalendar:
    cal = db.get(GoogleCalendar, calendar_id)
    if cal is None or not cal.is_owner or not oauth.can_manage(cal.account.scopes):
        raise HTTPException(404, "Calendar not found")
    return cal


def _calendar_page(request, db, parent, cal, error=None, name=None, status_code=200):
    events = db.scalar(select(func.count()).select_from(Event).where(Event.calendar_id == cal.id, Event.deleted.is_(False)))
    return render(
        request,
        "portal/google_calendar.html",
        {"parent": parent, "idle_seconds": request.state.idle_seconds, "cal": cal, "error": error,
         "name": cal.name if name is None else name, "event_count": events},
        status_code=status_code,
    )


@router.get("/portal/google/calendars/{calendar_id}")
def google_calendar_edit(
    request: Request, calendar_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    return _calendar_page(request, db, parent, _managed_calendar_or_404(db, calendar_id))


@router.post("/portal/google/calendars/{calendar_id}/rename")
def google_calendar_rename(
    request: Request,
    calendar_id: int,
    name: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    cal = _managed_calendar_or_404(db, calendar_id)
    clean = _clean_name(name)
    if clean is None:
        return _calendar_page(request, db, parent, cal, f"Give the calendar a name (up to {MAX_CALENDAR_NAME} characters).",
                              name, 400)
    try:
        _api(request, db, cal.account).rename_calendar(cal.google_id, clean)
    except GoogleError as e:
        db.rollback()
        return _calendar_page(request, db, parent, cal, str(e), name, 400)
    cal.name = clean[:200]
    bump_version(db)
    db.commit()
    return redirect("/portal/google?notice=cal_renamed")


@router.post("/portal/google/calendars/{calendar_id}/delete")
def google_calendar_delete(
    request: Request, calendar_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    cal = _managed_calendar_or_404(db, calendar_id)
    if cal.is_primary:  # Google doesn't allow deleting someone's main calendar
        raise HTTPException(404, "Calendar not found")
    try:
        _api(request, db, cal.account).delete_calendar(cal.google_id)
    except GoogleError as e:
        db.rollback()
        return _calendar_page(request, db, parent, cal, str(e), status_code=400)
    remove_calendar_events(db, cal)
    db.delete(cal)
    db.flush()
    _ensure_default_calendar(db)
    bump_version(db)
    db.commit()
    return redirect("/portal/google?notice=cal_deleted")


@router.post("/portal/google/sync")
def google_sync_now(request: Request, parent: Member = Depends(require_parent)):
    report = request.app.state.sync.sync_now()
    return redirect("/portal/google?notice=" + ("sync_problem" if report.errors else "synced"))
