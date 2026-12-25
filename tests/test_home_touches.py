"""Birthdays, pictures, morning and bedtime routines, weather, and the friendlier chore rows."""

import sqlite3
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.birthdays import age_on, birthday_in, birthday_news, next_birthday
from app.chores import fmt_coin
from app.main import create_app
from app.models import Member
from app.weather import describe, tip

GREEN, BLUE, PINK = "#2f6f5e", "#2563eb", "#db2777"
CODE = "246810"
TZ = ZoneInfo("America/New_York")


def today() -> date:
    return datetime.now(TZ).date()


def rows(settings, sql):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql).fetchall()


def setup(client):
    client.post("/setup", data={"household_name": "T", "name": "Alex", "color": GREEN,
                                "passcode": CODE, "passcode_confirm": CODE})
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    client.post("/portal/members/new", data={"name": "Kim", "role": "kid", "color": PINK})


# ---------- Birthdays ----------

def person(birthday):
    return Member(id=1, name="Sam", color=BLUE, role="kid", birthday=birthday)


def test_birthday_maths():
    sam = person(date(2017, 12, 11))
    assert birthday_in(sam, 2026) == date(2026, 12, 11)
    assert age_on(sam, date(2026, 12, 11)) == 9
    leap = person(date(2016, 2, 29))
    assert birthday_in(leap, 2027) == date(2027, 2, 28)  # celebrated on the 28th in other years
    assert birthday_in(leap, 2028) == date(2028, 2, 29)
    soon = next_birthday([sam], date(2026, 12, 1))
    assert soon.days == 10
    assert next_birthday([sam], date(2026, 12, 11), within=400).when == date(2027, 12, 11)  # today's isn't "next"
    assert next_birthday([sam], date(2026, 10, 1)) is None  # more than 30 days away
    news = birthday_news([sam, person(None)], date(2026, 12, 11))
    assert [b["age"] for b in news["today"]] == [9]


def test_birthday_on_the_wall(client, settings):
    setup(client)
    t = today()
    client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "birthday": t.replace(year=t.year - 8).isoformat()})
    html = client.get("/").text
    assert "Happy birthday, Sam (8 today)!" in html
    assert "🎂 Happy birthday!" in html  # on Sam's tile
    html = client.get("/week").text
    assert "Sam&#39;s birthday" in html or "Sam's birthday" in html  # on today's square of the calendar
    assert "Happy birthday" in client.get("/chores").text


def test_birthday_coming_up(client, settings):
    setup(client)
    soon = date.fromordinal(today().toordinal() + 3)
    client.post("/portal/members/3", data={"name": "Kim", "color": PINK, "birthday": soon.replace(year=2018).isoformat()})
    if soon.month == 2 and soon.day == 29:
        pytest.skip("leap-day edge case covered above")
    html = client.get("/").text
    assert "Kim&#39;s birthday is in 3 days" in html or "Kim's birthday is in 3 days" in html
    assert "Happy birthday" not in html


def test_birthday_must_be_a_real_past_date(client, settings):
    setup(client)
    for bad in ["2999-01-01", "not a date", "1800-05-05"]:
        resp = client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "birthday": bad})
        assert resp.status_code == 400 and "Pick a date in the past" in resp.text
    assert rows(settings, "SELECT birthday FROM member WHERE id = 2") == [(None,)]
    client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "birthday": "2016-05-05"})
    client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "birthday": ""})  # cleared again
    assert rows(settings, "SELECT birthday FROM member WHERE id = 2") == [(None,)]


# ---------- Pictures ----------

