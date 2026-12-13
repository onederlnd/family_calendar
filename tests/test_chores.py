import re
import sqlite3
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.chores import fmt_money, is_due, parse_money, schedule_text
from app.models import Chore

GREEN, BLUE, PURPLE = "#2f6f5e", "#2563eb", "#7c3aed"
CODE = "246810"


def rows(settings, sql, *args):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql, args).fetchall()


def today():
    return datetime.now(ZoneInfo("America/New_York")).date()


@pytest.fixture
def family(client, settings):
    """Parent Alex (unlocked), kids Sam and Kim. Returns their member ids."""
    client.post("/setup", data={"household_name": "Testers", "name": "Alex", "color": GREEN,
                                "passcode": CODE, "passcode_confirm": CODE})
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    client.post("/portal/members/new", data={"name": "Kim", "role": "kid", "color": PURPLE})
    return dict(rows(settings, "SELECT name, id FROM member"))


def add_chore(client, **fields):
    data = {"title": "Feed the dog", "reward": "1.50", "assignee_ids": "", "schedule": "daily"}
    data.update(fields)
    return client.post("/portal/chores/new", data=data, follow_redirects=False)


def instance_ids(settings, title):
    return [r[0] for r in rows(settings, "SELECT ci.id FROM chore_instance ci JOIN chore c ON c.id = ci.chore_id WHERE c.title = ?", title)]


def balance(settings, member_id):
    return rows(settings, "SELECT COALESCE(SUM(amount_cents), 0) FROM ledger_entry WHERE member_id = ?", member_id)[0][0]


def unlock(client, parent_id):
    client.post(f"/portal/unlock/{parent_id}", data={"passcode": CODE})


# ---------- Money helpers ----------

@pytest.mark.parametrize("text,cents", [("2.50", 250), ("$2.5", 250), ("2", 200), (" 1,000 ", 100000), ("0.05", 5)])
def test_parse_money(text, cents):
    assert parse_money(text) == cents


@pytest.mark.parametrize("text", ["", "abc", "-1", "0", "1.005", "1000.01", "nan", "inf"])
def test_parse_money_rejects(text):
    with pytest.raises(ValueError):
        parse_money(text)


def test_parse_money_allows_zero_when_asked():
    assert parse_money("0", allow_zero=True) == 0


def test_fmt_money():
    assert fmt_money(0) == "$0.00"
    assert fmt_money(5) == "$0.05"
    assert fmt_money(123456) == "$1,234.56"
    assert fmt_money(-250) == "-$2.50"


# ---------- Schedules ----------

def test_schedules():
    mon, tue, sat = date(2027, 3, 8), date(2027, 3, 9), date(2027, 3, 13)
    weekly = Chore(title="Trash", schedule="weekly", weekdays="05", active=True)
    assert is_due(weekly, mon) and is_due(weekly, sat) and not is_due(weekly, tue)
    assert schedule_text(weekly) == "Every Mon, Sat"
    assert schedule_text(Chore(schedule="weekly", weekdays="01234")) == "Weekdays"
    once = Chore(title="Wash car", schedule="once", due_date=tue, active=True)
    assert is_due(once, tue) and not is_due(once, mon)
    assert is_due(Chore(schedule="daily", active=True), sat)
    assert not is_due(Chore(schedule="daily", active=False), sat)


# ---------- Portal: managing chores ----------

def test_chore_pages_need_the_portal_unlocked(client, settings, family):
    client.post("/portal/lock")
    for url in ["/portal/chores", "/portal/chores/new", "/portal/money", f"/portal/money/{family['Sam']}"]:
        assert client.get(url).url.path.startswith("/portal/unlock"), url
    assert add_chore(client).headers["location"].startswith("/portal/unlock")
    resp = client.post("/portal/approvals/approve-all", follow_redirects=False)
    assert resp.headers["location"].startswith("/portal/unlock")
    assert rows(settings, "SELECT COUNT(*) FROM chore") == [(0,)]


