"""Routines the family adds (After School and such), and the who-does-what grid on the Routines page."""
import sqlite3

from tests.test_home_touches import add_step, rows, set_times, setup


def add_routine(client, name="After School", **extra):
    data = {"name": name, "icon": "🎒", "start": "empty", "from_time": "15:00", "until_time": "17:00",
            "days": "every", "member_ids": ["2", "3"], **extra}
    return client.post("/portal/routines/add-routine", data=data, follow_redirects=False)


def all_day(settings):
    """Pin the added routine on for the whole day (the form won't take 24:00) and keep the built-ins off."""
    set_times(settings, "24:00", "24:00", "24:00")
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        conn.execute("UPDATE routine SET from_time = '00:00', until_time = '24:00'")


def test_add_a_routine_and_its_steps(client, settings):
    setup(client)
    resp = add_routine(client)
    assert resp.status_code == 303 and resp.headers["location"].endswith("#r1")
    assert rows(settings, "SELECT name, icon, from_time, until_time, days FROM routine") == [
        ("After School", "🎒", "15:00", "17:00", "every")]
    page = client.get("/portal/routines").text
    assert 'data-tab="After School"' in page and 'id="r1"' in page and "Shows 3:00 PM to 5:00 PM · Every day" in page
    assert 'data-tab="Add Routine"' in page and 'href="/portal/routines/new?routine=r1"' in page
    assert 'value="r1" checked' in client.get("/portal/routines/new?routine=r1").text  # the step form starts there

    assert add_step(client, "Homework", periods=("r1",), who=("2",)).status_code == 303
    assert rows(settings, "SELECT title, period FROM routine_step") == [("Homework", "r1")]
    # Morning and an added routine together isn't a thing: a step is in one, or Morning and Bedtime.
    bad = add_step(client, "Snack", periods=("morning", "r1"))
    assert bad.status_code == 400 and "in one routine" in bad.text


def test_routine_form_checks(client, settings):
    setup(client)
    for extra, msg in [({"name": ""}, "Give it a name"), ({"name": "Bedtime"}, "already here"),
                       ({"icon": "x"}, "Pick a picture"), ({"until_time": "14:00"}, "end after it starts"),
                       ({"days": "pick"}, "Pick at least one day")]:
        resp = add_routine(client, **extra)
        assert resp.status_code == 400 and msg in resp.text, extra
    assert add_routine(client, days="pick", picked_days=["0", "2", "9"]).status_code == 303
    assert rows(settings, "SELECT days FROM routine") == [("02",)]
    assert "Mon, Wed" in client.get("/portal/routines").text


def test_copy_morning_into_a_new_routine(client, settings):
    setup(client)
    add_step(client, "Brush teeth", periods=("morning", "bedtime"), who=("2", "3"))
    add_step(client, "Pack bag", who=("2",))
    add_step(client, "Pajamas", periods=("bedtime",))
    add_routine(client, "Saturday", start="morning", member_ids=["3"])
    got = rows(settings, "SELECT s.title, s.period, m.member_id FROM routine_step s JOIN routine_step_member m "
                         "ON m.step_id = s.id WHERE s.period = 'r1' ORDER BY s.id")
    assert got == [("Brush teeth", "r1", 3), ("Pack bag", "r1", 3)]  # only the kid picked


def test_added_routine_on_the_wall_kid_page_today_and_sitter(client, settings):
    setup(client)
    add_routine(client)
    add_step(client, "Homework", periods=("r1",), who=("2",))
    add_step(client, "Brush teeth")
    all_day(settings)
    chores = client.get("/chores").text
    assert "After School · 0 of 1" in chores and "Brush teeth" not in chores
    client.post("/routines/1/toggle", data={"member_id": "2", "period": "r1", "next": "/chores"})
    assert rows(settings, "SELECT period FROM routine_check") == [("r1",)]
    assert "After School · all done!" in client.get("/chores").text
    assert "After School" in client.get("/people/2").text
    assert "After School" in client.get("/").text  # the Today card
    from tests.test_sitter import add_sitter
    add_sitter(client)
    client.post("/portal/lock")
    client.post("/sitter/unlock/1", data={"passcode": "1357"})
    assert "Homework" in client.get("/sitter").text
    # Outside its hours it's gone.
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        conn.execute("UPDATE routine SET from_time = '24:00', until_time = '24:00'")
    assert "After School" not in client.get("/chores").text


