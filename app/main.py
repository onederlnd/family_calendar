"""FastAPI application: the wall display, phone pages and the parent portal."""

import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx2
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.backup import BackupRunner, backup_dir, copy_to_usb
from app.house import names as pickup_names, pickup_news
from app.birthdays import birthday_news, is_birthday
from app.chores import fmt_coin, fmt_money
from app.config import PROJECT_ROOT, Settings, get_settings
from app.db import keep_private, make_engine, make_session_factory
from app.guard import Guard
from app.kid_day import icon_of
from app.school import hours_text
from app.deps import NEXT_COOKIE, PortalLocked, add_query, redirect
from app.google import client_setup
from app.google.runner import SyncRunner
from app.lists import summary as lists_summary
from app.migrate import upgrade_database
from app.routes import (
    alarms, chores, events, google, homes, house, lists, money, pets, portal, profile, routines, school, setup, setup_more,
    setup_steps, sitter, system, wall, wifi,
)
from app.school import SchoolRunner
from app.services import ensure_household, get_household
from app.update_trial import Trial
from app.updater import UpdateError, Updater
from app.weather import WeatherService

APP_DIR = PROJECT_ROOT / "app"

ERROR_PAGES = {
    403: ("Not allowed", "That can't be changed from here."),
    404: ("Not found", "That page doesn't exist, or it was removed."),
    405: ("Not found", "That page doesn't exist."),
}


def static_url(path: str) -> str:
    """Link to a static file with a version number that changes when the file does,
    so browsers (and the wall) fetch the new copy after an update instead of a stale one."""
    try:
        version = int((APP_DIR / "static" / path).stat().st_mtime)
    except OSError:
        version = 0
    return f"/static/{path}?v={version}"


def make_localtime_filter(settings):
    """Jinja filter: a stored UTC time shown in the household timezone, e.g. "Dec 11, 3:05 PM".
    Reads the zone each time: a parent may change it (app/clock_zone.py)."""
    from zoneinfo import ZoneInfo

    from app.agenda import fmt_time

    def localtime(value):
        if value is None:
            return ""
        local = value.astimezone(ZoneInfo(settings.timezone))
        return f"{local.strftime('%b')} {local.day}, {fmt_time(local)}"

    return localtime


log = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    google_transport: httpx2.BaseTransport | None = None,
    updater: Updater | None = None,
    weather_transport: httpx2.BaseTransport | None = None,
    school_transport: httpx2.BaseTransport | None = None,
) -> FastAPI:
    """google_transport, updater, weather_transport and school_transport let tests stand in
    a fake Google, a fake GitHub copy, a fake weather service and fake school calendars."""
    settings = settings or get_settings()
    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)
    google_http = httpx2.Client(transport=google_transport) if google_transport else httpx2.Client()
    weather_http = httpx2.Client(transport=weather_transport) if weather_transport else httpx2.Client()
    school_http = httpx2.Client(transport=school_transport) if school_transport else httpx2.Client()
    school_runner = SchoolRunner(session_factory, school_http)
    sync_runner = SyncRunner(settings, session_factory, google_http)
    backup_runner = BackupRunner(settings, after_nightly=lambda path: after_nightly(path),
                                 wanted=lambda: nightly_wanted())

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        upgrade_database(settings.database_url, backup_dir(settings))
        if settings.database_url.startswith("sqlite:///"):
            keep_private(Path(settings.database_url.removeprefix("sqlite:///")))
        with session_factory() as db:
            settings.timezone = ensure_household(db, settings).timezone  # a parent may have changed it
            client_setup.apply_saved(settings, db)
        sync_runner.start()
        backup_runner.start()
        school_runner.start()
        yield
        await school_runner.stop()
        await backup_runner.stop()
        await sync_runner.stop()
        google_http.close()
        weather_http.close()
        school_http.close()
        engine.dispose()

    # No /docs or /openapi.json: there's no need to publish a map of every page.
    app = FastAPI(title="Family Calendar", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(Guard, settings=settings)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.engine = engine
    app.state.after_nightly = lambda path: after_nightly(path)

    def nightly_wanted() -> bool:
        """Nightly backups are on unless a parent turned them off."""
        with session_factory() as db:
            h = get_household(db)
            return h is None or h.nightly_backups

    def after_nightly(path: Path) -> None:
        """After the nightly backup: copy it to a USB stick, and install a new version if the
        family turned on overnight updates (only at night, not when the app just started)."""
        with session_factory() as db:
            h = get_household(db)
            usb, auto = bool(h and h.backup_to_usb), bool(h and h.auto_update)
            tz = ZoneInfo(h.timezone) if h else None
        if usb:
            copy_to_usb(path, settings.backup_keep)
        hour = datetime.now(tz).hour
        if auto and settings.backup_hour <= hour < settings.backup_hour + 3:
            try:
                if app.state.updater.check().can_update:
                    app.state.updater.start_install()
            except UpdateError as e:
                log.info("Overnight update didn't run: %s", e)
    templates = Jinja2Templates(directory=APP_DIR / "templates")
    templates.env.filters["localtime"] = make_localtime_filter(settings)
    templates.env.globals["static_url"] = static_url
    # When a wall page was made (ms since 1970): offline, the wall says "Showing 9:42 AM".
    templates.env.globals["rendered_ms"] = lambda: int(time.time() * 1000)
    templates.env.globals["add_query"] = add_query
    templates.env.globals["icon_of"] = icon_of
    templates.env.globals["hours_text"] = hours_text
    templates.env.filters["money"] = fmt_money
    templates.env.filters["coin"] = fmt_coin
    templates.env.globals["birthdays_on"] = lambda members, day: [m for m in members if is_birthday(m, day)]
    templates.env.globals["family_news"] = lambda household, members: birthday_news(
        members, datetime.now(ZoneInfo(household.timezone)).date()
    )
    def _pickup_news(household):
        with session_factory() as db:
            return pickup_news(db, datetime.now(ZoneInfo(household.timezone)).date())

    def _hhmm(value: str) -> str:
        """"20:00" → "8 PM", "19:30" → "7:30 PM"."""
        h, m = (int(x) for x in value.split(":"))
        return f"{(h % 12) or 12}{':%02d' % m if m else ''} {'AM' if h < 12 else 'PM'}"

    templates.env.filters["hhmm"] = _hhmm
    from app.agenda import fmt_time

    templates.env.filters["clock"] = fmt_time  # "8 PM", "8:05 PM" (portable, unlike dash strftime flags, which Windows rejects)
    templates.env.globals["pickup_news"] = _pickup_news

    def _lists_open():
        """[{"id", "name", "count"}] for lists with something on them, for the wall's badges."""
        with session_factory() as db:
            return lists_summary(db)

    templates.env.globals["lists_open"] = _lists_open
    templates.env.globals["pickup_names"] = pickup_names
    app.state.templates = templates
    app.state.google_http = google_http
    app.state.sync = sync_runner
    app.state.updater = updater or Updater(
        PROJECT_ROOT, channel=settings.update_channel,
        trial=Trial(settings.database_url) if os.name != "nt" else None)  # not tested on Windows yet
    app.state.weather = WeatherService(weather_http)
    app.state.school_http = school_http
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        """Friendly pages for people; plain JSON for the wall's background requests."""
        if request.url.path.startswith("/api/") or "text/html" not in request.headers.get("accept", ""):
            return await http_exception_handler(request, exc)
        title, message = ERROR_PAGES.get(exc.status_code, ("Something went wrong", "Please try again."))
        return templates.TemplateResponse(
            request, "error.html", {"title": title, "message": message}, status_code=exc.status_code
        )

    @app.exception_handler(Exception)
    async def _server_error(request: Request, exc: Exception):
        # Starlette still logs the error after this page is sent.
        if "text/html" not in request.headers.get("accept", ""):
            return JSONResponse({"detail": "Server error"}, status_code=500)
        return templates.TemplateResponse(
            request,
            "error.html",
            {"title": "Something went wrong", "message": "That didn't work. Please try again in a moment."},
            status_code=500,
        )

    @app.exception_handler(PortalLocked)
    async def _portal_locked(request: Request, _exc: PortalLocked):
        response = redirect("/portal/unlock")
        # Come back to the page that was asked for once the passcode is in (a few minutes at most).
        if request.method == "GET" and request.url.path != "/portal":
            wanted = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            response.set_cookie(NEXT_COOKIE, wanted, max_age=600, httponly=True, samesite="strict")
        return response

    app.include_router(wall.router)
    app.include_router(portal.router)
    app.include_router(setup.router)
    app.include_router(setup_more.router)
    app.include_router(setup_steps.router)
    app.include_router(wifi.router)
    app.include_router(events.router)
    app.include_router(google.router)
    app.include_router(chores.router)
    app.include_router(money.router)
    app.include_router(lists.router)
    app.include_router(profile.router)
    app.include_router(system.router)
    app.include_router(routines.router)
    app.include_router(house.router)
    app.include_router(sitter.router)
    app.include_router(pets.router)
    app.include_router(homes.router)
    app.include_router(school.router)
    app.include_router(alarms.router)
    return app


app = create_app()