def test_picking_a_picture(client, settings):
    setup(client)
    assert "🦊" in client.get("/portal/members/2").text
    client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "avatar": "🦊"})
    assert rows(settings, "SELECT avatar FROM member WHERE id = 2") == [("🦊",)]
    html = client.get("/week").text
    assert 'avatar sm pic" style="--member-color: #2563eb" aria-hidden="true">🦊' in html

    resp = client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "avatar": "<b>x</b>"})
    assert resp.status_code == 400 and "Pick a picture" in resp.text
    client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "avatar": ""})  # back to the initial
    assert rows(settings, "SELECT avatar FROM member WHERE id = 2") == [(None,)]
    assert client.post("/portal/members/new", data={"name": "Bo", "role": "kid", "color": BLUE, "avatar": "🐢"}).status_code == 200
    assert rows(settings, "SELECT avatar FROM member WHERE name = 'Bo'") == [("🐢",)]


# ---------- Routines ----------

def add_step(client, title, periods=("morning",), who=("2", "3")):
    return client.post("/portal/routines/new", data={"title": title, "periods": list(periods), "member_ids": list(who)},
                       follow_redirects=False)


def set_times(settings, morning_from, morning_until, bedtime_from):
    """Pin the routine times straight in the database, so tests don't depend on the clock
    (the form won't take "24:00" or an empty morning)."""
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        conn.execute("UPDATE household SET morning_from = ?, morning_until = ?, bedtime_from = ?",
                     (morning_from, morning_until, bedtime_from))


def all_day_morning(settings):
    set_times(settings, "00:00", "24:00", "24:00")  # morning every minute of the day


def all_day_bedtime(settings):
    set_times(settings, "00:00", "00:00", "00:00")  # no morning; bedtime every minute of the day


def test_routine_steps_show_and_tick(client, settings):
    setup(client)
    all_day_morning(settings)
    assert add_step(client, "Brush teeth").status_code == 303
    add_step(client, "Pack bag", who=("2",))
    add_step(client, "Pajamas", periods=("bedtime",))
    html = client.get("/chores").text
    assert "Morning · 0 of 2" in html and "Morning · 0 of 1" in html  # Sam has two steps, Kim one
    assert "Pajamas" not in html  # not bedtime yet

    client.post("/routines/1/toggle", data={"member_id": "3", "period": "morning", "next": "/chores"})
    assert rows(settings, "SELECT step_id, member_id, day, period FROM routine_check") == [(1, 3, today().isoformat(), "morning")]
    assert "all done!" in client.get("/chores").text  # Kim finished
    assert "Morning · 1 of 1" not in client.get("/people/3").text and "all done!" in client.get("/people/3").text

    client.post("/routines/1/toggle", data={"member_id": "3", "period": "morning", "next": "/chores"})  # untick
    assert rows(settings, "SELECT COUNT(*) FROM routine_check") == [(0,)]


def test_morning_shows_only_from_its_start_time(client, settings):
    from types import SimpleNamespace

    from app.routines import current_period

    h = SimpleNamespace(morning_from="05:00", morning_until="12:00", bedtime_from="17:00")
    at = lambda hhmm: current_period(h, datetime.fromisoformat(f"2026-12-12T{hhmm}"))  # noqa: E731
    assert [at(t) for t in ("00:30", "04:59", "05:00", "11:59", "12:00", "16:59", "17:00", "23:59")] == [
        None, None, "morning", "morning", None, None, "bedtime", "bedtime"]

    # On the wall: a morning step stays hidden until the morning starts.
    setup(client)
    add_step(client, "Pack bag", who=("2",))
    all_day_morning(settings)
    assert "Pack bag" in client.get("/chores").text
    set_times(settings, "24:00", "24:00", "24:00")  # a morning that starts after every time of day
    assert "Pack bag" not in client.get("/chores").text