def test_add_chore_and_it_shows_on_the_wall(client, settings, family):
    resp = add_chore(client, assignee_ids=str(family["Sam"]))
    assert resp.headers["location"] == "/portal/chores?notice=chore_added"
    assert rows(settings, "SELECT title, reward_cents, schedule FROM chore") == [("Feed the dog", 150, "daily")]
    assert rows(settings, "SELECT member_id FROM chore_member") == [(family["Sam"],)]
    html = client.get("/chores").text
    assert "Feed the dog" in html and "$1.50" in html and "Mark done" in html


def test_chore_form_validation(client, settings, family):
    resp = add_chore(client, title="", reward="lots", schedule="weekly")
    assert resp.status_code == 400
    assert "Enter what needs doing" in resp.text
    assert "Enter an amount like 2.50" in resp.text
    assert "Pick at least one day" in resp.text
    assert rows(settings, "SELECT COUNT(*) FROM chore") == [(0,)]


def test_weekly_chore_only_on_its_days(client, settings, family):
    not_today = str((today().weekday() + 1) % 7)
    add_chore(client, title="Trash", schedule="weekly", weekdays=not_today)
    assert "Trash" not in client.get("/chores").text
    add_chore(client, title="Dishes", schedule="weekly", weekdays=[str(today().weekday()), not_today])
    assert "Dishes" in client.get("/chores").text


def test_unpaid_chore(client, settings, family):
    add_chore(client, title="Make bed", reward="", assignee_ids=str(family["Kim"]))
    client.get("/chores")
    (inst,) = instance_ids(settings, "Make bed")
    client.post(f"/chores/{inst}/done")
    client.post(f"/portal/approvals/{inst}/approve")
    assert balance(settings, family["Kim"]) == 0
    assert rows(settings, "SELECT status FROM chore_instance") == [("approved",)]


# ---------- Doing chores on the wall, approving them ----------

def test_full_flow_done_approve_paid(client, settings, family):
    add_chore(client, assignee_ids=str(family["Sam"]))
    client.post("/portal/lock")  # kids use the wall with the portal locked
    client.get("/chores")
    (inst,) = instance_ids(settings, "Feed the dog")

    resp = client.post(f"/chores/{inst}/done", follow_redirects=False)
    assert resp.headers["location"] == "/chores"
    assert "waiting for a parent" in client.get("/chores").text
    assert balance(settings, family["Sam"]) == 0  # no money until approved

    unlock(client, family["Alex"])
    page = client.get("/portal/chores").text
    assert "Feed the dog" in page
    # The waiting chore carries its own Approve, and there's an Approve All in the header.
    assert '<li class="waiting">' in page and "Sam did this" in page and "Approve All (1)" in page
    assert page.index("Sam did this") < page.index("Stars &amp; Family Jar")
    assert "1 to approve" in client.get("/portal").text
    client.post(f"/portal/approvals/{inst}/approve")
    assert balance(settings, family["Sam"]) == 150
    assert rows(settings, "SELECT kind, note, recorded_by_id FROM ledger_entry") == [
        ("chore", "Feed the dog", family["Alex"])]

    # Approving twice never pays twice.
    client.post(f"/portal/approvals/{inst}/approve")
    client.post("/portal/approvals/approve-all")
    assert balance(settings, family["Sam"]) == 150
    # And an approved chore can't be undone from the wall.
    client.post(f"/chores/{inst}/undo")
    assert rows(settings, "SELECT status FROM chore_instance") == [("approved",)]


def test_kid_can_undo_before_approval(client, settings, family):
    add_chore(client, assignee_ids=str(family["Sam"]))
    client.get("/chores")
    (inst,) = instance_ids(settings, "Feed the dog")
    client.post(f"/chores/{inst}/done")
    client.post(f"/chores/{inst}/undo")
    assert rows(settings, "SELECT status, done_by_id FROM chore_instance") == [("todo", None)]


def test_send_back(client, settings, family):
    add_chore(client, assignee_ids=str(family["Sam"]))
    client.get("/chores")
    (inst,) = instance_ids(settings, "Feed the dog")
    client.post(f"/chores/{inst}/done")
    client.post(f"/portal/approvals/{inst}/send-back")
    assert rows(settings, "SELECT status FROM chore_instance") == [("todo",)]
    assert balance(settings, family["Sam"]) == 0


