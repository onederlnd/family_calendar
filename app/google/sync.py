"""Two-way sync between the family calendar and Google Calendar.

Each sync, for every connected account:
  1. Refresh the list of calendars (names, colors, which ones we may write to).
  2. For each enabled calendar, pull changes from Google, then push our changes.

Rules:
  - Pull uses Google's sync tokens, so after the first sync only changes are downloaded.
  - "Latest edit wins": if an event was changed here and in Google, whichever edit is
    newer is kept.
  - Events deleted here are hidden at once and deleted in Google on the next push.
  - Only events from 90 days ago to about a year ahead are kept on the wall.
"""

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx2
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.crypto import InvalidToken, fernet_for
from app.google.api import GoogleCalendarApi
from app.google.errors import GoogleAuthError, GoogleError, SyncTokenExpired
from app.google.oauth import refresh_access_token
from app.models import Event, GoogleAccount, GoogleCalendar
from app.services import bump_version, get_household
from app.timeutil import utcnow

log = logging.getLogger(__name__)

WINDOW_PAST = timedelta(days=90)
WINDOW_FUTURE = timedelta(days=400)


@dataclass
class SyncReport:
    accounts: int = 0
    pulled: int = 0
    pushed: int = 0
    errors: list[str] = field(default_factory=list)


# ---------- Tokens ----------


def access_token_for(db: Session, http: httpx2.Client, settings: Settings, account: GoogleAccount) -> str:
    f = fernet_for(settings)
    now = utcnow()
    if account.access_token_enc and account.access_token_expires_at and account.access_token_expires_at > now + timedelta(seconds=60):
        try:
            return f.decrypt(account.access_token_enc.encode()).decode()
        except InvalidToken:
            pass
    try:
        refresh_token = f.decrypt(account.refresh_token_enc.encode()).decode()
    except InvalidToken:
        raise GoogleAuthError("The saved sign-in can't be read (was data/secret.key replaced?).")
    token, expires_at = refresh_access_token(http, settings, refresh_token)
    account.access_token_enc = f.encrypt(token.encode()).decode()
    account.access_token_expires_at = expires_at
    db.commit()
    return token


def api_for(db: Session, http: httpx2.Client, settings: Settings, account: GoogleAccount) -> GoogleCalendarApi:
    return GoogleCalendarApi(http, lambda: access_token_for(db, http, settings, account))


# ---------- Converting between Google and our events ----------


def _parse_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def fields_from_google(item: dict) -> dict | None:
    """Our Event fields for a Google event, or None if we can't use it."""
    start, end = item.get("start") or {}, item.get("end") or {}
    fields = {
        "title": (item.get("summary") or "(No title)").strip()[:200] or "(No title)",
        "location": (item.get("location") or "").strip()[:200] or None,
        "notes": (item.get("description") or "").strip()[:2000] or None,
    }
    try:
        if "date" in start:
            start_date = date.fromisoformat(start["date"])
            end_date = date.fromisoformat(end["date"]) if "date" in end else start_date + timedelta(days=1)
            fields.update(all_day=True, start_date=start_date, end_date=max(end_date, start_date + timedelta(days=1)),
                          starts_at=None, ends_at=None)
        elif "dateTime" in start:
            starts_at = _parse_dt(start["dateTime"])
            ends_at = _parse_dt(end["dateTime"]) if "dateTime" in end else starts_at + timedelta(hours=1)
            if ends_at <= starts_at:
                ends_at = starts_at + timedelta(minutes=1)
            fields.update(all_day=False, starts_at=starts_at.astimezone(timezone.utc),
                          ends_at=ends_at.astimezone(timezone.utc), start_date=None, end_date=None)
        else:
            return None
    except (ValueError, KeyError):
        return None
    return fields


def in_window(fields: dict, now: datetime) -> bool:
    if fields["all_day"]:
        start = datetime.combine(fields["start_date"], time.min, tzinfo=timezone.utc)
        end = datetime.combine(fields["end_date"], time.min, tzinfo=timezone.utc)
    else:
        start, end = fields["starts_at"], fields["ends_at"]
    return end > now - WINDOW_PAST and start < now + WINDOW_FUTURE


def google_body(event: Event, tz_name: str) -> dict:
    body = {
        "summary": event.title,
        "location": event.location or "",
        "description": event.notes or "",
    }
    if event.all_day:
        body["start"] = {"date": event.start_date.isoformat()}
        body["end"] = {"date": event.end_date.isoformat()}
    else:
        tz = ZoneInfo(tz_name)
        body["start"] = {"dateTime": event.starts_at.astimezone(tz).isoformat(), "timeZone": tz_name}
        body["end"] = {"dateTime": event.ends_at.astimezone(tz).isoformat(), "timeZone": tz_name}
    return body


# ---------- Calendar list ----------