def test_a_step_can_be_morning_and_bedtime(client, settings):
    setup(client)
    assert add_step(client, "Brush teeth", periods=("morning", "bedtime"), who=("2",)).status_code == 303
    assert rows(settings, "SELECT title, period FROM routine_step") == [("Brush teeth", "both")]
    page = client.get("/portal/routines").text
    assert page.count('data-step="1"') == 2 and "Bedtime too" in page and "Morning too" in page  # listed under both
    form = " ".join(client.get("/portal/routines/1").text.split())
    assert 'value="morning" checked' in form and 'value="bedtime" checked' in form

    # Ticked separately: brushing in the morning doesn't tick bedtime.
    all_day_morning(settings)
    client.post("/routines/1/toggle", data={"member_id": "2", "period": "morning"})
    assert "Morning · all done!" in client.get("/chores").text
    all_day_bedtime(settings)
    assert "Bedtime · 0 of 1" in client.get("/chores").text
    client.post("/routines/1/toggle", data={"member_id": "2", "period": "bedtime"})
    assert sorted(r[0] for r in rows(settings, "SELECT period FROM routine_check")) == ["bedtime", "morning"]

    # Back to just mornings.
    client.post("/portal/routines/1", data={"title": "Brush teeth", "periods": "morning", "member_ids": "2"})
    assert rows(settings, "SELECT period FROM routine_step") == [("morning",)]


def test_only_people_on_the_step_can_tick_it(client, settings):
    setup(client)
    add_step(client, "Pack bag", who=("2",))
    client.post("/routines/1/toggle", data={"member_id": "3", "period": "morning"})
    client.post("/routines/1/toggle", data={"member_id": "99", "period": "morning"})
    client.post("/routines/99/toggle", data={"member_id": "2", "period": "morning"})
    client.post("/routines/1/toggle", data={"member_id": "2", "period": "bedtime"})  # it's a morning step
    assert rows(settings, "SELECT COUNT(*) FROM routine_check") == [(0,)]


def test_routines_start_fresh_each_day(client, settings):
    setup(client)
    all_day_morning(settings)
    add_step(client, "Brush teeth", who=("2",))
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        conn.execute("INSERT INTO routine_check (step_id, member_id, day, period) VALUES (1, 2, '2020-01-01', 'morning')")
    assert "Morning · 0 of 1" in client.get("/chores").text


def test_parents_with_routines_get_a_column(client, settings):
    setup(client)
    all_day_morning(settings)
    assert "Alex" not in client.get("/chores").text.split("chore-board")[1]
    add_step(client, "Take vitamins", who=("1",))
    assert "Take vitamins" in client.get("/chores").text.split("chore-board")[1]


def test_routine_settings(client, settings):
    setup(client)
    resp = add_step(client, "", periods=(), who=())
    assert resp.status_code == 400 and "Enter the step" in resp.text and "Pick who" in resp.text
    assert "Pick morning, bedtime or both" in resp.text
    resp = client.post("/portal/routines/times", data={"morning_until": "18:00", "bedtime_from": "17:00"})
    assert resp.status_code == 400 and "after the morning ends" in resp.text
    resp = client.post("/portal/routines/times",
                       data={"morning_from": "09:00", "morning_until": "08:00", "bedtime_from": "17:00"})
    assert resp.status_code == 400 and "Morning has to end after it starts." in resp.text
    client.post("/portal/routines/times", data={"morning_from": "05:00", "morning_until": "12:00", "bedtime_from": "17:00"})
    assert rows(settings, "SELECT morning_from, morning_until, bedtime_from FROM household") == [("05:00", "12:00", "17:00")]
    assert 'name="morning_from" value="05:00"' in client.get("/portal/routines/settings/morning").text
    assert "Shows 5:00 AM to 12:00 PM" in client.get("/portal/routines").text

    add_step(client, "Brush teeth")
    client.post("/portal/routines/1", data={"title": "Brush teeth well", "periods": "bedtime", "member_ids": ["3"]})
    assert rows(settings, "SELECT title, period FROM routine_step") == [("Brush teeth well", "bedtime")]
    assert rows(settings, "SELECT member_id FROM routine_step_member") == [(3,)]
    client.post("/portal/routines/1/remove")
    assert rows(settings, "SELECT COUNT(*) FROM routine_step") == [(0,)]