def test_open_job_pays_whoever_did_it(client, settings, family):
    add_chore(client, title="Rake leaves", reward="5")
    html = client.get("/chores").text
    assert "Up for grabs" in html and "Kim did it" in html
    (inst,) = instance_ids(settings, "Rake leaves")
    client.post(f"/chores/{inst}/done", data={"member_id": str(family["Kim"])})
    client.post("/portal/approvals/approve-all")
    assert balance(settings, family["Kim"]) == 500
    assert balance(settings, family["Sam"]) == 0


def test_assigned_chore_always_credits_its_owner(client, settings, family):
    add_chore(client, assignee_ids=str(family["Sam"]))
    client.get("/chores")
    (inst,) = instance_ids(settings, "Feed the dog")
    client.post(f"/chores/{inst}/done", data={"member_id": str(family["Kim"])})
    assert rows(settings, "SELECT done_by_id FROM chore_instance") == [(family["Sam"],)]


def test_reward_is_fixed_when_the_day_starts(client, settings, family):
    add_chore(client, assignee_ids=str(family["Sam"]))
    client.get("/chores")
    (inst,) = instance_ids(settings, "Feed the dog")
    client.post(f"/chores/{inst}/done")
    (chore_id,) = rows(settings, "SELECT id FROM chore")[0]
    client.post(f"/portal/chores/{chore_id}", data={"title": "Feed the dog", "reward": "9",
                                                    "assignee_ids": str(family["Sam"]), "schedule": "daily"})
    client.post("/portal/approvals/approve-all")
    assert balance(settings, family["Sam"]) == 150  # the amount it paid when it was done


def test_editing_rebuilds_todays_unfinished_chore(client, settings, family):
    add_chore(client, assignee_ids=str(family["Sam"]))
    client.get("/chores")
    (chore_id,) = rows(settings, "SELECT id FROM chore")[0]
    client.post(f"/portal/chores/{chore_id}", data={"title": "Walk the dog", "reward": "2",
                                                    "assignee_ids": str(family["Kim"]), "schedule": "daily"})
    html = client.get("/chores").text
    assert "Walk the dog" in html and ">$2<" in html  # rewards show as coins: $2, $1.50, 50¢
    assert rows(settings, "SELECT reward_cents FROM chore_instance") == [(200,)]


def test_removed_chore_leaves_the_wall_but_keeps_earnings(client, settings, family):
    add_chore(client, assignee_ids=str(family["Sam"]))
    client.get("/chores")
    (inst,) = instance_ids(settings, "Feed the dog")
    client.post(f"/chores/{inst}/done")
    client.post("/portal/approvals/approve-all")
    (chore_id,) = rows(settings, "SELECT id FROM chore")[0]
    client.post(f"/portal/chores/{chore_id}/remove")
    assert "Feed the dog" not in client.get("/chores").text
    assert "Feed the dog" not in client.get("/portal/chores").text
    assert balance(settings, family["Sam"]) == 150
    assert client.post(f"/chores/{inst}/done").status_code == 404


def test_one_time_chore_carries_over_until_done(client, settings, family):
    yesterday = date.fromordinal(today().toordinal() - 1)
    tomorrow = date.fromordinal(today().toordinal() + 1)
    add_chore(client, title="Wash car", schedule="once", due_date=yesterday.isoformat(), assignee_ids=str(family["Sam"]))
    add_chore(client, title="Pack bag", schedule="once", due_date=tomorrow.isoformat(), assignee_ids=str(family["Sam"]))
    # Shows even though nobody opened the Chores screen yesterday, marked as from yesterday.
    html = client.get("/chores").text
    assert "Wash car" in html and "from " in html
    assert "Pack bag" not in html  # not until its day
    assert rows(settings, "SELECT day FROM chore_instance") == [(yesterday.isoformat(),)]
    (inst,) = instance_ids(settings, "Wash car")
    client.post(f"/chores/{inst}/done")
    client.post("/portal/approvals/approve-all")
    assert "Wash car" not in client.get("/chores").text
    assert len(instance_ids(settings, "Wash car")) == 1  # never re-created once done