def test_routine_days(client, settings):
    from datetime import date

    from app.models import Routine
    from app.routines import runs_on
    sat, mon, wed = date(2026, 12, 12), date(2026, 12, 14), date(2026, 12, 16)
    r = lambda days: Routine(name="x", from_time="00:00", until_time="01:00", days=days)  # noqa: E731
    assert [runs_on(r("every"), d) for d in (sat, mon)] == [True, True]
    assert [runs_on(r("weekends"), d) for d in (sat, mon)] == [True, False]
    assert [runs_on(r("school"), d) for d in (sat, mon)] == [False, True]
    assert [runs_on(r("02"), d) for d in (sat, mon, wed)] == [False, True, True]


def test_edit_and_remove_a_routine(client, settings):
    setup(client)
    add_routine(client)
    add_step(client, "Homework", periods=("r1",), who=("2",))
    form = client.get("/portal/routines/settings/r1").text
    assert 'value="After School"' in form and 'id="remove-routine"' in form and "data-confirm=" in form
    resp = client.post("/portal/routines/settings/r1", data={"name": "Homework Time", "icon": "📚", "from_time": "16:00",
                                                            "until_time": "18:00", "days": "school"},
                       follow_redirects=False)
    assert resp.status_code == 303
    assert rows(settings, "SELECT name, icon, from_time, days FROM routine") == [("Homework Time", "📚", "16:00", "school")]
    client.post("/routines/1/toggle", data={"member_id": "2", "period": "r1"})
    client.post("/portal/routines/settings/r1/remove")
    assert rows(settings, "SELECT COUNT(*) FROM routine") == [(0,)]
    assert rows(settings, "SELECT COUNT(*) FROM routine_step") == [(0,)]
    # Morning and Bedtime are built in: their page sets times and can't remove them.
    morning = client.get("/portal/routines/settings/morning").text
    assert 'name="morning_from"' in morning and "remove-routine" not in morning
    assert client.post("/portal/routines/settings/morning/remove").status_code == 404
    assert client.get("/portal/routines/settings/r99").status_code == 404


def test_grid_box_toggles_and_reorder(client, settings):
    setup(client)
    add_step(client, "Brush teeth", who=("2",))
    add_step(client, "Pack bag", who=("2",))
    page = client.get("/portal/routines").text
    assert 'action="/portal/routines/1/who"' in page and 'aria-pressed="false"' in page and 'aria-pressed="true"' in page
    resp = client.post("/portal/routines/1/who", data={"member_id": "3"}, headers={"Accept": "application/json"})
    assert resp.json() == {"on": True, "count": 2}
    assert sorted(rows(settings, "SELECT member_id FROM routine_step_member WHERE step_id = 1")) == [(2,), (3,)]
    assert client.post("/portal/routines/1/who", data={"member_id": "2"},
                       headers={"Accept": "application/json"}).json() == {"on": False, "count": 1}
    assert client.post("/portal/routines/1/who", data={"member_id": "99"}).status_code == 400
    # Without JavaScript it's a plain form that comes back to the page.
    resp = client.post("/portal/routines/1/who", data={"member_id": "2", "back": "morning"}, follow_redirects=False)
    assert resp.headers["location"] == "/portal/routines#morning"

    client.post("/portal/routines/order", data={"ids": "2,1"}, headers={"Accept": "application/json"})
    page = client.get("/portal/routines").text
    assert page.index('data-step="2"') < page.index('data-step="1"')
    client.post("/portal/lock")
    assert client.post("/portal/routines/1/who", data={"member_id": "2"},
                       follow_redirects=False).headers["location"].startswith("/portal/unlock")
