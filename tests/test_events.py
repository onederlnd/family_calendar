import sqlite3
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.agenda import fmt_time, parse_event_form, week_title

TZ = ZoneInfo("America/New_York")
GREEN, BLUE = "#2f6f5e", "#2563eb"


def add_event(client, **fields):
    data = {"title": "Soccer", "start_date": "2027-03-10", "start_time": "09:00",
            "end_date": "", "end_time": "", "next": "/"}
    data.update(fields)
    return client.post("/events/new", data=data, follow_redirects=False)


def db_rows(settings, sql):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql).fetchall()


def week(client, start):
    return client.get(f"/week?start={start}").text


def setup_family(client):
    client.post("/setup", data={"household_name": "Testers", "name": "Alex", "color": GREEN,
                                "passcode": "246810", "passcode_confirm": "246810"})
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    client.post("/portal/lock")


# ---------- Adding and showing events ----------

def test_add_timed_event_shows_on_its_day(client, settings):
    resp = add_event(client)
    assert resp.status_code == 303 and resp.headers["location"] == "/"

    # Stored in UTC: 9 AM in New York in March before DST is 14:00 UTC; default length 1 hour.
    [(starts, ends)] = db_rows(settings, "SELECT starts_at, ends_at FROM event")
    assert starts.startswith("2027-03-10 14:00") and ends.startswith("2027-03-10 15:00")

    html = week(client, "2027-03-08")
    assert "Soccer" in html and "9 AM" in html
    assert "Soccer" not in week(client, "2027-03-15")


def test_daylight_saving_is_handled(client, settings):
    add_event(client, start_date="2027-03-15", start_time="09:00")  # after clocks go forward on Mar 14
    [(starts,)] = db_rows(settings, "SELECT starts_at FROM event")
    assert starts.startswith("2027-03-15 13:00")
    assert "9 AM" in week(client, "2027-03-15")


def test_all_day_multi_day_event_shows_on_each_day(client, settings):
    add_event(client, title="Camping", all_day="1", start_date="2027-06-02", end_date="2027-06-04")
    [(s, e, all_day)] = db_rows(settings, "SELECT start_date, end_date, all_day FROM event")
    assert (s, e, all_day) == ("2027-06-02", "2027-06-05", 1)  # end stored exclusive

    html = week(client, "2027-06-01")
    assert html.count(">Camping<") == 3
    assert html.count("All day") == 3


def test_event_past_midnight_shows_on_both_days(client):
    add_event(client, title="Sleepover", start_date="2027-06-04", start_time="20:00",
              end_date="2027-06-05", end_time="10:00")
    html = week(client, "2027-06-01")
    assert html.count(">Sleepover<") == 2
    assert "8 PM" in html and "until 10 AM" in html


def test_events_sorted_all_day_first_then_by_time(client):
    add_event(client, title="Dentist", start_time="15:30")
    add_event(client, title="Breakfast", start_time="07:00")
    add_event(client, title="Holiday", all_day="1")
    day = client.get("/day/2027-03-10").text
    assert day.index("Holiday") < day.index("Breakfast") < day.index("Dentist")
    assert "3:30 PM – 4:30 PM" in day


def test_members_assigned_and_colored(client, settings):
    setup_family(client)
    sam_id = db_rows(settings, "SELECT id FROM member WHERE name='Sam'")[0][0]
    add_event(client, title="Piano", member_ids=[str(sam_id)])
    assert db_rows(settings, "SELECT member_id FROM event_member") == [(sam_id,)]
    html = week(client, "2027-03-08")
    assert f"--ev-color: {BLUE}" in html
    # Unknown member ids are ignored rather than crashing.
    resp = add_event(client, title="Mystery", member_ids=["999", "abc"])
    assert resp.status_code == 303


# ---------- Validation ----------