def test_wall_shows_each_kid_and_balances(client, settings, family):
    html = client.get("/chores").text
    assert "Sam" in html and "Kim" in html and "$0.00" in html
    assert 'class="nav-btn active" href="/chores"' in html
    # Parents only get a column when they have chores today.
    assert not re.search(r'chore-col-name">Alex<', html)


def test_chore_changes_bump_the_wall_version(client, settings, family):
    before = client.get("/api/version").json()["version"]
    add_chore(client)
    assert client.get("/api/version").json()["version"] > before


# ---------- Money ----------

def test_payout_bonus_and_corrections(client, settings, family):
    sam = family["Sam"]
    url = f"/portal/money/{sam}/record"
    assert client.post(url, data={"kind": "bonus", "amount": "10", "note": "Good report card"}).status_code == 200
    client.post(url, data={"kind": "payout", "amount": "4", "note": "Cash"})
    client.post(url, data={"kind": "adjustment_down", "amount": "1", "note": ""})
    client.post(url, data={"kind": "adjustment_up", "amount": "0.25", "note": "Rounding"})
    assert balance(settings, sam) == 1000 - 400 - 100 + 25
    assert rows(settings, "SELECT kind, amount_cents, note FROM ledger_entry ORDER BY id") == [
        ("bonus", 1000, "Good report card"), ("payout", -400, "Cash"),
        ("adjustment", -100, "Correction"), ("adjustment", 25, "Rounding")]
    page = client.get(f"/portal/money/{sam}").text
    assert "$5.25" in page and "Good report card" in page and "Paid by Alex" in page
    assert "$5.25" in client.get("/portal/money").text


def test_cant_pay_out_more_than_the_balance(client, settings, family):
    sam = family["Sam"]
    client.post(f"/portal/money/{sam}/record", data={"kind": "bonus", "amount": "2"})
    resp = client.post(f"/portal/money/{sam}/record", data={"kind": "payout", "amount": "3"})
    assert resp.status_code == 400 and "more than Sam has ($2.00)" in resp.text
    assert balance(settings, sam) == 200


def test_bad_amounts_and_kinds_are_rejected(client, settings, family):
    sam = family["Sam"]
    resp = client.post(f"/portal/money/{sam}/record", data={"kind": "bonus", "amount": "-5"})
    assert resp.status_code == 400
    assert client.post(f"/portal/money/{sam}/record", data={"kind": "steal", "amount": "5"}).status_code == 400
    assert client.post("/portal/money/999/record", data={"kind": "bonus", "amount": "5"}).status_code == 404
    assert balance(settings, sam) == 0


def test_savings_goal(client, settings, family):
    sam = family["Sam"]
    client.post(f"/portal/money/{sam}/record", data={"kind": "bonus", "amount": "30"})
    client.post(f"/portal/money/{sam}/goal", data={"name": "New bike", "target": "120"})
    assert rows(settings, "SELECT name, target_cents FROM savings_goal") == [("New bike", 12000)]
    html = client.get("/chores").text
    assert "New bike" in html and 'width: 25%' in html
    client.post(f"/portal/money/{sam}/goal", data={"name": "Skateboard", "target": "60"})
    assert rows(settings, "SELECT name, target_cents FROM savings_goal") == [("Skateboard", 6000)]
    assert client.post(f"/portal/money/{sam}/goal", data={"name": "", "target": "x"}).status_code == 400
    client.post(f"/portal/money/{sam}/goal/remove")
    assert rows(settings, "SELECT COUNT(*) FROM savings_goal") == [(0,)]


# ---------- Chores for several people ----------

