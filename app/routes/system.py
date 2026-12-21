"""Screen (night mode), weather, backups and updates in the parent portal."""

import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app import backup as backups_mod
from app.backup import MANUAL, RestoreError, backup_dir, find_backup, list_backups, make_backup
from app.deps import get_db, redirect, render, require_parent
from app.models import Member
from app.services import bump_version, get_household
from app.updater import UpdateError
from app.weather import WeatherError

router = APIRouter()

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
NOTICES = {
    "saved": ("Saved.", "ok"),
    "backed_up": ("Backup made.", "ok"),
    "restored": ("Restored. Today's data before it was saved too, just in case.", "ok"),
}


def _ctx(request: Request, parent: Member, **extra) -> dict:
    return {"parent": parent, "idle_seconds": request.state.idle_seconds, **extra}


# ---------- Night mode ----------


@router.get("/api/screen")
def screen_settings(db: Session = Depends(get_db)):
    """The wall checks this to know when to go dark."""
    h = get_household(db)
    return {"timezone": h.timezone, "night": {"enabled": h.night_enabled, "start": h.night_start, "end": h.night_end},
            "star_sound": h.stars_on and h.star_sound}


@router.get("/portal/screen")
def screen_page(
    request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    h = get_household(db)
    values = {"enabled": h.night_enabled, "start": h.night_start, "end": h.night_end}
    return render(request, "portal/screen.html",
                  _ctx(request, parent, household=h, values=values, errors={}, notice=NOTICES.get(notice or "")))


@router.post("/portal/screen")
def screen_save(
    request: Request,
    enabled: str = Form(""),
    start: str = Form(""),
    end: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    values = {"enabled": bool(enabled), "start": start.strip(), "end": end.strip()}
    errors = {}
    for key in ("start", "end"):
        if not TIME_RE.match(values[key]):
            errors[key] = "Pick a time."
    if not errors and values["start"] == values["end"]:
        errors["end"] = "Pick a different time from the start."
    if errors:
        return render(request, "portal/screen.html",
                      _ctx(request, parent, household=get_household(db), values=values, errors=errors, notice=None), 400)
    h = get_household(db)
    h.night_enabled, h.night_start, h.night_end = values["enabled"], values["start"], values["end"]
    bump_version(db)
    db.commit()
    return redirect("/portal/screen?notice=saved")


# ---------- Backups ----------


@router.get("/portal/app")
def app_page(request: Request, parent: Member = Depends(require_parent)):
    """Backups and updates together."""
    backups = list_backups(backup_dir(request.app.state.settings))
    return render(request, "portal/app.html",
                  _ctx(request, parent, latest=backups[0] if backups else None, current=request.app.state.updater.current()))


@router.get("/portal/backups")
def backups_page(request: Request, notice: str | None = None, parent: Member = Depends(require_parent)):
    settings = request.app.state.settings
    folder = backup_dir(settings)
    return render(
        request,
        "portal/backups.html",
        _ctx(
            request,
            parent,
            backups=list_backups(folder),
            folder=folder,
            keep=settings.backup_keep,
            hour=settings.backup_hour,
            notice=NOTICES.get(notice or ""),
        ),
    )


@router.post("/portal/backups/now")
def backup_now(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    settings = request.app.state.settings
    path = make_backup(settings.database_url, backup_dir(settings), MANUAL, keep=max(settings.backup_keep, 5))
    h = get_household(db)
    if h and h.backup_to_usb:
        backups_mod.copy_to_usb(path, max(settings.backup_keep, 5))
    return redirect("/portal/backups?notice=backed_up")


@router.get("/portal/backups/status")
def backups_status(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    """The newest backup, whether it's more than two days old, and the USB stick."""
    h = get_household(db)
    data = backups_mod.status(request.app.state.settings, usb_on=bool(h and h.backup_to_usb))
    data["recent"] = [{"name": b.name, "kind": b.kind, "created": b.created.isoformat(timespec="minutes")}
                      for b in list_backups(backup_dir(request.app.state.settings))[:14]]
    return data


@router.post("/portal/backups/usb")
def backups_usb(request: Request, on: str = Form(""), parent: Member = Depends(require_parent),
                db: Session = Depends(get_db)):
    get_household(db).backup_to_usb = on in ("1", "on", "true")
    db.commit()
    return redirect("/portal/backups?notice=saved")


@router.get("/portal/backups/download")
def backup_download_copy(request: Request, parent: Member = Depends(require_parent)):
    """Save a Copy to This Device: a fresh backup and its key in one zip."""
    settings = request.app.state.settings
    path = make_backup(settings.database_url, backup_dir(settings), MANUAL, keep=max(settings.backup_keep, 5))
    name = f"family-calendar-{datetime.now():%Y-%m-%d}.zip"
    return Response(backups_mod.zip_backup(path), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


def _restore(request: Request, source, key: bytes | None = None):
    app = request.app
    with app.state.session_factory() as db:
        h = get_household(db)
        before = h.data_version if h else 0
    try:
        backups_mod.restore(app.state.settings, source, key, before=app.state.engine.dispose)
    except RestoreError as e:
        return None, str(e)
    with app.state.session_factory() as db:
        from app.google import client_setup

        client_setup.apply_saved(app.state.settings, db)
        h = get_household(db)
        if h:  # past both the old and the restored number, so every wall reloads
            h.data_version = max(h.data_version, before)
        bump_version(db)
        db.commit()
    return redirect("/portal/backups?notice=restored"), None


def _restore_failed(request: Request, parent: Member, error: str):
    settings = request.app.state.settings
    folder = backup_dir(settings)
    return render(request, "portal/backups.html",
                  _ctx(request, parent, backups=list_backups(folder), folder=folder, keep=settings.backup_keep,
                       hour=settings.backup_hour, notice=(error, "error")), status_code=400)


@router.post("/portal/backups/restore-file")
async def backup_restore_file(request: Request, parent: Member = Depends(require_parent)):
    """From a File…: a zip from Save a Copy (database + key), or a .db backup."""
    form = await request.form(max_part_size=backups_mod.MAX_UPLOAD + 1)
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        return _restore_failed(request, parent, "Choose a backup file first.")
    data = await upload.read(backups_mod.MAX_UPLOAD + 1)
    try:
        db_bytes, key = backups_mod.read_upload(data)
    except RestoreError as e:
        return _restore_failed(request, parent, str(e))
    folder = backup_dir(request.app.state.settings)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"upload-{datetime.now():%Y%m%d%H%M%S%f}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(db_bytes)
    try:
        done, error = _restore(request, tmp, key)
    finally:
        tmp.unlink(missing_ok=True)
    return done or _restore_failed(request, parent, error)


@router.post("/portal/backups/{name}/restore")
def backup_restore(request: Request, name: str, parent: Member = Depends(require_parent)):
    found = find_backup(backup_dir(request.app.state.settings), name)
    if found is None:
        raise HTTPException(404, "Backup not found")
    done, error = _restore(request, found.path)
    return done or _restore_failed(request, parent, error)


@router.get("/portal/backups/{name}")
def backup_download(request: Request, name: str, parent: Member = Depends(require_parent)):
    found = find_backup(backup_dir(request.app.state.settings), name)
    if found is None:
        raise HTTPException(404, "Backup not found")
    return FileResponse(found.path, media_type="application/vnd.sqlite3", filename=found.name)


# ---------- Updates ----------


@router.get("/portal/updates")
def updates_page(request: Request, parent: Member = Depends(require_parent)):
    updater = request.app.state.updater
    return render(
        request,
        "portal/updates.html",
        _ctx(request, parent, current=updater.current(), check=updater.last_check, error=None, updater=updater),
    )


@router.post("/portal/updates/check")
def updates_check(request: Request, parent: Member = Depends(require_parent)):
    updater = request.app.state.updater
    try:
        check, error = updater.check(), None
    except UpdateError as e:
        check, error = None, str(e)
    return render(
        request,
        "portal/updates.html",
        _ctx(request, parent, current=updater.current(), check=check, error=error, updater=updater),
    )


@router.get("/portal/updates/info")
def updates_info(request: Request, parent: Member = Depends(require_parent)):
    """This version, the newest one, and the notes for each version in between."""
    updater = request.app.state.updater
    try:
        return updater.check().as_dict()
    except UpdateError as e:
        current = updater.current()
        return {"current": current.as_dict() if current else None, "newest": None, "releases": [],
                "can_update": False, "problem": str(e)}


@router.post("/portal/updates/overnight")
def updates_overnight(request: Request, on: str = Form(""), parent: Member = Depends(require_parent),
                      db: Session = Depends(get_db)):
    """Install Updates Overnight: after the nightly backup, around 3 AM."""
    get_household(db).auto_update = on in ("1", "on", "true")
    db.commit()
    return redirect("/portal/updates")


@router.post("/portal/updates/install")
def updates_install(request: Request, parent: Member = Depends(require_parent)):
    request.app.state.updater.start_install()
    return redirect("/portal/updates")


@router.get("/portal/updates/status")
def updates_status(request: Request, parent: Member = Depends(require_parent)):
    updater = request.app.state.updater
    current = updater.current()
    return {"state": updater.state, "message": updater.message, "version": current.version if current else None}


# ---------- Weather ----------


@router.get("/api/weather")
def weather_now(request: Request, db: Session = Depends(get_db)):
    """The wall's header asks for this every so often. {"ok": false} when off or unavailable."""
    h = get_household(db)
    if h.weather_lat is None or h.weather_lon is None:
        return {"ok": False, "reason": "off"}
    reading = request.app.state.weather.current(h.weather_lat, h.weather_lon, h.weather_units, h.timezone)
    if not reading:
        return {"ok": False, "reason": "unavailable"}
    now = datetime.now(ZoneInfo(h.timezone))
    alerts = request.app.state.weather.alerts(h.weather_lat, h.weather_lon)
    return {**reading.as_json(now), "alerts": alerts, "place": (h.weather_place or "").split(",")[0]}


def _weather_page(request, db, parent, *, query="", places=None, error=None, notice=None, status_code=200):
    return render(
        request,
        "portal/weather.html",
        _ctx(request, parent, household=get_household(db), query=query, places=places, error=error,
             notice=NOTICES.get(notice or "")),
        status_code=status_code,
    )


@router.get("/portal/weather")
def weather_page(request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _weather_page(request, db, parent, notice=notice)


@router.post("/portal/weather/search")
def weather_search(request: Request, q: str = Form(""), parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    q = q.strip()[:80]
    if len(q) < 2:
        return _weather_page(request, db, parent, query=q, error="Type a town or city name.", status_code=400)
    try:
        places = request.app.state.weather.search(q)
    except WeatherError as e:
        return _weather_page(request, db, parent, query=q, error=str(e), status_code=502)
    if not places:
        return _weather_page(request, db, parent, query=q, places=[], error=f"No places called \"{q}\". Try a nearby city.")
    return _weather_page(request, db, parent, query=q, places=places)


@router.post("/portal/weather")
def weather_save(
    request: Request,
    place: str = Form(""),
    units: str = Form("F"),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    h = get_household(db)
    if place:  # "label|lat|lon" from the search results
        try:
            label, lat, lon = place.rsplit("|", 2)
            lat, lon = float(lat), float(lon)
        except ValueError:
            lat = lon = None
        if lat is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or not label.strip():
            return _weather_page(request, db, parent, error="Pick a place from the list.", status_code=400)
        h.weather_place, h.weather_lat, h.weather_lon = label.strip()[:120], lat, lon
    h.weather_units = "C" if units == "C" else "F"
    bump_version(db)
    db.commit()
    return redirect("/portal/weather?notice=saved")


@router.post("/portal/weather/off")
def weather_off(parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    h = get_household(db)
    h.weather_place = h.weather_lat = h.weather_lon = None
    bump_version(db)
    db.commit()
    return redirect("/portal/weather?notice=saved")