def test_routine_pages_need_the_portal(client, settings):
    setup(client)
    client.post("/portal/lock")
    for url in ["/portal/routines", "/portal/weather"]:
        assert client.get(url, follow_redirects=False).headers["location"].startswith("/portal/unlock")
    assert add_step(client, "Sneaky").headers["location"].startswith("/portal/unlock")


# ---------- Weather ----------

class FakeWeather:
    def __init__(self):
        self.calls = []
        self.down = False

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.calls.append(request.url)
        if self.down:
            return httpx2.Response(503)
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx2.Response(200, json={"results": [
                {"name": "Springfield", "admin1": "Illinois", "country": "United States", "latitude": 39.8, "longitude": -89.65,
                 "timezone": "America/Chicago"},
                {"name": "Springfield", "admin1": "Missouri", "country": "United States", "latitude": 37.2, "longitude": -93.3},
            ]})
        return httpx2.Response(200, json={
            "current": {"temperature_2m": 33.6, "weather_code": 73, "is_day": 1},
            "daily": {"temperature_2m_max": [38.2], "temperature_2m_min": [27.0]},
        })


@pytest.fixture
def weather_client(settings):
    fake = FakeWeather()
    with TestClient(create_app(settings, weather_transport=httpx2.MockTransport(fake.handle))) as c:
        setup(c)
        yield c, fake


def test_weather_is_off_until_a_place_is_picked(weather_client):
    client, fake = weather_client
    assert client.get("/api/weather").json() == {"ok": False, "reason": "off"}
    assert fake.calls == []  # nothing is sent anywhere until a parent turns it on


def test_picking_a_place_and_showing_weather(weather_client, settings):
    client, fake = weather_client
    html = client.post("/portal/weather/search", data={"q": "Springfield"}).text
    assert "Springfield, Illinois, United States" in html and "Springfield, Missouri" in html
    client.post("/portal/weather", data={"place": "Springfield, Illinois, United States|39.8|-89.65", "units": "F"})
    assert rows(settings, "SELECT weather_place, weather_lat, weather_lon, weather_units FROM household") == [
        ("Springfield, Illinois, United States", 39.8, -89.65, "F")]

    w = client.get("/api/weather").json()
    assert w["ok"] and w["headline"] == "34° and snowy" and w["emoji"] == "❄️"
    assert w["detail"] == "Bundle up! Up to 38° today"
    forecast = [u for u in fake.calls if u.host == "api.open-meteo.com"]
    assert forecast[0].params["latitude"] == "39.8" and forecast[0].params["temperature_unit"] == "fahrenheit"

    client.get("/api/weather")
    assert len([u for u in fake.calls if u.host == "api.open-meteo.com"]) == 1  # kept for 30 minutes

    client.post("/portal/weather/off")
    assert client.get("/api/weather").json()["ok"] is False


def test_weather_service_down(weather_client):
    client, fake = weather_client
    client.post("/portal/weather", data={"place": "Somewhere|10|20", "units": "C"})
    fake.down = True
    assert client.get("/api/weather").json() == {"ok": False, "reason": "unavailable"}
    resp = client.post("/portal/weather/search", data={"q": "Springfield"})
    assert resp.status_code == 502 and "reach the weather service" in resp.text


def test_bad_places_are_refused(weather_client, settings):
    client, _ = weather_client
    for bad in ["Nowhere|200|0", "no numbers", "|10|10"]:
        assert client.post("/portal/weather", data={"place": bad}).status_code == 400
    assert rows(settings, "SELECT weather_place FROM household") == [(None,)]
    assert client.post("/portal/weather/search", data={"q": "x"}).status_code == 400


def test_weather_words():
    assert describe(0, True)[1:] == ("sunny", "☀️")
    assert describe(0, False)[1:] == ("clear", "🌙")
    assert describe(63, True)[1] == "rainy"
    assert tip("rain", 60, "F") == "Grab an umbrella!"
    assert tip("clear", 30, "F") == "Wear a warm coat!"
    assert tip("clear", -2, "C") == "Wear a warm coat!"
    assert tip("cloudy", 70, "F") == ""