def test_chore_for_several_people_gives_each_their_own(client, settings, family):
    resp = add_chore(client, title="Tidy room", reward="2", assignee_ids=[str(family["Sam"]), str(family["Kim"])])
    assert resp.status_code == 303
    assert sorted(r[0] for r in rows(settings, "SELECT member_id FROM chore_member")) == sorted([family["Sam"], family["Kim"]])
    html = client.get("/chores").text
    assert html.count(">Tidy room<") == 2  # one in Sam's column, one in Kim's
    ids = dict(rows(settings, "SELECT member_id, id FROM chore_instance"))
    assert set(ids) == {family["Sam"], family["Kim"]}

    client.post(f"/chores/{ids[family['Sam']]}/done")
    client.post("/portal/approvals/approve-all")
    assert balance(settings, family["Sam"]) == 200 and balance(settings, family["Kim"]) == 0  # Kim still to do hers
    client.post(f"/chores/{ids[family['Kim']]}/done")
    client.post("/portal/approvals/approve-all")
    assert balance(settings, family["Kim"]) == 200
    assert "Sam, Kim" in client.get("/portal/chores").text


def test_removing_someone_from_a_chore(client, settings, family):
    add_chore(client, title="Tidy room", assignee_ids=[str(family["Sam"]), str(family["Kim"])])
    client.get("/chores")
    (chore_id,) = rows(settings, "SELECT id FROM chore")[0]
    form = " ".join(client.get(f"/portal/chores/{chore_id}").text.split())
    assert f'value="{family["Sam"]}" checked' in form and f'value="{family["Kim"]}" checked' in form
    client.post(f"/portal/chores/{chore_id}", data={"title": "Tidy room", "reward": "1",
                                                    "assignee_ids": str(family["Kim"]), "schedule": "daily"})
    assert rows(settings, "SELECT member_id FROM chore_member") == [(family["Kim"],)]
    client.get("/chores")
    assert rows(settings, "SELECT member_id FROM chore_instance") == [(family["Kim"],)]


def test_removed_family_member_gets_no_copies(client, settings, family):
    add_chore(client, title="Tidy room", assignee_ids=[str(family["Sam"]), str(family["Kim"])])
    client.post(f"/portal/members/{family['Kim']}/remove")
    client.get("/chores")
    assert rows(settings, "SELECT member_id FROM chore_instance") == [(family["Sam"],)]


def test_bad_people_are_rejected(client, settings, family):
    resp = add_chore(client, assignee_ids=["999"])
    assert resp.status_code == 400 and "Pick people from the list" in resp.text
    assert rows(settings, "SELECT COUNT(*) FROM chore") == [(0,)]


def test_one_time_chore_for_two(client, settings, family):
    yesterday = date.fromordinal(today().toordinal() - 1)
    add_chore(client, title="Clean garage", schedule="once", due_date=yesterday.isoformat(),
              assignee_ids=[str(family["Sam"]), str(family["Kim"])])
    assert client.get("/chores").text.count(">Clean garage<") == 2
    ids = dict(rows(settings, "SELECT member_id, id FROM chore_instance"))
    client.post(f"/chores/{ids[family['Sam']]}/done")
    client.post("/portal/approvals/approve-all")
    assert client.get("/chores").text.count(">Clean garage<") == 1  # Kim's is still waiting
    assert len(rows(settings, "SELECT id FROM chore_instance")) == 2  # never re-created


def test_the_chore_form_is_built_for_touch(client, settings, family):
    html = client.get("/portal/chores/new").text
    assert 'class="touch-page"' in html and 'class="touch-cols"' in html
    assert 'data-stepper' in html and 'data-step="-1"' in html and 'data-step="1"' in html
    assert 'data-fill="reward" data-value="1.00"' in html  # quick amounts, under More options
    assert '<details class="more-options">' in html
    assert 'class="who-picker day-pills' in html and 'class="who-picker segmented"' in html
    assert 'class="save-bar"' in html and ">Add Chore</button>" in html
    assert "js/osk.js" in html  # the wall's on-screen keyboard works here
    add_chore(client)
    chore = rows(settings, "SELECT id FROM chore")[0][0]
    edit = client.get(f"/portal/chores/{chore}").text
    assert ">Save</button>" in edit and "Remove This Chore" in edit and "data-confirm=" in edit
