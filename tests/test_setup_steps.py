"""The setup wizard's skippable steps: Google, School and Backups."""

import sqlite3
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.fake_google import FakeGoogle
from tests.test_setup import BLUE, through_you

ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:1
DTSTART;VALUE=DATE:20270118
SUMMARY:No School - MLK Day
END:VEVENT
END:VCALENDAR
"""


def rows(settings, sql, *args):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql, args).fetchall()


@pytest.fixture
def google():
    g = FakeGoogle()
    g.add_calendar("kids@group.calendar.google.com", "Kids", color="#ff0000")
    return g


@pytest.fixture
def gsettings(tmp_path) -> Settings:
    return Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}", household_name="Testers",
                    timezone="America/New_York", google_client_id="client-id.apps.googleusercontent.com",
                    google_client_secret="client-secret", google_sync_minutes=0, google_use_relay=False)


@pytest.fixture
def wizard(gsettings, google):
    import httpx2

    def school(request):
        return httpx2.Response(200, text=ICS) if "good" in str(request.url) else httpx2.Response(404)

    with TestClient(create_app(gsettings, google_transport=google.transport(),
                               school_transport=httpx2.MockTransport(school))) as c:
        through_you(c)
        c.post("/setup/kids", data={"name": "Sam", "color": BLUE})
        yield c


def test_the_wizard_has_ten_steps_and_routines_lead_to_google(wizard):
    page = wizard.get("/setup/routines").text
    assert 'aria-label="Step 5 of 10"' in page
    resp = wizard.post("/setup/routines", data={}, follow_redirects=False)
    assert resp.headers["location"] == "/setup/google"
    for path, n in (("/setup/google", 6), ("/setup/school", 7), ("/setup/backups", 8), ("/setup/weather", 9)):
        assert f'aria-label="Step {n} of 10"' in wizard.get(path).text, path


def test_google_step_connects_and_comes_back_to_the_wizard(wizard, gsettings, google):
    page = wizard.get("/setup/google").text
    assert "Bring In Your Google Calendars" in page and "Connect Google" in page and "Skip for Now" in page
    assert 'href="/setup/school"' in page
    assert "One sign-in is all you need" in page and "One Google sign-in" in page  # not one per person

    resp = wizard.post("/portal/google/connect", data={"member_id": "1", "next": "/setup/google"}, follow_redirects=False)
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    back = wizard.get("/portal/google/callback", params={"state": state, "code": "good-code"}, follow_redirects=False)
    assert 'url=/setup/google?notice=connected' in back.text  # the wizard carries on at this step

    page = wizard.get("/setup/google?notice=connected").text
    assert "Kids" in page and "Everyone" in page and "Don&#39;t Show" in page or "Don't Show" in page
    assert "+ Make a Calendar for Sam" in page and "Add Another Google Account" in page
    cals = dict(rows(gsettings, "SELECT google_id, id FROM google_calendar"))
    sam = rows(gsettings, "SELECT id FROM member WHERE name='Sam'")[0][0]
    resp = wizard.post("/setup/google", data={f"who_{cals['parent@example.com']}": "1",
                                              f"who_{cals['kids@group.calendar.google.com']}": str(sam)},
                       follow_redirects=False)
    assert resp.headers["location"] == "/setup/school"
    assert rows(gsettings, "SELECT enabled, member_id FROM google_calendar WHERE id = ?",
                cals["kids@group.calendar.google.com"]) == [(1, sam)]

    resp = wizard.post(f"/portal/google/calendars/for/{sam}", data={"next": "/setup/google"}, follow_redirects=False)
    assert resp.headers["location"] == "/setup/google?notice=cal_made"


def test_a_return_page_can_only_be_one_of_ours(wizard):
    resp = wizard.post("/portal/google/connect", data={"member_id": "1", "next": "https://example.com/"},
                       follow_redirects=False)
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    back = wizard.get("/portal/google/callback", params={"state": state, "code": "good-code"})
    assert "url=/portal/google?notice=connected" in back.text


def test_school_step_saves_hours_kids_and_link(wizard, gsettings):
    page = wizard.get("/setup/school").text
    assert "Do the Kids Go to School?" in page and "No School / Skip" in page and 'href="/setup/backups"' in page
    resp = wizard.post("/setup/school", data={"day_from": "08:10", "day_until": "15:05", "member_ids": "2",
                                              "url": "https://school.example/good.ics"}, follow_redirects=False)
    assert resp.headers["location"] == "/setup/backups"
    assert rows(gsettings, "SELECT name, day_from, day_until, url FROM school_calendar") == [
        ("School", "08:10", "15:05", "https://school.example/good.ics")]
    assert rows(gsettings, "SELECT COUNT(*) FROM school_day_off") == [(1,)]
    # Back and Next again changes the same school.
    wizard.post("/setup/school", data={"day_from": "08:00", "day_until": "15:00", "member_ids": "2", "url": ""})
    assert rows(gsettings, "SELECT day_from, url FROM school_calendar") == [("08:00", "")]


def test_school_step_says_plainly_when_something_is_off(wizard, gsettings):
    resp = wizard.post("/setup/school", data={"day_from": "15:00", "day_until": "08:00", "member_ids": "2"})
    assert resp.status_code == 400 and "School has to end after it starts." in resp.text
    resp = wizard.post("/setup/school", data={"day_from": "", "day_until": "", "member_ids": "2",
                                              "url": "https://school.example/missing.ics"})
    assert resp.status_code == 400 and "that link didn" in resp.text


def test_backups_step_sets_the_three_switches(wizard, gsettings):
    page = wizard.get("/setup/backups").text
    assert "Keep Everything Safe" in page and "Nightly Backups" in page and "Copy to USB Stick" in page
    assert "Install Updates Overnight" in page and "Skip for Now" in page
    resp = wizard.post("/setup/backups", data={"nightly": "1", "overnight": "1"}, follow_redirects=False)
    assert resp.headers["location"] == "/setup/weather"
    assert rows(gsettings, "SELECT nightly_backups, backup_to_usb, auto_update FROM household") == [(1, 0, 1)]
    assert 'href="/setup/backups"' in wizard.get("/setup/weather").text  # Back from Weather


def test_nightly_backups_can_be_turned_off(wizard, gsettings):
    wizard.post("/portal/backups/nightly", data={})
    assert rows(gsettings, "SELECT nightly_backups FROM household") == [(0,)]
    assert "Nightly backups are off" in wizard.get("/portal/app").text


def test_setup_can_make_a_named_calendar(wizard, gsettings, google):
    resp = wizard.post("/portal/google/connect", data={"member_id": "1", "next": "/setup/google"}, follow_redirects=False)
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    wizard.get("/portal/google/callback", params={"state": state, "code": "good-code"})
    page = wizard.get("/setup/google").text
    assert 'name="new_name"' in page and 'formaction="/portal/google/calendars/make"' in page
    assert 'name="new_name"' not in wizard.get("/portal/google").text  # it has its own Add a Calendar card

    resp = wizard.post("/portal/google/calendars/make", data={"new_name": "  ", "next": "/setup/google"},
                       follow_redirects=False)
    assert resp.headers["location"] == "/setup/google?notice=name_needed"
    resp = wizard.post("/portal/google/calendars/make",
                       data={"new_name": "Soccer", "new_member_id": "1", "next": "/setup/google"}, follow_redirects=False)
    assert resp.headers["location"] == "/setup/google?notice=cal_made"
    made = [c for c in google.calendars.values() if c["summary"] == "Soccer"]
    assert len(made) == 1
    assert "Made a new calendar in Google." in wizard.get("/setup/google?notice=cal_made").text