# ---------- Chore rows ----------

def test_coins():
    assert [fmt_coin(c) for c in (50, 100, 150, 1000, 0)] == ["50¢", "$1", "$1.50", "$10", "$0"]


def test_chore_rows_show_coins_and_round_buttons(client, settings):
    setup(client)
    client.post("/portal/chores/new", data={"title": "Feed the dog", "reward": "0.50", "assignee_ids": "2", "schedule": "daily"})
    html = client.get("/chores").text
    assert '<span class="coin">50¢</span>' in html
    assert 'aria-label="Mark done: Feed the dog"' in html
    client.post("/chores/1/done")
    html = client.get("/chores").text
    assert "check-btn is-waiting" in html and "waiting for a parent" in html


def test_drawn_husky_picture(client, settings):
    setup(client)
    form = client.get("/portal/members/2").text
    assert 'value="img:husky"' in form and "Brown husky" in form
    client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "avatar": "img:husky"})
    assert rows(settings, "SELECT avatar FROM member WHERE id = 2") == [("img:husky",)]
    html = client.get("/week").text
    assert '<img class="avatar-img" src="/static/avatars/husky.svg' in html
    assert ">S<" not in html.split("member-chips")[1].split("</ul>")[0].replace(">Sam<", "")  # no initial for Sam
    assert client.get("/static/avatars/husky.svg").status_code == 200
    # Only pictures that exist can be picked.
    resp = client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "avatar": "img:../../secrets"})
    assert resp.status_code == 400


# ---------- Routine step pictures ----------

def test_a_picture_is_picked_from_the_step_name():
    from app.routines import suggest_icon
    assert suggest_icon("Brush teeth") == "🪥"
    assert suggest_icon("Put on PJs") == "🩳"
    assert suggest_icon("Make bed") == "🛏️"  # the longer match beats "bed"
    assert suggest_icon("Go to bed") == "🌙"
    assert suggest_icon("Bedtime story") == "📖"  # "bed" only matches the whole word
    assert suggest_icon("Practice violin") == ""


def test_steps_get_a_picture_and_show_it_on_the_wall(client, settings):
    setup(client)
    all_day_morning(settings)
    add_step(client, "Brush teeth")  # no picture sent: picked from the name
    client.post("/portal/routines/new", data={"title": "Pack bag", "periods": "morning", "member_ids": "2",
                                              "icon": "📖", "icon_auto": "0"})  # picked by hand
    client.post("/portal/routines/new", data={"title": "Floss", "periods": "morning", "member_ids": "2",
                                              "icon": "", "icon_auto": "0"})  # words only
    assert rows(settings, "SELECT title, icon FROM routine_step ORDER BY id") == [
        ("Brush teeth", "🪥"), ("Pack bag", "📖"), ("Floss", "")]

    html = " ".join(client.get("/chores").text.split())
    assert 'icon-pill" type="submit" aria-pressed="false" aria-label="Brush teeth" title="Brush teeth"><span aria-hidden="true">🪥</span>' in html
    assert "Floss</button>" in html and 'aria-label="Floss"' not in html  # no picture, so the words

    portal = client.get("/portal/routines").text
    assert 'class="step-icon" aria-hidden="true">🪥' in portal
    form = " ".join(client.get("/portal/routines/2").text.split())
    assert 'value="📖" data-words' in form and 'name="icon_auto" value="0"' in form
    assert 'value="📖" data-words="read|reading|book|story" checked' in form


