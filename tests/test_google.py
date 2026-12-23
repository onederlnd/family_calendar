import re
import sqlite3
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.fake_google import FakeGoogle

GREEN, BLUE = "#2f6f5e", "#2563eb"
PRIMARY = "parent@example.com"

# Event dates near "now" so they fall inside the sync window.
SOON = (datetime.now(timezone.utc) + timedelta(days=3)).date()


@pytest.fixture
def google():
    return FakeGoogle()


@pytest.fixture
def gsettings(tmp_path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        household_name="Testers",
        timezone="America/New_York",
        google_client_id="client-id.apps.googleusercontent.com",
        google_client_secret="client-secret",
        google_sync_minutes=0,  # tests sync explicitly
    )


@pytest.fixture
def gclient(gsettings, google):
    with TestClient(create_app(gsettings, google_transport=google.transport())) as c:
        c.post("/setup", data={"household_name": "Testers", "name": "Alex", "color": GREEN,
                               "passcode": "246810", "passcode_confirm": "246810"})
        yield c


def rows(settings, sql, *args):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql, args).fetchall()


def connect(client, member_id=1, code="good-code"):
    resp = client.post("/portal/google/connect", data={"member_id": str(member_id)}, follow_redirects=False)
    assert resp.status_code == 303
    url = urlparse(resp.headers["location"])
    assert url.netloc == "accounts.google.com"
    query = parse_qs(url.query)
    return client.get("/portal/google/callback", params={"state": query["state"][0], "code": code})


def sync(client):
    return client.post("/portal/google/sync", follow_redirects=False)


def add_wall_event(client, **fields):
    data = {"title": "Dentist", "start_date": SOON.isoformat(), "start_time": "15:00",
            "end_date": "", "end_time": "16:00", "next": "/"}
    data.update(fields)
    return client.post("/events/new", data=data, follow_redirects=False)


def week_html(client):
    return client.get(f"/week?start={SOON.isoformat()}").text


def timed(day, start, end):
    return {"start": {"dateTime": f"{day}T{start}:00-05:00"}, "end": {"dateTime": f"{day}T{end}:00-05:00"}}


# ---------- Connecting ----------

def test_settings_page_explains_setup_when_not_configured(client):
    client.post("/setup", data={"household_name": "T", "name": "Alex", "color": GREEN,
                                "passcode": "246810", "passcode_confirm": "246810"})
    page = client.get("/portal/google")
    assert "Set Up Google Sign-In" in page.text and 'action="/portal/google/client"' in page.text
    assert "http://localhost:8000/portal/google/callback" in page.text
    assert ".env" not in page.text  # nothing to edit by hand


# ---------- Setting up Google sign-in in the app ----------

GOOD_ID, GOOD_SECRET = "555-abc.apps.googleusercontent.com", "GOCSPX-right"


