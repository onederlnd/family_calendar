"""Set up more: the optional extras after the first-run basics."""

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_setup import BLUE, GREEN, rows, through_you

ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:1
DTSTART;VALUE=DATE:20270115
DTEND;VALUE=DATE:20270116
SUMMARY:No School - Teacher Day
END:VEVENT
END:VCALENDAR
"""


@pytest.fixture
def family(settings):
    """The basics done (a parent and two kids), still unlocked, on the All set step."""
    transport = httpx2.MockTransport(lambda request: httpx2.Response(200, content=ICS))
    with TestClient(create_app(settings, school_transport=transport)) as c:
        through_you(c)
        c.post("/setup/kids", data={"name": "Sam", "color": BLUE})
        c.post("/setup/kids", data={"name": "Kim", "color": GREEN})
        yield c


def test_all_set_offers_more_or_the_wall(family, settings):
    page = family.get("/setup/done").text
    assert 'name="more" value="1"' in page and "Go to the wall" in page
    resp = family.post("/setup/done", data={"more": "1"}, follow_redirects=False)
    assert resp.headers["location"] == "/setup/more"
    assert rows(settings, "SELECT setup_done FROM household") == [(1,)]  # the basics count as done
    hub = family.get("/setup/more").text
    for name in ("School days off", "Two homes", "Starter chores", "Stars and pets", "Another parent"):
        assert name in hub
    assert "Go to the wall" in hub and 'aria-label="Done"' not in hub
    assert family.get("/").url.path == "/"  # the wall works while the extras are open


def test_go_to_the_wall_from_the_hub_locks_up(family):
    family.post("/setup/done", data={"more": "1"})
    resp = family.post("/setup/done", follow_redirects=False)
    assert resp.headers["location"] == "/"
    assert family.get("/setup/more").url.path.startswith("/portal/unlock")


def test_the_hub_needs_a_parent(client):
    assert client.get("/setup/more").url.path in ("/setup", "/portal/unlock")


def test_parents_menu_links_to_the_hub(family):
    family.post("/setup/done", data={"more": "1"})
    assert 'href="/setup/more"' in family.get("/portal").text


def test_school_days_off(family, settings):
    family.post("/setup/done", data={"more": "1"})
    bad = family.post("/setup/more/school", data={"name": "", "url": "nope"})
    assert bad.status_code == 400 and "Name the school" in bad.text
    resp = family.post("/setup/more/school", data={"name": "Maple", "url": "https://school.test/cal.ics",
                                                   "member_ids": ["2"]}, follow_redirects=False)
    assert resp.headers["location"] == "/setup/more"
    assert rows(settings, "SELECT name FROM school_calendar") == [("Maple",)]
    assert rows(settings, "SELECT COUNT(*) FROM school_day_off") == [(1,)]
    assert 'aria-label="Done"' in family.get("/setup/more").text


def test_two_homes(family, settings):
    family.post("/setup/done", data={"more": "1"})
    bad = family.post("/setup/more/homes", data={"home1": "", "pattern": "week", "next_switch": "x",
                                                 "handoff": "17:00"})
    assert bad.status_code == 400 and "Pick who switches homes" in bad.text and "Pick a date" in bad.text
    resp = family.post("/setup/more/homes", data={
        "member_ids": ["2", "3"], "home1": "Mom's", "home2": "Dad's", "pattern": "week",
        "next_switch": "2027-01-08", "handoff": "17:30"}, follow_redirects=False)
    assert resp.headers["location"] == "/setup/more"
    # Week on, week off: the pattern starts a week before the first switch.
    assert rows(settings, "SELECT member_id, enabled, home1, home2, pattern, start, handoff FROM home_plan ORDER BY member_id") == [
        (2, 1, "Mom's", "Dad's", "week", "2027-01-01", "17:30"),
        (3, 1, "Mom's", "Dad's", "week", "2027-01-01", "17:30"),
    ]


def test_starter_chores(family, settings):
    family.post("/setup/done", data={"more": "1"})
    page = family.get("/setup/more/chores").text
    assert "Set the table" in page and "Stars only" in page
    family.post("/setup/more/chores", data={"chores": ["0", "3"], "pay": "0.50"})
    assert rows(settings, "SELECT title, reward_cents, stars, schedule FROM chore ORDER BY id") == [
        ("Set the table", 50, 1, "daily"), ("Tidy your room", 50, 1, "daily")]
    assert rows(settings, "SELECT COUNT(*) FROM chore_member") == [(4,)]  # both kids, each their own copy
    family.post("/setup/more/chores", data={"chores": ["0"]})  # no duplicates
    assert rows(settings, "SELECT COUNT(*) FROM chore") == [(2,)]
    assert "already added" in family.get("/setup/more/chores").text


def test_stars_and_pets(family, settings):
    family.post("/setup/done", data={"more": "1"})
    bad = family.post("/setup/more/stars", data={"stars_on": "1", "jar_goal": "7", "jar_reward": ""})
    assert bad.status_code == 400 and "Pick how many stars" in bad.text
    family.post("/setup/more/stars", data={"stars_on": "1", "jar_goal": "200", "jar_reward": "Pizza night",
                                           "kid_ids": ["2"]})
    assert rows(settings, "SELECT stars_on, jar_goal, jar_reward, setup_extras FROM household") == [
        (1, 200, "Pizza night", "stars")]
    assert rows(settings, "SELECT name, show_chores FROM member WHERE role = 'kid' ORDER BY id") == [
        ("Sam", 1), ("Kim", 0)]
    family.post("/setup/more/stars", data={"stars_on": "0"})
    assert rows(settings, "SELECT stars_on FROM household") == [(0,)]


def test_another_parent(family, settings):
    family.post("/setup/done", data={"more": "1"})
    page = family.post("/setup/more/parent", data={"name": "Jordan", "color": BLUE}).text
    assert "Pick a passcode, Jordan" in page and 'action="/setup/more/parent/save"' in page
    assert 'name="wizard"' not in page
    bad = family.post("/setup/more/parent/save", data={"name": "Jordan", "color": BLUE,
                                                       "passcode": "1357", "passcode_confirm": "1111"})
    assert bad.status_code == 400
    family.post("/setup/more/parent/save", data={"name": "Jordan", "color": BLUE,
                                                 "passcode": "1357", "passcode_confirm": "1357"})
    assert rows(settings, "SELECT name FROM member WHERE role = 'parent' ORDER BY id") == [("Alex",), ("Jordan",)]
    # Jordan can open the Parents menu with their own passcode.
    family.post("/portal/lock")
    resp = family.post("/portal/unlock/4", data={"passcode": "1357"}, follow_redirects=False)
    assert resp.headers["location"] == "/portal"