@pytest.mark.parametrize(
    "fields,message",
    [
        ({"title": "  "}, "Give the event a name."),
        ({"start_date": "nope"}, "Pick a start date."),
        ({"start_time": ""}, "Pick a start time"),
        ({"end_time": "08:00"}, "The end has to be after the start."),
        ({"all_day": "1", "end_date": "2027-03-09"}, "can&#39;t be before the start date"),
    ],
)
def test_bad_event_form(client, settings, fields, message):
    resp = add_event(client, **fields)
    assert resp.status_code == 400
    assert message in resp.text
    assert db_rows(settings, "SELECT count(*) FROM event") == [(0,)]


def test_form_keeps_what_was_typed_after_an_error(client):
    resp = add_event(client, title="Swim meet", location="Pool", end_time="08:00")
    assert 'value="Swim meet"' in resp.text and 'value="Pool"' in resp.text


# ---------- Edit and delete ----------

def test_edit_event(client, settings):
    add_event(client)
    event_id = db_rows(settings, "SELECT id FROM event")[0][0]
    form = client.get(f"/events/{event_id}/edit")
    assert 'value="Soccer"' in form.text and 'value="09:00"' in form.text

    client.post(f"/events/{event_id}", data={"title": "Soccer game", "start_date": "2027-03-11",
                                             "start_time": "10:00", "end_date": "2027-03-11", "end_time": "12:00"})
    html = week(client, "2027-03-08")
    assert "Soccer game" in html and "10 AM" in html


def test_edit_all_day_shows_inclusive_end_date(client, settings):
    add_event(client, title="Trip", all_day="1", start_date="2027-06-04", end_date="2027-06-06")
    event_id = db_rows(settings, "SELECT id FROM event")[0][0]
    assert 'value="2027-06-06"' in client.get(f"/events/{event_id}/edit").text


def test_delete_event(client, settings):
    add_event(client)
    event_id = db_rows(settings, "SELECT id FROM event")[0][0]
    resp = client.post(f"/events/{event_id}/delete", data={"next": "/day/2027-03-10"}, follow_redirects=False)
    assert resp.headers["location"] == "/day/2027-03-10"
    assert db_rows(settings, "SELECT count(*) FROM event") == [(0,)]
    assert client.get(f"/events/{event_id}").status_code == 404


def test_next_must_stay_on_this_site(client):
    for bad in ["https://evil.example", "//evil.example", "/\\evil.example"]:
        resp = add_event(client, next=bad)
        assert resp.headers["location"] == "/"


# ---------- Week navigation, day view, refresh ----------

def test_week_navigation_links(client):
    html = week(client, "2027-03-08")  # a Monday: its week starts the Sunday before
    assert "March 7 – 13" in html
    assert "/week?start=2027-02-28" in html and "/week?start=2027-03-14" in html
    days = html.split('class="day-name">')[1:]
    assert "Sunday" in days[0] and "Saturday" in days[6]


def test_bad_start_falls_back_to_today(client):
    assert client.get("/week?start=garbage").status_code == 200
    old = client.get("/?start=2027-03-08", follow_redirects=False)  # old week links still work
    assert old.headers["location"] == "/week?start=2027-03-08"


def test_day_view(client):
    add_event(client, location="Field 3")
    day = client.get("/day/2027-03-10")
    assert day.status_code == 200
    assert "Wednesday, March 10" in day.text and "Field 3" in day.text and "Everyone" in day.text
    assert "/day/2027-03-09" in day.text and "/day/2027-03-11" in day.text
    assert client.get("/day/not-a-date").status_code == 404


def test_version_goes_up_when_data_changes(client, settings):
    v0 = client.get("/api/version").json()["version"]
    add_event(client)
    v1 = client.get("/api/version").json()["version"]
    assert v1 == v0 + 1
    setup_family(client)
    assert client.get("/api/version").json()["version"] > v1


# ---------- Small helpers ----------

def test_fmt_time():
    assert fmt_time(datetime(2027, 1, 1, 0, 0)) == "12 AM"
    assert fmt_time(datetime(2027, 1, 1, 9, 30)) == "9:30 AM"
    assert fmt_time(datetime(2027, 1, 1, 12, 0)) == "12 PM"
    assert fmt_time(datetime(2027, 1, 1, 17, 5)) == "5:05 PM"


