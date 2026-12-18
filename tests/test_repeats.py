"""Repeating events, moving events between calendars, event pictures and copies."""

import sqlite3
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from app.models import Event
from app.repeats import build_rule, describe, form_choice, occurrences
from tests.test_events import add_event, db_rows, setup_family, week
from tests.test_google import PRIMARY, SOON, add_wall_event, connect, gclient, google, gsettings, rows, sync  # noqa: F401

TZ = ZoneInfo("America/New_York")


def titles_on(html: str, title: str) -> int:
    return html.count(f"{title}<")


# ---------- The rule ----------

def test_weekly_rule_keeps_the_clock_time_across_daylight_saving():
    rule = build_rule("weekly", ["MO", "WE"], "on", date(2027, 3, 31), None, date(2027, 3, 1), False, TZ)
    assert rule.startswith("FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20270401T0359")
    e = Event(title="Swim", all_day=False, rrule=rule, exdates="20270303T140000Z",
              starts_at=datetime(2027, 3, 1, 14, tzinfo=timezone.utc), ends_at=datetime(2027, 3, 1, 15, tzinfo=timezone.utc))
    times = [o.starts_at.astimezone(TZ) for o in occurrences(e, date(2027, 3, 1), date(2027, 4, 5), TZ)]
    assert [t.day for t in times] == [1, 8, 10, 15, 17, 22, 24, 29, 31]  # Mar 3 skipped
    assert {t.hour for t in times} == {9}  # 9 AM before and after the clocks change on Mar 14
    assert describe(rule, TZ) == "Every week on Mon, Wed · until Mar 31"
    assert form_choice(rule, TZ) == {"repeat": "weekly", "repeat_days": ["MO", "WE"], "ends": "on",
                                     "until": "2027-03-31", "count": ""}


def test_rules_the_form_cant_show_are_kept_as_custom():
    assert form_choice("FREQ=MONTHLY;BYDAY=2TU")["repeat"] == "custom"
    assert form_choice("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR")["repeat"] == "weekdays"
    assert build_rule("biweekly", [], "after", None, 6, date(2027, 3, 5), True, TZ) == "FREQ=WEEKLY;INTERVAL=2;BYDAY=FR;COUNT=6"


# ---------- On the wall ----------

def test_a_weekly_event_shows_every_week_and_asks_which_times_to_change(client, settings):
    setup_family(client)
    add_event(client, title="Piano", start_date="2027-03-01", start_time="16:00", end_time="17:00",
              repeat="weekly", repeat_days=["MO", "TH"], ends="never")
    [(rule,)] = db_rows(settings, "SELECT rrule FROM event")
    assert rule == "FREQ=WEEKLY;BYDAY=MO,TH"
    html = week(client, "2027-03-07")
    assert titles_on(html, "Piano") == 2 and "↻" in html
    assert titles_on(week(client, "2027-06-06"), "Piano") == 2  # months later, still there
    assert "/events/1?occ=20270308T210000Z" in html  # each time links to itself

    form = client.get("/events/1/edit?occ=20270308T210000Z").text
    assert 'value="2027-03-08"' in form and "data-repeating" in form and "Just This One" in form
    assert "Now: Every week on Mon, Thu." in form


