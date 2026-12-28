"""Repeating events against the real Google Calendar, to check that it behaves like
tests/fake_google.py. Skipped unless REAL_GOOGLE=1.

It uses the Google account already connected in this computer's app, makes a temporary
calendar there, and deletes it at the end.
"""

import os
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx2
import pytest
from sqlalchemy import select

from app.config import Settings
from app.db import make_engine, make_session_factory
from app.google.client_setup import apply_saved
from app.google.oauth import can_manage
from app.google.sync import api_for, fields_from_google, google_body, original_key
from app.migrate import database_file
from app.models import Event, GoogleAccount
from app.repeats import build_rule, end_before, key_for

pytestmark = pytest.mark.skipif(os.environ.get("REAL_GOOGLE") != "1", reason="set REAL_GOOGLE=1 to use real Google")

TZ_NAME = "America/New_York"
TZ = ZoneInfo(TZ_NAME)
FIRST = date.today() + timedelta(days=7)


# "module" scope: set up before conftest.py hides your .env and the built-in sign-in.
@pytest.fixture(scope="module")
def real():
    settings = Settings()
    path = database_file(settings.database_url)
    assert path is not None and path.exists(), "Run the app and connect a Google account first."
    engine = make_engine(settings.database_url)
    with make_session_factory(engine)() as db, httpx2.Client() as http:
        apply_saved(settings, db)
        accounts = db.scalars(select(GoogleAccount).where(GoogleAccount.status == "ok"))
        account = next((a for a in accounts if can_manage(a.scopes)), None)
        assert account, "Connect a Google account in the app (and allow it to make calendars) first."
        api = api_for(db, http, settings, account)
        calendar_id = api.create_calendar("Family Calendar test (safe to delete)", TZ_NAME)["id"]
        try:
            yield api, calendar_id
        finally:
            api.delete_calendar(calendar_id)
    engine.dispose()


def instance_keys(api, calendar_id: str, event_id: str) -> list[str]:
    """The times Google itself says a repeating event has."""
    path = f"/calendars/{quote(calendar_id, safe='')}/events/{event_id}/instances"
    items = api._check(api._request("GET", path))["items"]
    return sorted(original_key(i) for i in items)


def daily_event(**more) -> Event:
    start = datetime.combine(FIRST, time(17), tzinfo=TZ).astimezone(timezone.utc)
    return Event(title="Practice", all_day=False, starts_at=start, ends_at=start + timedelta(hours=1), **more)


def daily_keys() -> list[str]:
    return [key_for(datetime.combine(FIRST + timedelta(days=n), time(17), tzinfo=TZ)) for n in range(5)]


def test_skipped_changed_and_cancelled_times(real):
    api, calendar_id = real
    keys = daily_keys()
    event = daily_event(rrule="FREQ=DAILY;COUNT=5", exdates=keys[3])
    master = api.insert_event(calendar_id, google_body(event, TZ_NAME))["id"]

    assert instance_keys(api, calendar_id, master) == [keys[0], keys[1], keys[2], keys[4]]
    items, token = api.list_events(calendar_id, None)
    [series] = [i for i in items if i["id"] == master]
    fields = fields_from_google(series)
    assert (fields["rrule"], fields["exdates"]) == ("FREQ=DAILY;COUNT=5", keys[3])

    # Google's id for one time is the series' id and our key.
    changed, cancelled = f"{master}_{keys[1]}", f"{master}_{keys[2]}"
    api.patch_event(calendar_id, changed, {"summary": "Practice (late)"})
    api.delete_event(calendar_id, cancelled)

    # Both a later sync and a first sync report them.
    for sync_token in (token, None):
        items, _ = api.list_events(calendar_id, sync_token)
        found = {i["id"]: i for i in items}
        assert found[changed]["recurringEventId"] == master
        assert original_key(found[changed]) == keys[1]
        assert found[cancelled]["status"] == "cancelled"
        assert found[cancelled]["recurringEventId"] == master
        assert original_key(found[cancelled]) == keys[2]


def test_stopping_a_series_before_one_time(real):
    api, calendar_id = real
    keys = daily_keys()
    event = daily_event(rrule=end_before("FREQ=DAILY", keys[3], False, TZ))
    master = api.insert_event(calendar_id, google_body(event, TZ_NAME))["id"]
    assert instance_keys(api, calendar_id, master) == keys[:3]


def test_an_all_day_series_with_a_last_day(real):
    api, calendar_id = real
    days = [FIRST + timedelta(weeks=n) for n in range(3)]
    rule = build_rule("weekly", [], "on", days[2], None, FIRST, True, TZ)
    event = Event(title="Trash", all_day=True, start_date=FIRST, end_date=FIRST + timedelta(days=1),
                  rrule=rule, exdates=key_for(days[1]))
    master = api.insert_event(calendar_id, google_body(event, TZ_NAME))["id"]
    assert instance_keys(api, calendar_id, master) == [key_for(days[0]), key_for(days[2])]
