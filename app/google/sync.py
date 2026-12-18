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
from app.repeats import exdate_keys, key_for, start_of_key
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
    rule, exdates = _recurrence(item.get("recurrence") or [], fields)
    fields["rrule"] = rule
    fields["exdates"] = ",".join(sorted(exdates)) or None
    fields["recurring_google_id"] = item.get("recurringEventId")
    fields["original_start"] = original_key(item)
    return fields


def original_key(item: dict) -> str | None:
    """For one changed time of a repeating Google event: the key of the time it replaces."""
    original = item.get("originalStartTime") or {}
    try:
        if "dateTime" in original:
            return key_for(_parse_dt(original["dateTime"]))
        if "date" in original:
            return key_for(date.fromisoformat(original["date"]))
    except ValueError:
        pass
    return None


def _recurrence(lines: list[str], fields: dict) -> tuple[str | None, set[str]]:
    """Google's recurrence lines ("RRULE:FREQ=WEEKLY", "EXDATE;TZID=...:20261218T090000")
    as our rule and skipped-time keys. RDATE lines aren't used."""
    rule, keys = None, set()
    for line in lines:
        name, _, value = line.partition(":")
        head, *params = name.upper().split(";")
        if head == "RRULE" and rule is None:
            rule = value.strip()[:500] or None
        elif head == "EXDATE":
            tz_name = next((p.split("=", 1)[1] for p in params if p.startswith("TZID=")), None)
            for v in value.split(","):
                v = v.strip()
                try:
                    if v.endswith("Z"):
                        keys.add(key_for(datetime.strptime(v, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)))
                    elif "T" in v:
                        tz = ZoneInfo(tz_name) if tz_name else timezone.utc
                        keys.add(key_for(datetime.strptime(v, "%Y%m%dT%H%M%S").replace(tzinfo=tz)))
                    else:
                        keys.add(key_for(datetime.strptime(v, "%Y%m%d").date()))
                except (ValueError, KeyError):
                    continue
    return rule, keys


def recurrence_lines(event: Event, tz_name: str) -> list[str]:
    """Our rule and skipped times as Google's recurrence lines."""
    if not event.rrule:
        return []
    lines = ["RRULE:" + event.rrule]
    keys = sorted(exdate_keys(event))
    if keys and event.all_day:
        lines.append("EXDATE;VALUE=DATE:" + ",".join(keys))
    elif keys:
        tz = ZoneInfo(tz_name)
        local = [start_of_key(k, tz) for k in keys]
        lines.append(f"EXDATE;TZID={tz_name}:" + ",".join(d.strftime("%Y%m%dT%H%M%S") for d in local if d))
    return lines


def in_window(fields: dict, now: datetime) -> bool:
    if fields.get("rrule"):  # a repeating event: kept if it starts before the window ends
        start = (datetime.combine(fields["start_date"], time.min, tzinfo=timezone.utc) if fields["all_day"]
                 else fields["starts_at"])
        return start < now + WINDOW_FUTURE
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
    if not event.recurring_google_id:  # one time of a repeating event has no rule of its own
        body["recurrence"] = recurrence_lines(event, tz_name)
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


def _members_for(db: Session, cal: GoogleCalendar, item: dict) -> list:
    """Who a new event from Google is for: like its repeating event if it's one time of one,
    else the calendar's owner."""
    if item.get("recurringEventId"):
        master = _local_event(db, cal, item["recurringEventId"])
        if master is not None:
            return list(master.members)
    return [cal.member] if cal.member and cal.member.active else []


def apply_remote(db: Session, cal: GoogleCalendar, household_id: int, item: dict, now: datetime) -> bool:
    """Apply one event from Google. Returns True if anything changed here."""
    local = _local_event(db, cal, item["id"])

    if item.get("status") == "cancelled":
        if item.get("recurringEventId"):
            # One time of a repeating event was cancelled: keep a hidden marker so it's skipped.
            key = original_key(item) or (local.original_start if local else None)
            if key is None:
                return False
            if local is None:
                db.add(Event(household_id=household_id, calendar_id=cal.id, google_event_id=item["id"],
                             title="(cancelled)", deleted=True, recurring_google_id=item["recurringEventId"],
                             original_start=key))
                return True
            if local.deleted and not local.needs_push:
                return False
            local.deleted, local.needs_push, local.original_start = True, False, key
            return True
        if local is not None:
            for other in db.scalars(select(Event).where(Event.calendar_id == cal.id,
                                                        Event.recurring_google_id == item["id"])):
                db.delete(other)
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
        moving = db.scalars(select(Event.id).where(Event.moved_from_id == cal.id,
                                                   Event.google_event_id == item["id"])).first()
        if moving is not None:
            return False  # being moved to another calendar; Google hears of it on this sync
        event = Event(
            household_id=household_id,
            calendar_id=cal.id,
            google_event_id=item["id"],
            google_updated_at=remote_updated,
            **fields,
        )
        event.members = _members_for(db, cal, item)
        db.add(event)
        db.flush()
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
    full = cal.sync_token is None
    try:
        items, next_token = api.list_events(cal.google_id, cal.sync_token)
    except SyncTokenExpired:
        log.info("Sync token expired for %s; doing a full sync", cal.name)
        db.execute(delete(Event).where(Event.calendar_id == cal.id, Event.needs_push.is_(False)))
        cal.sync_token = None
        full = False  # nothing left to tidy
        items, next_token = api.list_events(cal.google_id, None)

    now = utcnow()
    # Repeating events before their changed times, so those can find them.
    items.sort(key=lambda i: bool(i.get("recurringEventId")))
    if full:
        _keep_people(db, cal, items)
    changed = sum(apply_remote(db, cal, household_id, item, now) for item in items)
    if full:
        changed += _drop_missing(db, cal, items)
    cal.sync_token = next_token
    cal.last_synced_at = now
    db.commit()
    return changed


def _keep_people(db: Session, cal: GoogleCalendar, items: list[dict]) -> None:
    """Before a full sync: a repeating event used to arrive as one copy per time (ids like
    "abc_20261218T150000Z"). Keep who those copies were for on the repeating event."""
    masters = {i["id"] for i in items if i.get("recurrence")}
    if not masters:
        return
    for event in db.scalars(select(Event).where(Event.calendar_id == cal.id, Event.google_event_id.like("%\\_%", escape="\\"))):
        base = event.google_event_id.rsplit("_", 1)[0]
        if base in masters and _local_event(db, cal, base) is None:
            db.add(Event(household_id=event.household_id, calendar_id=cal.id, google_event_id=base,
                         title=event.title, all_day=event.all_day, starts_at=event.starts_at, ends_at=event.ends_at,
                         start_date=event.start_date, end_date=event.end_date, members=list(event.members)))
            db.flush()


def _drop_missing(db: Session, cal: GoogleCalendar, items: list[dict]) -> int:
    """After a full sync: remove events from Google that Google no longer has (unless they
    have changes waiting to go up)."""
    ids = {i["id"] for i in items}
    gone = [e for e in db.scalars(select(Event).where(Event.calendar_id == cal.id, Event.google_event_id.is_not(None),
                                                       Event.needs_push.is_(False)))
            if e.google_event_id not in ids]
    for e in gone:
        db.delete(e)
    return len(gone)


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
            if event.moved_from_id and event.google_event_id:
                source = db.get(GoogleCalendar, event.moved_from_id)
                moved = api.move_event(source.google_id, event.google_event_id, cal.google_id) if source else None
                if moved is None:  # gone from the old calendar: add it here as new
                    event.google_event_id = None
                event.moved_from_id = None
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