def test_change_just_one_time_this_and_after_or_all(client, settings):
    setup_family(client)
    add_event(client, title="Piano", start_date="2027-03-01", start_time="16:00", end_time="17:00",
              repeat="weekly", repeat_days=["MO"], ends="never")
    edit = {"title": "Piano", "start_time": "16:00", "end_time": "17:00", "repeat": "weekly",
            "repeat_days": ["MO"], "ends": "never", "next": "/"}

    # Just this one: Mar 8 moves to 5 PM; the series skips Mar 8.
    client.post("/events/1", data={**edit, "occ": "20270308T210000Z", "scope": "one", "start_date": "2027-03-08",
                                   "start_time": "17:00", "end_time": "18:00"})
    assert db_rows(settings, "SELECT id, rrule, exdates FROM event ORDER BY id") == [
        (1, "FREQ=WEEKLY;BYDAY=MO", "20270308T210000Z"), (2, None, None)]
    html = week(client, "2027-03-07")
    assert titles_on(html, "Piano") == 1 and "5 PM" in html

    # This and all after, from Mar 22: the first series ends the day before; a new one starts.
    client.post("/events/1", data={**edit, "occ": "20270322T200000Z", "scope": "following", "title": "Piano Lesson",
                                   "start_date": "2027-03-22"})
    [(first_rule,), (_,), (new_rule,)] = db_rows(settings, "SELECT rrule FROM event ORDER BY id")
    assert first_rule == "FREQ=WEEKLY;BYDAY=MO;UNTIL=20270322T195959Z" and new_rule == "FREQ=WEEKLY;BYDAY=MO"
    assert "Piano<" in week(client, "2027-03-14") and "Piano Lesson" in week(client, "2027-03-21")
    assert "Piano<" not in week(client, "2027-03-21")

    # All of them, from a later time: the whole series moves by the same hour.
    client.post("/events/3", data={**edit, "occ": "20270329T200000Z", "scope": "all", "title": "Piano Lesson",
                                   "start_date": "2027-03-29", "start_time": "15:00", "end_time": "16:00"})
    [(starts,)] = db_rows(settings, "SELECT starts_at FROM event WHERE id = 3")
    assert starts.startswith("2027-03-22 19:00")


def test_delete_one_time_after_or_all(client, settings):
    setup_family(client)
    add_event(client, title="Swim", all_day="1", start_date="2027-03-01", end_date="2027-03-01",
              repeat="daily", ends="after", count="10")
    assert titles_on(week(client, "2027-02-28"), "Swim") == 6  # Mar 1–6 of 10
    client.post("/events/1/delete", data={"occ": "20270302", "scope": "one", "next": "/"})
    assert titles_on(week(client, "2027-02-28"), "Swim") == 5
    client.post("/events/1/delete", data={"occ": "20270305", "scope": "following", "next": "/"})
    assert titles_on(week(client, "2027-02-28"), "Swim") == 3
    assert titles_on(week(client, "2027-03-07"), "Swim") == 0
    client.post("/events/1/delete", data={"occ": "20270301", "scope": "all", "next": "/"})
    assert db_rows(settings, "SELECT count(*) FROM event") == [(0,)]


# ---------- Pictures ----------

def test_event_picture_is_picked_from_the_name_or_chosen(client, settings):
    setup_family(client)
    add_event(client, title="Soccer practice")
    add_event(client, title="Visit", icon="👵", start_date="2027-03-11")
    html = week(client, "2027-03-07")
    assert "⚽</span>Soccer practice" in html and "👵</span>Visit" in html
    form = client.get("/events/2/edit").text
    assert 'value="👵" data-words' in form and "checked" in form.split('value="👵"')[1][:60]


# ---------- Copies ----------

def test_copy_to_other_days_and_people(client, settings):
    setup_family(client)
    add_event(client, title="Dentist", start_date="2027-03-10", start_time="15:30", end_time="16:15", member_ids=["1"])
    page = client.get("/events/1/copy?next=/").text
    assert "Copy Event" in page and 'value="2027-03-10" disabled' in page
    client.post("/events/1/copy", data={"dates": ["2027-03-17", "2027-03-24"], "member_ids": ["2"], "next": "/"})
    copies = db_rows(settings, "SELECT title, starts_at, ends_at FROM event WHERE id > 1 ORDER BY id")
    assert [c[1][:16] for c in copies] == ["2027-03-17 19:30", "2027-03-24 19:30"]
    assert all(c[2][11:16] == "20:15" for c in copies)
    assert db_rows(settings, "SELECT event_id, member_id FROM event_member ORDER BY event_id") == [(1, 1), (2, 2), (3, 2)]


# ---------- Google ----------

