"""First-run setup: the big touch-friendly steps a new family walks through."""

import sqlite3

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_home_touches import FakeWeather

GREEN = "#2f6f5e"
BLUE = "#2563eb"


def rows(settings, sql):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql).fetchall()


def through_you(client, code="246810"):
    client.post("/setup/family", data={"household_name": "The Rivers"})
    client.post("/setup/you", data={"name": "Alex", "color": GREEN})
    return client.post("/setup", data={"wizard": "1", "name": "Alex", "color": GREEN,
                                       "passcode": code, "passcode_confirm": code}, follow_redirects=False)


def test_a_new_box_opens_on_the_welcome_step(client):
    resp = client.get("/")
    assert resp.url.path == "/setup"
    assert "Welcome to Family Calendar" in resp.text and 'href="/setup/family"' in resp.text


def test_the_wall_screen_is_remembered_on_the_way_to_setup(client):
    resp = client.get("/?kiosk=1", follow_redirects=False)
    assert resp.headers["location"] == "/setup" and "fc_device=wall" in resp.headers["set-cookie"]
    assert 'class="kiosk"' in client.get("/setup").text  # so the on-screen keyboard starts on


def test_family_name_is_needed(client, settings):
    assert client.post("/setup/family", data={"household_name": "  "}).status_code == 400
    resp = client.post("/setup/family", data={"household_name": "The Rivers"}, follow_redirects=False)
    assert resp.headers["location"] == "/setup/you"
    assert rows(settings, "SELECT name FROM household") == [("The Rivers",)]


def test_name_and_colour_then_the_keypad(client, settings):
    assert "Enter a name" in client.post("/setup/you", data={"name": "", "color": GREEN}).text
    page = client.post("/setup/you", data={"name": "Alex", "color": GREEN}).text
    assert "Pick a Passcode, Alex" in page and 'name="wizard" value="1"' in page and 'data-pin="go"' in page
    assert rows(settings, "SELECT COUNT(*) FROM member") == [(0,)]  # nothing saved before the passcode


def test_passcodes_must_match(client, settings):
    resp = client.post("/setup", data={"wizard": "1", "name": "Alex", "color": GREEN,
                                       "passcode": "246810", "passcode_confirm": "111111"})
    assert resp.status_code == 400 and "didn&#39;t match" in resp.text and "Pick a Passcode" in resp.text
    assert rows(settings, "SELECT COUNT(*) FROM member") == [(0,)]


def test_easy_to_guess_passcodes_are_refused(client, settings):
    from app.security import easy_to_guess

    for code in ("1111", "1234", "9876", "012345", "1212", "2580", "00000000"):
        assert easy_to_guess(code), code
    for code in ("246810", "1357", "8642", "4071", "9753"):
        assert not easy_to_guess(code), code
    resp = through_you(client, code="123456")
    assert resp.status_code == 400 and "too easy to guess" in resp.text
    assert rows(settings, "SELECT COUNT(*) FROM member") == [(0,)]


def test_the_parent_is_made_and_the_kids_step_is_next(client, settings):
    resp = through_you(client)
    assert resp.headers["location"] == "/setup/kids"
    assert rows(settings, "SELECT name, role FROM member") == [("Alex", "parent")]
    assert rows(settings, "SELECT setup_done FROM household") == [(0,)]
    assert "Now Add Your Kids" in client.get("/setup/kids").text
    # The first steps can't be run again by someone else.
    assert client.get("/setup/you").url.path == "/setup/kids"


def test_adding_and_removing_kids(client, settings):
    through_you(client)
    client.post("/setup/kids", data={"name": "Sam", "color": BLUE, "avatar": "🦊",
                                     "month": "3", "day": "14", "year": "2018"})
    client.post("/setup/kids", data={"name": "Kim", "color": GREEN, "avatar": ""})
    bad = client.post("/setup/kids", data={"name": "Jo", "color": BLUE, "month": "2", "day": "31", "year": "2019"})
    assert bad.status_code == 400 and "Pick a month, day and year" in bad.text
    assert rows(settings, "SELECT name, role, avatar, birthday FROM member WHERE role = 'kid' ORDER BY id") == [
        ("Sam", "kid", "🦊", "2018-03-14"), ("Kim", "kid", None, None)]
    page = client.get("/setup/kids").text
    assert "Anyone Else?" in page and "That's everyone" in page and "March 14" in page

    [(kim,)] = rows(settings, "SELECT id FROM member WHERE name = 'Kim'")
    client.post(f"/setup/kids/{kim}/remove")
    assert [r[0] for r in rows(settings, "SELECT name FROM member WHERE role = 'kid'")] == ["Sam"]