def refresh_calendar_list(db: Session, api: GoogleCalendarApi, account: GoogleAccount) -> None:
    remote = {c["id"]: c for c in api.list_calendars()}
    local = {c.google_id: c for c in account.calendars}

    for google_id, item in remote.items():
        cal = local.get(google_id)
        if cal is None:
            is_primary = bool(item.get("primary"))
            cal = GoogleCalendar(
                google_id=google_id,
                is_primary=is_primary,
                enabled=is_primary,  # start with just the person's main calendar
                member_id=account.member_id if is_primary else None,
            )
            account.calendars.append(cal)
        cal.name = (item.get("summaryOverride") or item.get("summary") or google_id)[:200]
        color = item.get("backgroundColor") or "#2f6f5e"
        cal.color = color[:7] if color.startswith("#") else "#2f6f5e"
        cal.writable = item.get("accessRole") in ("owner", "writer")
        cal.is_owner = item.get("accessRole") == "owner"

    for google_id, cal in local.items():
        if google_id not in remote:  # calendar deleted or unshared in Google
            remove_calendar_events(db, cal)
            account.calendars.remove(cal)
    db.flush()


def remove_calendar_events(db: Session, cal: GoogleCalendar) -> None:
    db.execute(delete(Event).where(Event.calendar_id == cal.id))
    cal.sync_token = None


# ---------- Pull ----------


def _local_event(db: Session, cal: GoogleCalendar, google_event_id: str) -> Event | None:
    return db.scalars(
        select(Event).where(Event.calendar_id == cal.id, Event.google_event_id == google_event_id)
    ).first()


def apply_remote(db: Session, cal: GoogleCalendar, household_id: int, item: dict, now: datetime) -> bool:
    """Apply one event from Google. Returns True if anything changed here."""
    local = _local_event(db, cal, item["id"])

    if item.get("status") == "cancelled":
        if local is not None:
            db.delete(local)
            return True
        return False

    fields = fields_from_google(item)
    if fields is None or not in_window(fields, now):
        if local is not None and not local.needs_push:
            db.delete(local)
            return True
        return False

    remote_updated = _parse_dt(item["updated"]) if item.get("updated") else now

    if local is None:
        event = Event(
            household_id=household_id,
            calendar_id=cal.id,
            google_event_id=item["id"],
            google_updated_at=remote_updated,
            **fields,
        )
        event.members = [cal.member] if cal.member and cal.member.active else []
        db.add(event)
        return True

    if local.needs_push and local.edited_at and local.edited_at > remote_updated:
        return False  # our edit is newer; it will be pushed
    if local.google_updated_at == remote_updated and not local.needs_push:
        return False  # nothing new

    for key, value in fields.items():
        setattr(local, key, value)
    local.google_updated_at = remote_updated
    local.needs_push = False
    local.deleted = False
    return True


def pull(db: Session, api: GoogleCalendarApi, cal: GoogleCalendar, household_id: int) -> int:
    try:
        items, next_token = api.list_events(cal.google_id, cal.sync_token)
    except SyncTokenExpired:
        log.info("Sync token expired for %s; doing a full sync", cal.name)
        db.execute(delete(Event).where(Event.calendar_id == cal.id, Event.needs_push.is_(False)))
        cal.sync_token = None
        items, next_token = api.list_events(cal.google_id, None)

    now = utcnow()
    changed = sum(apply_remote(db, cal, household_id, item, now) for item in items)
    cal.sync_token = next_token
    cal.last_synced_at = now
    db.commit()
    return changed


# ---------- Push ----------


def push(db: Session, api: GoogleCalendarApi, cal: GoogleCalendar, tz_name: str) -> int:
    pending = list(db.scalars(select(Event).where(Event.calendar_id == cal.id, Event.needs_push.is_(True))))
    pushed = 0
    for event in pending:
        if event.deleted:
            if event.google_event_id:
                api.delete_event(cal.google_id, event.google_event_id)
            db.delete(event)
        elif not cal.writable:
            event.needs_push = False  # can't write here; keep Google's version
        else:
            body = google_body(event, tz_name)
            if event.google_event_id:
                result = api.patch_event(cal.google_id, event.google_event_id, body)
            else:
                result = api.insert_event(cal.google_id, body)
                event.google_event_id = result["id"]
            event.google_updated_at = _parse_dt(result["updated"]) if result.get("updated") else utcnow()
            event.needs_push = False
        db.commit()  # save progress one event at a time
        pushed += 1
    return pushed


# ---------- Everything ----------


def sync_account(db: Session, http: httpx2.Client, settings: Settings, account: GoogleAccount, report: SyncReport) -> None:
    household = get_household(db)
    api = api_for(db, http, settings, account)
    try:
        refresh_calendar_list(db, api, account)
        db.commit()
        for cal in list(account.calendars):
            if not cal.enabled:
                continue
            report.pulled += pull(db, api, cal, household.id)
            report.pushed += push(db, api, cal, household.timezone)
        account.status = "ok"
        account.last_error = None
        account.last_synced_at = utcnow()
    except GoogleAuthError as e:
        db.rollback()
        account.status = "reconnect"
        account.last_error = str(e)[:500]
        report.errors.append(f"{account.email}: {e}")
    except GoogleError as e:
        db.rollback()
        account.last_error = str(e)[:500]
        report.errors.append(f"{account.email}: {e}")
    db.commit()


def sync_all(db: Session, http: httpx2.Client, settings: Settings) -> SyncReport:
    report = SyncReport()
    accounts = list(db.scalars(select(GoogleAccount).where(GoogleAccount.status == "ok")))
    for account in accounts:
        report.accounts += 1
        sync_account(db, http, settings, account, report)
    if report.pulled or report.pushed:
        bump_version(db)
        db.commit()
    return report