def test_a_repeating_event_goes_to_google_as_one_series(gclient, gsettings, google):
    connect(gclient)
    cal_id = rows(gsettings, "SELECT id FROM google_calendar")[0][0]
    add_wall_event(gclient, calendar_id=str(cal_id), repeat="weekly", repeat_days=[], ends="after", count="5")
    sync(gclient)
    [remote] = google.live_events(PRIMARY)
    weekday = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"][SOON.weekday()]
    assert remote["recurrence"] == [f"RRULE:FREQ=WEEKLY;BYDAY={weekday};COUNT=5"]
    assert all(p["singleEvents"] == "false" for p in google.list_params)

    # Skipping one time here sends an EXDATE in the event's time zone.
    key = SOON.strftime("%Y%m%d") + "T200000Z"  # 3 PM New York (EST)
    if rows(gsettings, "SELECT starts_at FROM event")[0][0][11:13] == "19":
        key = SOON.strftime("%Y%m%d") + "T190000Z"  # EDT
    gclient.post("/events/1/delete", data={"occ": key, "scope": "one", "next": "/"})
    sync(gclient)
    [remote] = google.live_events(PRIMARY)
    assert remote["recurrence"][1] == f"EXDATE;TZID=America/New_York:{SOON.strftime('%Y%m%d')}T150000"


def test_repeating_events_from_google_with_changed_and_cancelled_times(gclient, gsettings, google):
    google.put_event(PRIMARY, id="rep", summary="Practice", recurrence=["RRULE:FREQ=DAILY;COUNT=5"],
                     start={"dateTime": "2027-03-01T17:00:00-05:00", "timeZone": "America/New_York"},
                     end={"dateTime": "2027-03-01T18:00:00-05:00", "timeZone": "America/New_York"})
    # Mar 2 moved to 6 PM, Mar 3 cancelled.
    google.put_event(PRIMARY, id="rep_20270302T220000Z", summary="Practice (late)", recurringEventId="rep",
                     originalStartTime={"dateTime": "2027-03-02T17:00:00-05:00"},
                     start={"dateTime": "2027-03-02T18:00:00-05:00"}, end={"dateTime": "2027-03-02T19:00:00-05:00"})
    google.put_event(PRIMARY, id="rep_20270303T220000Z", status="cancelled", recurringEventId="rep",
                     originalStartTime={"dateTime": "2027-03-03T17:00:00-05:00"})
    connect(gclient)
    sync(gclient)
    html = week(gclient, "2027-02-28")
    assert titles_on(html, "Practice") == 3 and "Practice (late)" in html  # Mar 1, 4, 5 + the moved one
    assert rows(gsettings, "SELECT count(*) FROM event WHERE rrule IS NOT NULL") == [(1,)]

    # Later the moved time is cancelled in Google too: it's gone, and stays skipped.
    google.cancel_event(PRIMARY, "rep_20270302T220000Z")
    sync(gclient)
    html = week(gclient, "2027-02-28")
    assert "Practice (late)" not in html and titles_on(html, "Practice") == 3


def test_old_copies_of_a_google_series_are_replaced_and_keep_who_its_for(gclient, gsettings, google):
    connect(gclient)
    sync(gclient)
    google.put_event(PRIMARY, id="rep", summary="Practice", recurrence=["RRULE:FREQ=WEEKLY;COUNT=3"],
                     start={"dateTime": "2027-03-01T17:00:00-05:00"}, end={"dateTime": "2027-03-01T18:00:00-05:00"})
    cal_id = rows(gsettings, "SELECT id FROM google_calendar")[0][0]
    # How the app used to store it: one row per time.
    with sqlite3.connect(gsettings.database_url.removeprefix("sqlite:///")) as conn:
        for day in ("01", "08", "15"):
            conn.execute("INSERT INTO event (household_id, title, all_day, starts_at, ends_at, created_at, updated_at,"
                         " calendar_id, google_event_id, needs_push, deleted, icon) VALUES (1, 'Practice', 0, ?, ?,"
                         " '2027-01-01', '2027-01-01', ?, ?, 0, 0, '')",
                         (f"2027-03-{day} 22:00:00", f"2027-03-{day} 23:00:00", cal_id, f"rep_202703{day}T220000Z"))
            conn.execute("INSERT INTO event_member (event_id, member_id) VALUES (last_insert_rowid(), 1)")
        conn.execute("UPDATE google_calendar SET sync_token = NULL")  # what the upgrade does
    sync(gclient)
    assert rows(gsettings, "SELECT google_event_id, rrule FROM event") == [("rep", "FREQ=WEEKLY;COUNT=3")]
    assert rows(gsettings, "SELECT member_id FROM event_member") == [(1,)]
    assert titles_on(week(gclient, "2027-03-07"), "Practice") == 1


