import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.agenda import is_for, is_for_everyone
from app.models import Event, GoogleCalendar, Member

GREEN, BLUE, PURPLE = "#2f6f5e", "#2563eb", "#7c3aed"
CODE = "246810"


def rows(settings, sql, *args):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql, args).fetchall()


def today():
    return datetime.now(ZoneInfo("America/New_York")).date()


@pytest.fixture
def family(client, settings):
    """Parent Alex (portal unlocked), kids Sam and Kim."""
    client.post("/setup", data={"household_name": "Testers", "name": "Alex", "color": GREEN,
                                "passcode": CODE, "passcode_confirm": CODE})
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    client.post("/portal/members/new", data={"name": "Kim", "role": "kid", "color": PURPLE})
    return dict(rows(settings, "SELECT name, id FROM member"))


def add_event(client, title, who=(), days_ahead=0):
    d = (today() + timedelta(days=days_ahead)).isoformat()
    client.post("/events/new", data={"title": title, "start_date": d, "start_time": "15:00", "end_date": "",
                                     "end_time": "", "member_ids": [str(i) for i in who], "next": "/"})


def add_chore(client, title, assignee="", reward="1"):
    client.post("/portal/chores/new", data={"title": title, "reward": reward, "assignee_ids": str(assignee),
                                            "schedule": "daily"})


def test_names_on_the_wall_open_profiles(client, family):
    html = client.get("/week").text
    for name, mid in family.items():
        assert f'href="/people/{mid}"' in html and f'aria-label="{name}"' in html
    chores = client.get("/chores").text
    assert f'<a class="chore-col-head" href="/people/{family["Sam"]}"' in chores


def test_profile_shows_only_their_events_plus_family_ones(client, family):
    add_event(client, "Sam soccer", who=[family["Sam"]])
    add_event(client, "Kim piano", who=[family["Kim"]])
    add_event(client, "Sam and Kim dentist", who=[family["Sam"], family["Kim"]], days_ahead=1)
    add_event(client, "Grandma visiting", days_ahead=3)
    add_event(client, "Far away", who=[family["Sam"]], days_ahead=30)

    html = client.get(f"/people/{family['Sam']}").text
    assert "Sam soccer" in html and "Sam and Kim dentist" in html and "Grandma visiting" in html
    assert "Kim piano" not in html
    assert "Far away" not in html  # beyond two weeks
    assert "Tomorrow" in html and "3 PM" in html
    # a parent's page keeps the agenda, with family events marked
    add_event(client, "Alex dinner", who=[family["Alex"]])
    html = client.get(f"/people/{family['Alex']}").text
    assert "Alex dinner" in html and "Grandma visiting" in html and "Family</span>" in html and "Sam soccer" not in html


def test_google_calendar_belonging_to_someone_counts_as_theirs():
    alex, sam = Member(id=1, name="Alex"), Member(id=2, name="Sam")
    on_alex_cal = Event(title="Work trip", members=[], calendar=GoogleCalendar(member_id=1))
    on_shared_cal = Event(title="Holiday", members=[], calendar=GoogleCalendar(member_id=None))
    tagged = Event(title="Recital", members=[sam], calendar=GoogleCalendar(member_id=1))
    assert is_for(on_alex_cal, alex) and not is_for(on_alex_cal, sam) and not is_for_everyone(on_alex_cal)
    assert is_for_everyone(on_shared_cal) and not is_for(on_shared_cal, alex)
    assert is_for(tagged, sam) and not is_for(tagged, alex)  # naming people beats whose calendar


