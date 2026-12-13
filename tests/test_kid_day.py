"""A kid's own page: their day as a path, Next up, their pet, jobs and the week ahead."""

import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.kid_day import Stop, _from_now, event_icon, pet_says
from tests.test_profiles import add_chore, add_event, family, rows, today  # noqa: F401 (fixture)

TZ = ZoneInfo("America/New_York")


def sql(settings, query, *args):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        conn.execute(query, args)


def test_countdown_words():
    now = datetime(2026, 12, 12, 13, 0, tzinfo=TZ)
    assert _from_now(now + timedelta(minutes=80), now) == "in 1 hr 20 min"
    assert _from_now(now + timedelta(hours=2), now) == "in 2 hr"
    assert _from_now(now + timedelta(minutes=5), now) == "in 5 min"
    assert _from_now(now, now) == "now"


def test_event_pictures():
    assert event_icon("Soccer practice") == "⚽" and event_icon("Dentist") == "🦷" and event_icon("Meeting") == "📅"


def test_pet_reacts_to_whats_left():
    assert pet_says([], "Biscuit") == "A free day! Want to play?"
    todo = Stop(kind="chore", title="Feed the dog", icon="", minutes=0)
    assert pet_says([todo], "Biscuit") == "1 thing left. You can do it!"
    todo.done = True
    assert pet_says([todo], "Biscuit") == "All done! Come play with me!"


def test_a_kid_with_nothing_on_gets_a_free_day(client, family):
    html = client.get(f"/people/{family['Sam']}").text
    assert "Hi Sam!" in html and "A free day!" in html and "kd-path" not in html
    assert "Coming up" in html and "× Everyone" in html.replace("&times;", "×")


def test_parents_keep_their_page(client, family):
    html = client.get(f"/people/{family['Alex']}").text
    assert "profile-board" in html and "kd-board" not in html and "Hi Alex!" not in html


def test_the_path_has_events_and_chores_and_they_tick(client, settings, family):
    add_event(client, "Soccer practice", who=[family["Sam"]])
    add_chore(client, "Feed the dog", family["Sam"])
    page = f"/people/{family['Sam']}"
    html = client.get(page).text
    assert "Soccer practice" in html and "⚽" in html and "Feed the dog" in html and "tap when done" in html
    assert "1 thing left today" in html

    (inst,) = rows(settings, "SELECT id FROM chore_instance")
    r = client.post(f"/chores/{inst[0]}/done", data={"member_id": family["Sam"], "next": page}, follow_redirects=False)
    assert r.headers["location"] == page
    html = client.get(page).text
    assert "kd-stop kind-chore is-done" in html and "1 thing left today" not in html


def test_week_ahead_shows_events_and_days_off(client, settings, family):
    add_event(client, "Piano lesson", who=[family["Sam"]], days_ahead=2)
    add_event(client, "Kim only", who=[family["Kim"]], days_ahead=2)
    html = client.get(f"/people/{family['Sam']}").text
    assert "Piano lesson" in html and "Kim only" not in html and "Tomorrow" in html


def test_routine_right_now_can_be_ticked_from_the_page(client, settings, family):
    sql(settings, "UPDATE household SET morning_from = '00:00', morning_until = '24:00', bedtime_from = '24:00'")
    client.post("/portal/routines/new", data={"title": "Brush teeth", "periods": ["morning"], "member_ids": [str(family["Sam"])]})
    page = f"/people/{family['Sam']}"
    html = client.get(page).text
    assert "Morning routine" in html and "is-now" in html and "Right now" in html and "Morning · 0 of 1" in html
    (step,) = rows(settings, "SELECT id FROM routine_step")
    client.post(f"/routines/{step[0]}/toggle", data={"member_id": family["Sam"], "period": "morning", "next": page})
    html = client.get(page).text
    assert "all done!" in html and "kd-stop kind-routine is-done" in html