def test_move_between_calendars_and_off_google(gclient, gsettings, google):
    google.add_calendar("fam@group.calendar.google.com", "Family")
    connect(gclient)
    with sqlite3.connect(gsettings.database_url.removeprefix("sqlite:///")) as conn:
        conn.execute("UPDATE google_calendar SET enabled = 1")
    [(parent_id,), (family_id,)] = rows(gsettings, "SELECT id FROM google_calendar ORDER BY name = 'Family'")
    add_wall_event(gclient, calendar_id=str(parent_id))
    sync(gclient)
    [remote] = google.live_events(PRIMARY)

    # To another calendar of the same account: Google moves it, so it keeps its id.
    form = gclient.get("/events/1/edit").text
    assert ">Family</span>" in form and "Pick another to move it there" in form
    data = {"title": "Dentist", "start_date": SOON.isoformat(), "start_time": "15:00", "end_time": "16:00", "next": "/"}
    gclient.post("/events/1", data={**data, "calendar_id": str(family_id)})
    sync(gclient)
    assert google.live_events(PRIMARY) == []
    [moved] = google.live_events("fam@group.calendar.google.com")
    assert moved["id"] == remote["id"]
    assert ("POST", f"www.googleapis.com/calendar/v3/calendars/{PRIMARY}/events/{remote['id']}/move") in google.requests
    assert rows(gsettings, "SELECT count(*), calendar_id FROM event") == [(1, family_id)]

    # Only on this wall: deleted from Google, kept here.
    gclient.post("/events/1", data={**data, "calendar_id": ""})
    sync(gclient)
    assert google.live_events("fam@group.calendar.google.com") == []
    assert rows(gsettings, "SELECT title, calendar_id, google_event_id FROM event") == [("Dentist", None, None)]

    # And back into Google.
    gclient.post("/events/1", data={**data, "calendar_id": str(parent_id)})
    sync(gclient)
    assert [e["summary"] for e in google.live_events(PRIMARY)] == ["Dentist"]


def test_copies_of_a_google_event_go_to_the_same_calendar(gclient, gsettings, google):
    connect(gclient)
    cal_id = rows(gsettings, "SELECT id FROM google_calendar")[0][0]
    add_wall_event(gclient, calendar_id=str(cal_id))
    later = date.fromordinal(SOON.toordinal() + 7).isoformat()
    gclient.post("/events/1/copy", data={"dates": [later], "member_ids": [], "next": "/"})
    sync(gclient)
    assert sorted(e["start"]["dateTime"][:10] for e in google.live_events(PRIMARY)) == [SOON.isoformat(), later]


# ---------- The event page ----------

def test_tapping_an_event_shows_it_with_edit_copy_and_delete(client, settings):
    setup_family(client)
    add_event(client, title="Soccer practice", start_date="2027-03-02", start_time="17:00", end_time="18:30",
              location="Riverside Park", notes="Bring cleats", member_ids=["2"],
              repeat="weekly", repeat_days=["TU", "FR"], ends="never")
    page = client.get("/events/1?occ=20270305T220000Z&next=/week").text
    assert "<h1 class=\"evv-title\" id=\"ev-title\">Soccer practice</h1>" in page
    assert "Fri Mar 5 · 5 PM – 6:30 PM" in page and "Every week on Tue, Fri" in page
    assert "maps/search/?api=1&amp;query=Riverside+Park" in page and "Bring cleats" in page
    assert "Sam" in page and "Only on This Wall" in page and "⚽" in page
    assert 'href="/events/1/edit?occ=20270305T220000Z&amp;next=%2Fweek"' in page
    assert 'href="/events/1/copy?occ=20270305T220000Z&amp;next=%2Fweek"' in page
    assert 'value="following"' in page and 'href="/week"' in page  # delete asks which times; close goes back
    form = client.get("/events/1/edit?occ=20270305T220000Z&next=/week").text
    assert 'name="title"' in form and 'href="/events/1?occ=20270305T220000Z&amp;next=%2Fweek"' in form
    # The week links to the page, not the form.
    assert 'href="/events/1?occ=' in week(client, "2027-03-07")

    add_event(client, title="Sam's birthday party", start_date="2027-03-06", all_day="1")
    party = client.get("/events/2").text
    assert "is-birthday" in party and "data-confetti" in party and "Everyone" in party
    assert client.get("/events/99").status_code == 404