def test_week_title_across_months():
    assert week_title(date(2027, 3, 8)) == "March 8 – 14"
    assert week_title(date(2027, 12, 28)) == "Dec 28 – Jan 3"


def test_parse_form_converts_to_utc():
    values, errors, fields = parse_event_form(
        {"title": "X", "start_date": "2027-07-01", "start_time": "18:00", "end_date": "", "end_time": "19:30"}, TZ, []
    )
    assert not errors
    assert fields["starts_at"].astimezone(timezone.utc).hour == 22
    assert fields["ends_at"] - fields["starts_at"] == timedelta(minutes=90)


# ---------- Add Event and Copy Event as the pop-up ----------

def test_quick_add_pop_up_has_the_short_form(client):
    setup_family(client)
    html = client.get("/events/quick?day=2027-03-10&who=2&next=/").text
    assert "data-pop-sheet" in html and ">Add Event</h1>" in html
    for word in ("Day", "Time", "Who", "Repeats", "More Options", "Where", "Notes", "All Day"):
        assert word in html
    assert 'name="start_date" value="2027-03-10"' in html
    assert 'name="member_ids" value="2" checked' in html  # opened from Sam's page
    assert 'name="quick" value="1"' in html


def test_quick_add_saves_and_errors_stay_in_the_pop_up(client, settings):
    setup_family(client)
    bad = add_event(client, quick="1", title="")
    assert bad.status_code == 400 and "data-pop-sheet" in bad.text and "Give the event a name." in bad.text
    ok = add_event(client, quick="1", title="Piano", member_ids="2", repeat="weekly", repeat_days="WE", ends="never")
    assert ok.status_code == 303
    [(title, rule)] = db_rows(settings, "SELECT title, rrule FROM event")
    assert title == "Piano" and "WEEKLY" in rule


def test_quick_copy_makes_one_event_per_day_picked(client, settings):
    setup_family(client)
    add_event(client, title="Swim", start_time="16:00", end_time="17:00", member_ids="2")
    [(event_id,)] = db_rows(settings, "SELECT id FROM event")
    html = client.get(f"/events/quick?copy={event_id}&next=/").text
    assert ">Copy Event</h1>" in html and "Which Days?" in html
    assert 'value="Swim"' in html and 'name="copy_of"' in html
    assert 'value="2027-03-10" disabled' in html  # the event's own day

    none = client.post("/events/new", data={"copy_of": event_id, "quick": "1", "title": "Swim",
                                            "start_date": "2027-03-10", "start_time": "16:00",
                                            "end_time": "17:00", "next": "/"})
    assert none.status_code == 400 and "Tap the days it should happen." in none.text

    resp = client.post("/events/new", data={
        "copy_of": event_id, "quick": "1", "title": "Swim Lesson", "start_date": "2027-03-10",
        "start_time": "16:30", "end_time": "17:30", "dates": ["2027-03-12", "2027-03-17"],
        "member_ids": ["1", "2"], "next": "/"}, follow_redirects=False)
    assert resp.status_code == 303
    rows = db_rows(settings, "SELECT title, starts_at FROM event ORDER BY starts_at")
    assert [r[0] for r in rows] == ["Swim", "Swim Lesson", "Swim Lesson"]
    assert rows[1][1].startswith("2027-03-12 21:30")  # before the clocks change
    assert rows[2][1].startswith("2027-03-17 20:30")
    assert db_rows(settings, "SELECT COUNT(*) FROM event_member")[0][0] == 5


def test_add_and_copy_links_open_as_the_pop_up(client):
    js = client.get("/static/js/pop.js").text
    assert "/events/quick" in js and "QUICK_PAGE" in js and "FCEventForm" in js
    page = client.get("/static/js/page.js").text
    assert "window.FCEventForm = function (root)" in page and "Fewer Options" in page
