"""Screen (night mode), backups and updates in the parent portal."""

import re

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.backup import MANUAL, backup_dir, find_backup, list_backups, make_backup
from app.deps import get_db, redirect, render, require_parent
from app.models import Member
from app.services import bump_version, get_household
from app.updater import UpdateError

router = APIRouter()

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
NOTICES = {
    "saved": ("Saved.", "ok"),
    "backed_up": ("Backup made.", "ok"),
}


def _ctx(request: Request, parent: Member, **extra) -> dict:
    return {"parent": parent, "idle_seconds": request.state.idle_seconds, **extra}


# ---------- Night mode ----------


@router.get("/api/screen")
def screen_settings(db: Session = Depends(get_db)):
    """The wall checks this to know when to go dark."""
    h = get_household(db)
    return {"timezone": h.timezone, "night": {"enabled": h.night_enabled, "start": h.night_start, "end": h.night_end}}


@router.get("/portal/screen")
def screen_page(
    request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    h = get_household(db)
    values = {"enabled": h.night_enabled, "start": h.night_start, "end": h.night_end}
    return render(request, "portal/screen.html", _ctx(request, parent, values=values, errors={}, notice=NOTICES.get(notice or "")))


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
        return render(request, "portal/screen.html", _ctx(request, parent, values=values, errors=errors, notice=None), 400)
    h = get_household(db)
    h.night_enabled, h.night_start, h.night_end = values["enabled"], values["start"], values["end"]
    bump_version(db)
    db.commit()
    return redirect("/portal/screen?notice=saved")


# ---------- Backups ----------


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
def backup_now(request: Request, parent: Member = Depends(require_parent)):
    settings = request.app.state.settings
    make_backup(settings.database_url, backup_dir(settings), MANUAL, keep=max(settings.backup_keep, 5))
    return redirect("/portal/backups?notice=backed_up")


@router.get("/portal/backups/{name}")
def backup_download(request: Request, name: str, parent: Member = Depends(require_parent)):
    found = find_backup(backup_dir(request.app.state.settings), name)
    if found is None:
        raise HTTPException(404, "Backup not found")
    return FileResponse(found.path, media_type="application/vnd.sqlite3", filename=found.name)


# ---------- Updates from GitHub ----------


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


@router.post("/portal/updates/install")
def updates_install(request: Request, parent: Member = Depends(require_parent)):
    request.app.state.updater.start_install()
    return redirect("/portal/updates")


@router.get("/portal/updates/status")
def updates_status(request: Request, parent: Member = Depends(require_parent)):
    updater = request.app.state.updater
    current = updater.current()
    return {"state": updater.state, "message": updater.message, "commit": current.commit if current else None}