@pytest.fixture
def bare(tmp_path, google):
    """A family with Google sign-in not set up yet."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}", household_name="Testers",
                        timezone="America/New_York", google_sync_minutes=0)
    google.client = (GOOD_ID, GOOD_SECRET)
    with TestClient(create_app(settings, google_transport=google.transport())) as c:
        c.post("/setup", data={"household_name": "Testers", "name": "Alex", "color": GREEN,
                               "passcode": "246810", "passcode_confirm": "246810"})
        yield c, settings


def test_client_pasted_in_the_app_is_checked_saved_and_used(bare, google, tmp_path):
    client, settings = bare
    resp = client.post("/portal/google/connect", data={"member_id": "1"}, follow_redirects=False)
    assert resp.headers["location"] == "/portal/google?notice=not_configured"

    # Plain-words problems before asking Google.
    resp = client.post("/portal/google/client", data={"client_id": "GOCSPX-right", "client_secret": GOOD_ID})
    assert resp.status_code == 400 and "doesn&#39;t look like a Client ID" in resp.text
    resp = client.post("/portal/google/client", data={"client_id": GOOD_ID, "client_secret": GOOD_ID})
    assert resp.status_code == 400 and "Client ID in the secret box" in resp.text
    # Google says the pair is wrong.
    resp = client.post("/portal/google/client", data={"client_id": GOOD_ID, "client_secret": "GOCSPX-wrong"})
    assert resp.status_code == 400 and "recognize that Client ID and secret" in resp.text
    assert GOOD_ID in resp.text and "GOCSPX-wrong" not in resp.text  # the secret isn't shown back

    # Pasted with spaces, quotes and the .env name: still fine.
    resp = client.post("/portal/google/client", follow_redirects=False,
                       data={"client_id": f'  "{GOOD_ID}" ', "client_secret": f"FC_GOOGLE_CLIENT_SECRET={GOOD_SECRET}\n"})
    assert resp.headers["location"] == "/portal/google?notice=client_saved"
    assert settings.google_configured and settings.google_client_id == GOOD_ID
    [(saved_id, secret_enc)] = rows(settings, "SELECT google_client_id, google_client_secret_enc FROM household")
    assert saved_id == GOOD_ID and GOOD_SECRET not in secret_enc  # stored encrypted

    page = client.get("/portal/google?notice=client_saved").text
    assert "Google sign-in is set up" in page and "Connect with Google" in page
    assert 'action="/portal/google/client"' not in page and "/portal/google/setup" in page
    assert 'action="/portal/google/client"' in client.get("/portal/google/setup").text

    assert connect(client).status_code == 200
    assert rows(settings, "SELECT email FROM google_account") == [(PRIMARY,)]

    # After a restart, with nothing in .env, it's still set up.
    fresh = Settings(database_url=settings.database_url, household_name="Testers",
                     timezone="America/New_York", google_sync_minutes=0)
    with TestClient(create_app(fresh, google_transport=google.transport())):
        assert fresh.google_configured and fresh.google_client_secret == GOOD_SECRET


def test_connect_from_a_tailscale_link_comes_back_there(gclient, google):
    tablet = TestClient(gclient.app, base_url="https://family-pc.tail1234.ts.net")
    tablet.post("/portal/unlock/1", data={"passcode": "246810"})
    page = tablet.get("/portal/google/setup").text
    assert "http://localhost:8000/portal/google/callback" in page
    assert "https://family-pc.tail1234.ts.net/portal/google/callback" in page  # both to add in Google

    resp = tablet.post("/portal/google/connect", data={"member_id": "1"}, follow_redirects=False)
    query = parse_qs(urlparse(resp.headers["location"]).query)
    assert query["redirect_uri"] == ["https://family-pc.tail1234.ts.net/portal/google/callback"]
    assert tablet.get("/portal/google/callback", params={"state": query["state"][0], "code": "good-code"}).status_code == 200
    assert google.redirects == ["https://family-pc.tail1234.ts.net/portal/google/callback"]

    # On the computer itself it stays localhost.
    resp = gclient.post("/portal/google/connect", data={"member_id": "1"}, follow_redirects=False)
    assert parse_qs(urlparse(resp.headers["location"]).query)["redirect_uri"] == [
        "http://localhost:8000/portal/google/callback"]


def test_connect_flow(gclient, gsettings, google):
    page = connect(gclient)
    assert page.status_code == 200 and "Connected" in page.text
    assert 'url=/portal/google?notice=connected' in page.text

    [(email, status, member_id, token_enc)] = rows(
        gsettings, "SELECT email, status, member_id, refresh_token_enc FROM google_account")
    assert (email, status, member_id) == (PRIMARY, "ok", 1)
    assert google.refresh_token not in token_enc  # stored encrypted

    [(name, enabled, is_default, writable, cal_member)] = rows(
        gsettings, "SELECT name, enabled, is_default, writable, member_id FROM google_calendar")
    assert (name, enabled, is_default, writable, cal_member) == ("Parent", 1, 1, 1, 1)

    settings_page = gclient.get("/portal/google")
    assert PRIMARY in settings_page.text and "Parent" in settings_page.text
    # The help is folded into its own card, the buttons sit in the Save bar, and each column is
    # labelled so the table can turn into cards on a phone.
    assert 'class="more-options cal-help"' in settings_page.text
    assert 'data-tab="Calendars"' in settings_page.text and 'data-tab="Accounts"' in settings_page.text
    assert 'class="save-bar"' in settings_page.text and ">Sync Now</button>" in settings_page.text
    assert "data-whose-open" in settings_page.text and "Everyone" in settings_page.text


def test_authorization_request_asks_for_offline_access_with_pkce(gclient):
    resp = gclient.post("/portal/google/connect", data={"member_id": "1"}, follow_redirects=False)
    query = parse_qs(urlparse(resp.headers["location"]).query)
    assert query["access_type"] == ["offline"] and query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"] == ["http://localhost:8000/portal/google/callback"]
    assert "https://www.googleapis.com/auth/calendar.events" in query["scope"][0]


def test_callback_rejects_wrong_state(gclient, gsettings):
    gclient.post("/portal/google/connect", data={"member_id": "1"})
    resp = gclient.get("/portal/google/callback", params={"state": "forged", "code": "good-code"})
    assert resp.status_code == 400 and "expired or didn" in resp.text
    assert rows(gsettings, "SELECT count(*) FROM google_account") == [(0,)]


def test_callback_without_cookie_is_rejected(gsettings, google):
    with TestClient(create_app(gsettings, google_transport=google.transport())) as fresh:
        resp = fresh.get("/portal/google/callback", params={"state": "x", "code": "good-code"})
        assert resp.status_code == 400


def test_cancelled_sign_in(gclient):
    resp = gclient.post("/portal/google/connect", data={"member_id": "1"}, follow_redirects=False)
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    page = gclient.get("/portal/google/callback", params={"state": state, "error": "access_denied"})
    assert page.status_code == 400 and "cancelled" in page.text


def test_connect_requires_unlocked_portal(gclient):
    gclient.post("/portal/lock")
    resp = gclient.post("/portal/google/connect", data={"member_id": "1"}, follow_redirects=False)
    assert resp.headers["location"] == "/portal/unlock"


# ---------- Pulling from Google ----------

def test_first_sync_pulls_events(gclient, google):
    google.put_event(PRIMARY, summary="Swim practice", **timed(SOON, "16:00", "17:00"))
    google.put_event(PRIMARY, summary="Vacation", start={"date": SOON.isoformat()},
                     end={"date": (SOON + timedelta(days=2)).isoformat()})
    connect(gclient)
    assert sync(gclient).headers["location"] == "/portal/google?notice=synced"

    html = week_html(gclient)
    assert "Swim practice" in html and "4 PM" in html
    # Two days; Google's end date is exclusive like ours. (By day: SOON + 1 can be in the next week.)
    days = [gclient.get(f"/day/{SOON + timedelta(days=n)}").text for n in range(3)]
    assert [">Vacation<" in d for d in days] == [True, True, False]
    assert f"--ev-color: {GREEN}" in html  # primary calendar belongs to Alex


def test_remote_changes_and_deletes_are_pulled(gclient, google):
    ev = google.put_event(PRIMARY, summary="Recital", **timed(SOON, "18:00", "19:00"))
    connect(gclient)
    sync(gclient)

    google.put_event(PRIMARY, id=ev["id"], summary="Recital (moved)", **timed(SOON, "19:00", "20:00"))
    sync(gclient)
    html = week_html(gclient)
    assert "Recital (moved)" in html and "7 PM" in html

    google.cancel_event(PRIMARY, ev["id"])
    sync(gclient)
    assert "Recital" not in week_html(gclient)


def test_incremental_sync_uses_sync_token(gclient, gsettings, google):
    connect(gclient)
    sync(gclient)
    [(token,)] = rows(gsettings, "SELECT sync_token FROM google_calendar")
    assert token and token.startswith("tok-")


def test_expired_sync_token_triggers_full_resync(gclient, google):
    google.put_event(PRIMARY, summary="Book club", **timed(SOON, "19:00", "20:00"))
    connect(gclient)
    sync(gclient)
    google.expire_sync_tokens = True
    assert sync(gclient).headers["location"].endswith("synced")
    assert week_html(gclient).count(">Book club<") == 1


def test_events_far_away_are_not_kept(gclient, gsettings, google):
    far = (datetime.now(timezone.utc) + timedelta(days=900)).date()
    google.put_event(PRIMARY, summary="Far future", **timed(far, "10:00", "11:00"))
    connect(gclient)
    sync(gclient)
    assert rows(gsettings, "SELECT count(*) FROM event") == [(0,)]


# ---------- Pushing to Google ----------

def test_event_added_on_wall_goes_to_default_calendar(gclient, gsettings, google):
    connect(gclient)
    form = gclient.get("/events/new").text
    assert ">Parent</span>" in form and "Only on This Wall" in form

    cal_id = rows(gsettings, "SELECT id FROM google_calendar")[0][0]
    add_wall_event(gclient, calendar_id=str(cal_id))
    sync(gclient)

    [remote] = google.live_events(PRIMARY)
    assert remote["summary"] == "Dentist"
    assert remote["start"]["timeZone"] == "America/New_York"
    assert remote["start"]["dateTime"].startswith(f"{SOON.isoformat()}T15:00:00")
    [(google_id, needs_push)] = rows(gsettings, "SELECT google_event_id, needs_push FROM event")
    assert google_id == remote["id"] and needs_push == 0


def test_all_day_event_pushed_with_exclusive_end(gclient, gsettings, google):
    connect(gclient)
    cal_id = rows(gsettings, "SELECT id FROM google_calendar")[0][0]
    add_wall_event(gclient, title="Trip", all_day="1", end_date=(SOON + timedelta(days=1)).isoformat(),
                   calendar_id=str(cal_id))
    sync(gclient)
    [remote] = google.live_events(PRIMARY)
    assert remote["start"] == {"date": SOON.isoformat()}
    assert remote["end"] == {"date": (SOON + timedelta(days=2)).isoformat()}


def test_wall_only_events_stay_local(gclient, google):
    connect(gclient)
    add_wall_event(gclient, calendar_id="")
    sync(gclient)
    assert google.live_events(PRIMARY) == []
    assert "Dentist" in week_html(gclient)


def test_edit_and_delete_are_pushed(gclient, gsettings, google):
    ev = google.put_event(PRIMARY, summary="Practice", **timed(SOON, "16:00", "17:00"))
    connect(gclient)
    sync(gclient)
    local_id = rows(gsettings, "SELECT id FROM event")[0][0]

    gclient.post(f"/events/{local_id}", data={"title": "Practice (gym)", "start_date": SOON.isoformat(),
                                              "start_time": "17:00", "end_date": SOON.isoformat(), "end_time": "18:00"})
    sync(gclient)
    assert google.events[PRIMARY][ev["id"]]["summary"] == "Practice (gym)"
    assert google.events[PRIMARY][ev["id"]]["start"]["dateTime"].startswith(f"{SOON.isoformat()}T17:00")

    gclient.post(f"/events/{local_id}/delete", data={"next": "/"})
    assert "Practice" not in week_html(gclient)  # hidden right away
    sync(gclient)
    assert google.events[PRIMARY][ev["id"]]["status"] == "cancelled"
    assert rows(gsettings, "SELECT count(*) FROM event") == [(0,)]


# ---------- Latest edit wins ----------

def test_newer_local_edit_beats_older_google_change(gclient, gsettings, google):
    ev = google.put_event(PRIMARY, summary="Party", **timed(SOON, "14:00", "15:00"))
    connect(gclient)
    sync(gclient)
    local_id = rows(gsettings, "SELECT id FROM event")[0][0]

    google.clock = datetime.now(timezone.utc) - timedelta(minutes=5)  # Google edit happened earlier
    google.put_event(PRIMARY, id=ev["id"], summary="Party (Google edit)")
    gclient.post(f"/events/{local_id}", data={"title": "Party (wall edit)", "start_date": SOON.isoformat(),
                                              "start_time": "14:00", "end_date": SOON.isoformat(), "end_time": "15:00"})
    google.clock = None
    sync(gclient)
    assert google.events[PRIMARY][ev["id"]]["summary"] == "Party (wall edit)"
    assert "Party (wall edit)" in week_html(gclient)


def test_newer_google_change_beats_older_local_edit(gclient, gsettings, google):
    ev = google.put_event(PRIMARY, summary="Party", **timed(SOON, "14:00", "15:00"))
    connect(gclient)
    sync(gclient)
    local_id = rows(gsettings, "SELECT id FROM event")[0][0]

    gclient.post(f"/events/{local_id}", data={"title": "Party (wall edit)", "start_date": SOON.isoformat(),
                                              "start_time": "14:00", "end_date": SOON.isoformat(), "end_time": "15:00"})
    google.clock = datetime.now(timezone.utc) + timedelta(minutes=5)  # Google edit happened later
    google.put_event(PRIMARY, id=ev["id"], summary="Party (Google edit)")
    google.clock = None
    sync(gclient)
    assert google.events[PRIMARY][ev["id"]]["summary"] == "Party (Google edit)"
    assert "Party (Google edit)" in week_html(gclient)


# ---------- Calendars ----------

def test_choose_calendars_and_owners(gclient, gsettings, google):
    google.add_calendar("kids@group.calendar.google.com", "Kids", color="#ff0000")
    google.put_event("kids@group.calendar.google.com", summary="Field trip", **timed(SOON, "09:00", "12:00"))
    connect(gclient)
    gclient.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    sync(gclient)
    assert "Field trip" not in week_html(gclient)  # only the main calendar starts enabled

    cals = dict(rows(gsettings, "SELECT google_id, id FROM google_calendar"))
    primary_id, kids_id = cals[PRIMARY], cals["kids@group.calendar.google.com"]
    sam_id = rows(gsettings, "SELECT id FROM member WHERE name='Sam'")[0][0]
    gclient.post("/portal/google/calendars", data={
        f"enabled_{primary_id}": "1", f"member_{primary_id}": "1",
        f"enabled_{kids_id}": "1", f"member_{kids_id}": str(sam_id),
        "default_calendar": str(primary_id),
    })
    sync(gclient)
    html = week_html(gclient)
    assert "Field trip" in html and f"--ev-color: {BLUE}" in html

    # Turning a calendar off removes its events from the wall.
    gclient.post("/portal/google/calendars", data={f"enabled_{primary_id}": "1", "default_calendar": str(primary_id)})
    assert "Field trip" not in week_html(gclient)


def test_read_only_calendar_events_cannot_be_changed(gclient, gsettings, google):
    google.add_calendar("holidays@group.v.calendar.google.com", "Holidays", role="reader")
    google.put_event("holidays@group.v.calendar.google.com", summary="Holiday",
                     start={"date": SOON.isoformat()}, end={"date": (SOON + timedelta(days=1)).isoformat()})
    connect(gclient)
    cals = dict(rows(gsettings, "SELECT google_id, id FROM google_calendar"))
    gclient.post("/portal/google/calendars", data={
        f"enabled_{cals[PRIMARY]}": "1", f"enabled_{cals['holidays@group.v.calendar.google.com']}": "1",
        "default_calendar": str(cals[PRIMARY]),
    })
    sync(gclient)
    event_id = rows(gsettings, "SELECT id FROM event WHERE title='Holiday'")[0][0]

    page = gclient.get(f"/events/{event_id}/edit")
    assert "can only read" in page.text and "Delete event" not in page.text
    resp = gclient.post(f"/events/{event_id}", data={"title": "Hacked", "start_date": SOON.isoformat(), "all_day": "1"})
    assert resp.status_code == 403
    gclient.post(f"/events/{event_id}/delete", data={"next": "/"})
    assert rows(gsettings, "SELECT title FROM event WHERE id=?", event_id) == [("Holiday",)]
    # And the read-only calendar isn't offered for new events.
    assert "Holidays (Google)" not in gclient.get("/events/new").text


def test_calendar_removed_in_google_disappears(gclient, gsettings, google):
    google.add_calendar("old@group.calendar.google.com", "Old")
    connect(gclient)
    del google.calendars["old@group.calendar.google.com"]
    sync(gclient)
    names = [r[0] for r in rows(gsettings, "SELECT name FROM google_calendar")]
    assert names == ["Parent"]


# ---------- Problems ----------

def test_revoked_access_asks_to_reconnect(gclient, gsettings, google):
    connect(gclient)
    rows(gsettings, "UPDATE google_account SET access_token_expires_at = '2000-01-01 00:00:00'")
    google.revoked = True
    assert sync(gclient).headers["location"].endswith("sync_problem")
    assert rows(gsettings, "SELECT status FROM google_account") == [("reconnect",)]
    assert "Needs reconnecting" in gclient.get("/portal/google").text

    # Reconnecting fixes it.
    google.revoked = False
    connect(gclient)
    assert rows(gsettings, "SELECT status FROM google_account") == [("ok",)]


def test_disconnect_removes_account_and_events(gclient, gsettings, google):
    google.put_event(PRIMARY, summary="Lunch", **timed(SOON, "12:00", "13:00"))
    connect(gclient)
    sync(gclient)
    account_id = rows(gsettings, "SELECT id FROM google_account")[0][0]
    gclient.post(f"/portal/google/accounts/{account_id}/remove")
    assert rows(gsettings, "SELECT count(*) FROM google_account") == [(0,)]
    assert rows(gsettings, "SELECT count(*) FROM event") == [(0,)]
    assert google.revoked
    assert len(google.live_events(PRIMARY)) == 1  # still in Google


def test_google_pages_need_unlock(gclient):
    gclient.post("/portal/lock")
    for method, url in [("get", "/portal/google"), ("post", "/portal/google/sync"),
                        ("post", "/portal/google/calendars"), ("post", "/portal/google/accounts/1/remove"),
                        ("post", "/portal/google/accounts/1/reconnect"), ("post", "/portal/google/calendars/new"),
                        ("get", "/portal/google/calendars/1"), ("post", "/portal/google/calendars/1/rename"),
                        ("post", "/portal/google/calendars/1/delete")]:
        resp = getattr(gclient, method)(url, follow_redirects=False)
        assert resp.headers["location"] == "/portal/unlock", url


# ---------- Creating, renaming and deleting calendars ----------

def test_adding_a_calendar(gclient, gsettings, google):
    connect(gclient)
    page = gclient.get("/portal/google").text
    assert "Add a Calendar" in page and "Reconnect" not in page
    resp = gclient.post("/portal/google/calendars/new", data={"account_id": "1", "name": "  Kids'   sports ", "member_id": "1"},
                        follow_redirects=False)
    assert resp.headers["location"] == "/portal/google?notice=cal_added"
    made = [c for c in google.calendars.values() if c["summary"] == "Kids' sports"]
    assert len(made) == 1
    assert rows(gsettings, "SELECT name, enabled, is_owner, writable, member_id, color FROM google_calendar WHERE google_id = ?",
                made[0]["id"]) == [("Kids' sports", 1, 1, 1, 1, "#d4537e")]
    # Events added on the wall for it show up after the next sync, like any calendar.
    google.put_event(made[0]["id"], summary="Soccer", **timed(SOON, "16:00", "17:00"))
    sync(gclient)
    assert "Soccer" in week_html(gclient)


def test_adding_a_calendar_needs_a_name(gclient, google):
    connect(gclient)
    resp = gclient.post("/portal/google/calendars/new", data={"account_id": "1", "name": "   "})
    assert resp.status_code == 400 and "Give the calendar a name" in resp.text
    assert len(google.calendars) == 1


def test_renaming_and_deleting(gclient, gsettings, google):
    google.add_calendar("team@group", "Team")
    google.put_event("team@group", summary="Practice", **timed(SOON, "16:00", "17:00"))
    connect(gclient)
    team_id = rows(gsettings, "SELECT id FROM google_calendar WHERE google_id = 'team@group'")[0][0]
    gclient.post("/portal/google/calendars", data={f"enabled_{team_id}": "1"})
    sync(gclient)
    assert f'href="/portal/google/calendars/{team_id}">Edit' in gclient.get("/portal/google").text

    resp = gclient.post(f"/portal/google/calendars/{team_id}/rename", data={"name": "Soccer team"}, follow_redirects=False)
    assert resp.headers["location"] == "/portal/google?notice=cal_renamed"
    assert google.calendars["team@group"]["summary"] == "Soccer team"
    assert rows(gsettings, f"SELECT name FROM google_calendar WHERE id = {team_id}") == [("Soccer team",)]

    page = gclient.get(f"/portal/google/calendars/{team_id}").text
    assert "can&#39;t be undone" in page or "can't be undone" in page
    assert "(1 on the wall now)" in page
    resp = gclient.post(f"/portal/google/calendars/{team_id}/delete", follow_redirects=False)
    assert resp.headers["location"] == "/portal/google?notice=cal_deleted"
    assert "team@group" not in google.calendars
    assert rows(gsettings, f"SELECT count(*) FROM google_calendar WHERE id = {team_id}") == [(0,)]
    assert rows(gsettings, "SELECT count(*) FROM event WHERE title = 'Practice'") == [(0,)]


def test_main_and_shared_calendars_cant_be_deleted(gclient, gsettings, google):
    google.add_calendar("school@group", "School", role="reader")
    connect(gclient)
    primary_id = rows(gsettings, "SELECT id FROM google_calendar WHERE is_primary = 1")[0][0]
    school_id = rows(gsettings, "SELECT id FROM google_calendar WHERE google_id = 'school@group'")[0][0]
    page = gclient.get(f"/portal/google/calendars/{primary_id}").text
    assert "doesn&#39;t allow deleting" in page or "doesn't allow deleting" in page
    assert gclient.post(f"/portal/google/calendars/{primary_id}/delete").status_code == 404
    assert gclient.get(f"/portal/google/calendars/{school_id}").status_code == 404  # not theirs to change
    assert gclient.post(f"/portal/google/calendars/{school_id}/delete").status_code == 404
    assert PRIMARY in google.calendars and "school@group" in google.calendars


def test_older_connections_must_reconnect_to_manage(gclient, gsettings, google):
    from tests.fake_google import MANAGE
    google.granted.remove(MANAGE)
    connect(gclient)
    page = gclient.get("/portal/google").text
    assert "Reconnect" in page and 'action="/portal/google/calendars/new"' not in page
    primary_id = rows(gsettings, "SELECT id FROM google_calendar WHERE is_primary = 1")[0][0]
    assert gclient.get(f"/portal/google/calendars/{primary_id}").status_code == 404
    resp = gclient.post("/portal/google/calendars/new", data={"account_id": "1", "name": "Family"})
    assert resp.status_code == 400 and len(google.calendars) == 1

    resp = gclient.post("/portal/google/accounts/1/reconnect", follow_redirects=False)
    query = parse_qs(urlparse(resp.headers["location"]).query)
    assert query["login_hint"] == [PRIMARY] and "calendar.calendars" in query["scope"][0]
    google.granted.append(MANAGE)
    gclient.get("/portal/google/callback", params={"state": query["state"][0], "code": "good-code"})
    assert 'action="/portal/google/calendars/new"' in gclient.get("/portal/google").text


def test_google_refusing_shows_the_reason(gclient, gsettings, google):
    from tests.fake_google import MANAGE
    connect(gclient)
    google.granted.remove(MANAGE)  # permission taken back in the Google account since
    resp = gclient.post("/portal/google/calendars/new", data={"account_id": "1", "name": "Family"})
    assert resp.status_code == 400 and "Reconnect the account" in resp.text
    assert rows(gsettings, "SELECT count(*) FROM google_calendar") == [(1,)]


# ---------- One-tap Connect (built-in client, fixed return page) ----------

@pytest.mark.parametrize("base,ok", [
    ("http://localhost:8000", True), ("http://192.168.1.50:8000", True), ("http://192.168.1.50:8000", True),
    ("http://172.20.1.2:8000", True), ("https://family-pc.tail1234.ts.net", True), ("http://family-pc.local:8000", True),
    ("http://127.0.0.1:8000", True),
    ("https://evil.example.com", False), ("http://172.32.0.1", False), ("http://8.8.8.8", False),
    ("javascript:alert(1)", False), ("https://family-pc.tail1234.ts.net/elsewhere", False),
    ("http://192.168.1.50.evil.com", False), ("ftp://192.168.1.50", False),
])
def test_return_page_only_goes_home(base, ok):
    from app.google.client_setup import return_ok
    assert return_ok(base) is ok


def test_return_page_checks_the_same_things():
    from pathlib import Path
    page = (Path(__file__).resolve().parents[1] / "docs" / "oauth" / "index.html").read_text()
    for rule in ['"localhost"', "a === 10", "a === 192 && b === 168", "b >= 16 && b <= 31", r"/\.ts\.net$/",
                 r"/\.local$/", '"/portal/google/callback?"', "location.replace"]:
        assert rule in page, rule


@pytest.fixture
def one_tap(tmp_path, google, monkeypatch):
    from app import google_client
    monkeypatch.setattr(google_client, "CLIENT_ID", "builtin.apps.googleusercontent.com")
    monkeypatch.setattr(google_client, "CLIENT_SECRET", "builtin-secret")
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}", household_name="Testers",
                        timezone="America/New_York", google_sync_minutes=0)
    with TestClient(create_app(settings, google_transport=google.transport()),
                    base_url="http://192.168.1.50:8000") as c:
        c.post("/setup", data={"household_name": "Testers", "name": "Alex", "color": GREEN,
                               "passcode": "246810", "passcode_confirm": "246810"})
        yield c, settings


def test_one_tap_connect_goes_through_the_return_page(one_tap, google):
    import base64
    from app import google_client
    client, settings = one_tap
    assert settings.google_use_relay and settings.google_client_id == "builtin.apps.googleusercontent.com"

    page = client.get("/portal/google").text
    assert "Connect with Google" in page and "isn't verified yet" in page
    assert "redirect" not in page.lower() and ".env" not in page and "Set Up Google Sign-In" not in page

    resp = client.post("/portal/google/connect", data={"member_id": "1"}, follow_redirects=False)
    query = parse_qs(urlparse(resp.headers["location"]).query)
    assert query["redirect_uri"] == [google_client.RELAY_URL]
    assert query["client_id"] == ["builtin.apps.googleusercontent.com"] and query["code_challenge_method"] == ["S256"]
    nonce, where = query["state"][0].split(".", 1)
    assert len(nonce) > 20 and base64.urlsafe_b64decode(where + "==").decode() == "http://192.168.1.50:8000"

    # The return page forwards code and state here; the code is traded with the fixed address.
    assert client.get("/portal/google/callback", params={"state": query["state"][0], "code": "good-code"}).status_code == 200
    assert google.redirects == [google_client.RELAY_URL]
    assert rows(settings, "SELECT email FROM google_account") == [(PRIMARY,)]

    # A state with another address (or a made-up one) doesn't match the cookie.
    resp = client.post("/portal/google/connect", data={"member_id": "1"}, follow_redirects=False)
    nonce = parse_qs(urlparse(resp.headers["location"]).query)["state"][0].split(".")[0]
    forged = nonce + "." + base64.urlsafe_b64encode(b"http://192.168.1.51:8000").decode().rstrip("=")
    assert "expired or didn" in client.get("/portal/google/callback", params={"state": forged, "code": "good-code"}).text


def test_one_tap_refuses_addresses_the_return_page_wont_use(one_tap):
    client, _ = one_tap
    outside = TestClient(client.app, base_url="http://calendar.example.home")
    outside.post("/portal/unlock/1", data={"passcode": "246810"})
    resp = outside.post("/portal/google/connect", data={"member_id": "1"}, follow_redirects=False)
    assert resp.headers.get("location", "") in ("/portal/google?notice=relay_address", "")


def test_own_client_in_env_keeps_the_old_way(gclient):
    resp = gclient.post("/portal/google/connect", data={"member_id": "1"}, follow_redirects=False)
    assert parse_qs(urlparse(resp.headers["location"]).query)["redirect_uri"] == [
        "http://localhost:8000/portal/google/callback"]


# ---------- Who each calendar is for, and making one for a person ----------

def test_who_picker_sets_a_person_everyone_or_dont_show(gclient, gsettings, google):
    google.add_calendar("kids@group.calendar.google.com", "Kids", color="#ff0000")
    google.put_event("kids@group.calendar.google.com", summary="Field trip", **timed(SOON, "09:00", "12:00"))
    connect(gclient)
    gclient.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    cals = dict(rows(gsettings, "SELECT google_id, id FROM google_calendar"))
    primary_id, kids_id = cals[PRIMARY], cals["kids@group.calendar.google.com"]
    sam_id = rows(gsettings, "SELECT id FROM member WHERE name='Sam'")[0][0]

    page = gclient.get("/portal/google").text
    assert not re.search(f'name="show_{kids_id}" value="1"\\s+checked', page)  # not shown until picked
    assert re.search(f'name="show_{primary_id}" value="1"\\s+checked', page)
    assert f'name="who_{kids_id}" value="all"' in page and "data-whose-open" in page
    assert 'data-whose-pick="hide"' in page and "Don't Show" in page
    assert "who-chip" not in page  # no rows of person buttons any more

    resp = gclient.post("/portal/google/calendars", data={f"who_{primary_id}": "all", f"who_{kids_id}": str(sam_id)},
                        follow_redirects=False)
    assert resp.headers["location"] == "/portal/google?notice=saved"
    assert rows(gsettings, "SELECT enabled, member_id FROM google_calendar WHERE id = ?", kids_id) == [(1, sam_id)]
    sync(gclient)
    html = week_html(gclient)
    assert "Field trip" in html and f"--ev-color: {BLUE}" in html
    # New events made for Sam go to Sam's calendar.
    add_wall_event(gclient, title="Piano", member_ids=str(sam_id))
    sync(gclient)
    assert any(e["summary"] == "Piano" for e in google.live_events("kids@group.calendar.google.com"))

    gclient.post("/portal/google/calendars", data={f"who_{primary_id}": "all", f"who_{kids_id}": "hide"})
    assert rows(gsettings, "SELECT enabled FROM google_calendar WHERE id = ?", kids_id) == [(0,)]
    assert "Field trip" not in week_html(gclient)


def test_the_show_switch_takes_a_calendar_off_the_wall_and_keeps_whose(gclient, gsettings, google):
    google.add_calendar("kids@group.calendar.google.com", "Kids", color="#ff0000")
    connect(gclient)
    gclient.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    cals = dict(rows(gsettings, "SELECT google_id, id FROM google_calendar"))
    primary_id, kids_id = cals[PRIMARY], cals["kids@group.calendar.google.com"]
    sam_id = rows(gsettings, "SELECT id FROM member WHERE name='Sam'")[0][0]
    table = {"show_boxes": "1", f"who_{primary_id}": "all", f"show_{primary_id}": "1", f"who_{kids_id}": str(sam_id),
             "default_calendar": str(primary_id)}
    gclient.post("/portal/google/calendars", data={**table, f"show_{kids_id}": "1"})
    assert rows(gsettings, "SELECT enabled, member_id FROM google_calendar WHERE id = ?", kids_id) == [(1, sam_id)]
    gclient.post("/portal/google/calendars", data=table)  # switch off
    assert rows(gsettings, "SELECT enabled, member_id FROM google_calendar WHERE id = ?", kids_id) == [(0, sam_id)]
    page = gclient.get("/portal/google").text
    assert f'name="who_{kids_id}" value="{sam_id}"' in page and 'class="gcal-tr is-off"' in page
    gclient.post("/portal/google/calendars", data={**table, f"show_{kids_id}": "1", f"who_{kids_id}": "hide"})
    assert rows(gsettings, "SELECT enabled FROM google_calendar WHERE id = ?", kids_id) == [(0,)]  # Don't Show


def test_make_a_calendar_for_someone_without_one(gclient, gsettings, google):
    connect(gclient)
    gclient.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    sam_id = rows(gsettings, "SELECT id FROM member WHERE name='Sam'")[0][0]
    primary_id = rows(gsettings, "SELECT id FROM google_calendar WHERE google_id = ?", PRIMARY)[0][0]
    page = gclient.get("/portal/google").text
    assert "+ Make a Calendar for Sam" in page and f'formaction="/portal/google/calendars/for/{sam_id}"' in page

    resp = gclient.post(f"/portal/google/calendars/for/{sam_id}", data={f"who_{primary_id}": "all"},
                        follow_redirects=False)
    assert resp.headers["location"] == "/portal/google?notice=cal_made"
    made = [c for c in google.calendars.values() if c["summary"] == "Sam · Family Calendar"]
    assert len(made) == 1 and made[0].get("timeZone") in (None, "America/New_York")
    assert rows(gsettings, "SELECT enabled, writable, is_owner, member_id FROM google_calendar WHERE google_id = ?",
                made[0]["id"]) == [(1, 1, 1, sam_id)]
    assert "+ Make a Calendar for Sam" not in gclient.get("/portal/google").text
    add_wall_event(gclient, title="Swim", member_ids=str(sam_id))
    sync(gclient)
    assert any(e["summary"] == "Swim" for e in google.live_events(made[0]["id"]))
    assert made[0]["backgroundColor"] == BLUE  # Sam's color in the Google app too


def test_a_persons_calendar_takes_their_color_in_google(gclient, gsettings, google):
    google.add_calendar("kids@group.calendar.google.com", "Kids", color="#ff0000")
    connect(gclient)
    gclient.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    sam_id = rows(gsettings, "SELECT id FROM member WHERE name='Sam'")[0][0]
    cals = dict(rows(gsettings, "SELECT google_id, id FROM google_calendar"))
    kids = "kids@group.calendar.google.com"
    gclient.post("/portal/google/calendars", data={f"who_{cals[PRIMARY]}": "all", f"who_{cals[kids]}": str(sam_id)})
    assert google.calendars[kids]["backgroundColor"] == BLUE
    assert google.calendars[PRIMARY]["backgroundColor"] != BLUE  # Everyone's keeps its own
    sync(gclient)  # and the next sync doesn't undo it
    assert rows(gsettings, "SELECT color FROM google_calendar WHERE id = ?", cals[kids]) == [(BLUE,)]
    patches = [r for r in google.requests if r[0] == "PATCH" and "calendarList" in r[1]]
    gclient.post("/portal/google/calendars", data={f"who_{cals[PRIMARY]}": "all", f"who_{cals[kids]}": str(sam_id)})
    assert [r for r in google.requests if r[0] == "PATCH" and "calendarList" in r[1]] == patches  # already matches


def test_an_older_connection_keeps_its_colors(gclient, gsettings, google):
    google.add_calendar("kids@group.calendar.google.com", "Kids", color="#ff0000")
    from tests.fake_google import COLOR

    google.granted.remove(COLOR)
    connect(gclient)
    gclient.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    sam_id = rows(gsettings, "SELECT id FROM member WHERE name='Sam'")[0][0]
    cals = dict(rows(gsettings, "SELECT google_id, id FROM google_calendar"))
    kids = "kids@group.calendar.google.com"
    resp = gclient.post("/portal/google/calendars",
                        data={f"who_{cals[PRIMARY]}": "all", f"who_{cals[kids]}": str(sam_id)}, follow_redirects=False)
    assert resp.status_code == 303 and google.calendars[kids]["backgroundColor"] != BLUE
    assert not [r for r in google.requests if r[0] == "PATCH" and "calendarList" in r[1]]


def test_making_a_calendar_says_plainly_when_it_cant(gclient, gsettings, google):
    google.granted.remove("https://www.googleapis.com/auth/calendar.calendars")
    connect(gclient)
    gclient.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    sam_id = rows(gsettings, "SELECT id FROM member WHERE name='Sam'")[0][0]
    assert "+ Make a Calendar for" not in gclient.get("/portal/google").text  # can't, so no button
    resp = gclient.post(f"/portal/google/calendars/for/{sam_id}", data={})
    assert "reconnect your Google account" in resp.text
    assert gclient.post("/portal/google/calendars/for/999", data={}).status_code == 404