def test_a_new_kid_gets_a_color_nobody_has(client):
    through_you(client)  # Alex is green
    assert f'value="{GREEN}" checked' not in client.get("/setup/kids").text


def test_starter_routines_for_every_kid(client, settings):
    through_you(client)
    client.post("/setup/kids", data={"name": "Sam", "color": BLUE})
    client.post("/setup/kids", data={"name": "Kim", "color": GREEN})
    page = client.get("/setup/routines").text
    assert "Sam, Kim" in page and "Brush teeth" in page and "Pack backpack" in page

    form = {"steps": ["0", "4", "7"]}  # morning teeth, backpack (school days), bedtime teeth
    client.post("/setup/routines", data=form)
    client.post("/setup/routines", data=form)  # Back, then Next again: not doubled
    assert rows(settings, "SELECT title, period, icon, school_days_only FROM routine_step ORDER BY sort_order") == [
        ("Brush teeth", "morning", "🪥", 0), ("Pack backpack", "morning", "🎒", 1), ("Brush teeth", "bedtime", "🪥", 0)]
    assert rows(settings, "SELECT COUNT(*) FROM routine_step_member") == [(6,)]
    # Coming back shows what was picked.
    assert page.count("checked") > 0
    again = client.get("/setup/routines").text
    assert 'value="4" checked' in again and 'value="1" checked' not in again


def test_no_kids_skips_routines(client):
    through_you(client)
    assert client.get("/setup/routines", follow_redirects=False).headers["location"] == "/setup/google"


def test_finishing_locks_up_and_shows_the_wall(client, settings):
    through_you(client)
    client.post("/setup/kids", data={"name": "Sam", "color": BLUE})
    done = client.get("/setup/done").text
    assert "All set, The Rivers!" in done and "1 kid" in done
    resp = client.post("/setup/done", follow_redirects=False)
    assert resp.headers["location"] == "/"
    assert rows(settings, "SELECT setup_done FROM household") == [(1,)]
    wall = client.get("/")
    assert wall.url.path == "/" and "Sam" in wall.text
    assert client.get("/portal").url.path.startswith("/portal/unlock")  # the portal is locked again
    assert client.get("/setup", follow_redirects=False).headers["location"] == "/portal"


def test_setup_picks_up_where_it_stopped(client):
    through_you(client)
    client.post("/portal/lock")  # say the power went out
    assert client.get("/").url.path.startswith("/portal/unlock")  # wall -> setup -> needs the passcode
    resp = client.post("/portal/unlock/1", data={"passcode": "246810"}, follow_redirects=False)
    assert resp.headers["location"] == "/setup/kids"


def test_later_steps_need_the_parent(client):
    for path in ("/setup/kids", "/setup/routines", "/setup/google", "/setup/school", "/setup/backups",
                 "/setup/weather", "/setup/done"):
        assert client.get(path).url.path in ("/setup", "/portal/unlock")


@pytest.fixture
def weather_client(settings):
    fake = FakeWeather()
    with TestClient(create_app(settings, weather_transport=httpx2.MockTransport(fake.handle))) as c:
        through_you(c)
        yield c


def test_weather_step(weather_client, settings):
    client = weather_client
    assert "Skip" in client.get("/setup/weather").text
    page = client.post("/setup/weather/search", data={"q": "Springfield"}).text
    assert "Springfield, Illinois, United States" in page and "Use This Place" in page
    resp = client.post("/setup/weather", data={"place": "Springfield, Illinois, United States|39.8|-89.65",
                                               "units": "F"}, follow_redirects=False)
    assert resp.headers["location"] == "/setup/done"
    assert rows(settings, "SELECT weather_place, weather_lat FROM household") == [
        ("Springfield, Illinois, United States", 39.8)]
    assert client.post("/setup/weather", data={"place": "nonsense"}).status_code == 400


def test_setup_pages_bring_the_keyboard(client):
    page = client.get("/setup/family").text
    assert "js/osk.js" in page and 'id="osk-toggle"' in page and 'data-caps="words"' in page


def test_the_device_keyboard_is_never_held_back_by_the_page():
    """Only osk.js may set inputmode="none", and only once its keyboard proved it works, so a
    broken or missing keyboard leaves the device's own one usable."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "app"
    for page in (root / "templates").rglob("*.html"):
        text = page.read_text()
        assert 'inputmode="none"' not in text and not re.search(r"\sreadonly[\s>=]", text), page
    osk = (root / "static" / "js" / "osk.js").read_text()
    assert "working = selfTest()" in osk and "if (enabled && working) hold();" in osk
    assert "giveUp(field)" in osk and "[autofocus]" in osk