def test_editing_a_step_keeps_or_changes_its_picture(client, settings):
    setup(client)
    add_step(client, "Brush teeth")
    client.post("/portal/routines/1", data={"title": "Brush teeth well", "periods": "morning", "member_ids": "2",
                                            "icon": "🪥", "icon_auto": "0"})
    assert rows(settings, "SELECT icon FROM routine_step") == [("🪥",)]
    client.post("/portal/routines/1", data={"title": "Brush teeth", "periods": "morning", "member_ids": "2",
                                            "icon": "🛁", "icon_auto": "0"})
    assert rows(settings, "SELECT icon FROM routine_step") == [("🛁",)]

    resp = client.post("/portal/routines/1", data={"title": "Brush teeth", "periods": "morning", "member_ids": "2",
                                                   "icon": "<b>", "icon_auto": "0"})
    assert resp.status_code == 400 and "Pick a picture from the list." in resp.text
    assert rows(settings, "SELECT icon FROM routine_step") == [("🛁",)]


FORECAST = {
    "current": {"time": "2026-12-13T09:15", "temperature_2m": 48.4, "weather_code": 3, "is_day": 1,
                "apparent_temperature": 41.2, "wind_speed_10m": 12.8},
    "hourly": {
        "time": [f"2026-12-13T{h:02d}:00" for h in range(24)],
        "temperature_2m": [40 + h * 0.5 for h in range(24)],
        "weather_code": [61] * 24,
        "precipitation_probability": [h * 3 for h in range(24)],
        "is_day": [1 if 8 <= h < 17 else 0 for h in range(24)],
    },
    "daily": {
        "time": [f"2026-12-{d}" for d in range(13, 20)],
        "temperature_2m_max": [52, 40, 36, 34, 38, 36, 36],
        "temperature_2m_min": [39, 33, 31, 30, 31, 32, 30],
        "weather_code": [3, 73, 73, 3, 73, 73, 0],
        "precipitation_probability_max": [19, 93, 90, 5, 23, 9, 0],
        "sunrise": ["2026-12-13T07:52"], "sunset": ["2026-12-13T16:59"],
    },
}


def test_the_forecast_behind_the_weather_circle(weather_client):
    client, fake = weather_client
    fake.handle = lambda request: httpx2.Response(200, json=FORECAST)
    client.app.state.weather.http = httpx2.Client(transport=httpx2.MockTransport(fake.handle))
    client.post("/portal/weather", data={"place": "Springfield, Illinois, United States|39.8|-89.65", "units": "F"})
    w = client.get("/api/weather").json()
    assert w["place"] == "Springfield" and w["temp"] == 48 and w["word"] == "cloudy"
    assert (w["feels"], w["wind"], w["wind_unit"]) == (41, 13, "mph")
    assert (w["sunrise"], w["sunset"]) == ("7:52 AM", "4:59 PM")
    # Twelve hours from now; "Now" shows the current reading, not the hour's
    assert len(w["hours"]) == 12
    assert w["hours"][0] == {"time": "Now", "emoji": "☁️", "temp": 48, "rain": 27}
    assert w["hours"][1]["time"] == "10 AM" and w["hours"][3]["time"] == "12 PM" and w["hours"][-1]["time"] == "8 PM"
    assert [d["name"] for d in w["days"]] == ["Today", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    assert w["days"][1] == {"name": "Mon", "emoji": "❄️", "word": "snowy", "high": 40, "low": 33, "rain": 93}


def test_a_short_forecast_still_shows_the_circle(weather_client):
    """If the service leaves out the hours and days, the circle still works; the view just has less."""
    client, _ = weather_client
    client.post("/portal/weather", data={"place": "Somewhere|10|20", "units": "C"})
    w = client.get("/api/weather").json()
    assert w["ok"] and w["temp"] == 34 and w["hours"] == [] and w["days"] == [] and w["wind_unit"] == "km/h"


def test_wall_shows_a_weather_circle_that_opens_the_forecast(weather_client):
    client, _ = weather_client
    for url in ["/", "/week"]:
        html = client.get(url).text
        assert '<button type="button" class="weather" id="weather"' in html
        assert 'aria-controls="weather-view"' in html
        assert 'id="weather-view" role="dialog" aria-modal="true"' in html and 'id="wx-close"' in html