def test_profile_shows_their_chores_and_money(client, settings, family):
    add_chore(client, "Feed the dog", family["Sam"])
    add_chore(client, "Unload dishwasher", family["Kim"])
    add_chore(client, "Rake leaves", reward="5")
    client.post(f"/portal/money/{family['Sam']}/record", data={"kind": "bonus", "amount": "3"})
    client.post(f"/portal/money/{family['Sam']}/goal", data={"name": "New bike", "target": "100"})

    html = client.get(f"/people/{family['Sam']}").text
    assert "Feed the dog" in html and "Unload dishwasher" not in html
    assert "Rake leaves" in html and "I did it" in html
    assert "$3.00" not in html  # a stars-only kid doesn't see money
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        conn.execute("UPDATE member SET rewards = 'both' WHERE id = ?", (family["Sam"],))
    html = client.get(f"/people/{family['Sam']}").text
    assert "$3.00 saved" in html and "New bike" in html and "width: 3%" in html


def test_doing_chores_from_a_profile_returns_to_it(client, settings, family):
    add_chore(client, "Feed the dog", family["Sam"])
    add_chore(client, "Rake leaves", reward="5")
    page = f"/people/{family['Sam']}"
    client.get(page)
    ids = dict(rows(settings, "SELECT c.title, ci.id FROM chore_instance ci JOIN chore c ON c.id = ci.chore_id"))

    resp = client.post(f"/chores/{ids['Feed the dog']}/done", data={"next": page}, follow_redirects=False)
    assert resp.headers["location"] == page
    resp = client.post(f"/chores/{ids['Rake leaves']}/done", data={"member_id": family["Sam"], "next": page},
                       follow_redirects=False)
    assert resp.headers["location"] == page
    assert rows(settings, "SELECT done_by_id FROM chore_instance ORDER BY id") == [(family["Sam"],), (family["Sam"],)]
    resp = client.post(f"/chores/{ids['Feed the dog']}/undo", data={"next": page}, follow_redirects=False)
    assert resp.headers["location"] == page


def test_chore_buttons_never_send_you_off_site(client, settings, family):
    add_chore(client, "Feed the dog", family["Sam"])
    client.get("/chores")
    (inst,) = rows(settings, "SELECT id FROM chore_instance")[0]
    for bad in ["//evil.example", "https://evil.example", "/\\evil.example"]:
        resp = client.post(f"/chores/{inst}/undo", data={"next": bad}, follow_redirects=False)
        assert resp.headers["location"] == "/chores"


def test_parent_profile(client, settings, family):
    add_chore(client, "Feed the dog", family["Sam"])
    html = client.get(f"/people/{family['Alex']}").text
    assert "Alex" in html and "Today's chores" not in html and "Up for grabs" not in html
    assert "$0.00" not in html  # no money section for a parent with nothing earned
    client.get("/chores")
    (inst,) = rows(settings, "SELECT id FROM chore_instance")[0]
    client.post(f"/chores/{inst}/done")
    assert "1 chore waiting for approval" in client.get(f"/people/{family['Alex']}").text


def test_add_event_from_a_profile_preselects_the_person(client, family):
    html = client.get(f"/events/new?who={family['Kim']}&next=/people/{family['Kim']}").text
    assert f'value="{family["Kim"]}" checked' in html or f'value="{family["Kim"]}"  checked' in html
    assert f'value="{family["Sam"]}" checked' not in html
    assert client.get("/events/new?who=999").status_code == 200  # unknown person: just a blank form


def test_unknown_or_removed_member_is_404(client, settings, family):
    assert client.get("/people/999").status_code == 404
    client.post(f"/portal/members/{family['Kim']}/remove")
    assert client.get(f"/people/{family['Kim']}").status_code == 404


def test_current_person_is_highlighted_and_tapping_again_goes_back(client, family):
    html = client.get(f"/people/{family['Sam']}").text
    assert 'class="member-chip is-current" href="/"' in html
    assert f'href="/people/{family["Kim"]}"' in html


def test_parent_with_nothing_to_do_gets_one_column(client, family):
    html = client.get(f"/people/{family['Alex']}").text
    assert 'class="profile-board single"' in html
    assert "kd-board" in client.get(f"/people/{family['Sam']}").text  # kids get their own day page
