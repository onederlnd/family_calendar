"""Two-home schedules (shared custody) and school days off from a school's iCal link."""

import sqlite3
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx2
import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import make_engine
from app.homes import RangeError, parse_ranges, when, where
from app.main import create_app
from app.migrate import upgrade_database
from app.models import ALT_WEEKENDS, CUSTOM_DATES, MORNING, TWO_TWO_THREE, WEEK_ON_OFF, Household, Member
from app.routines import routines_for
from app.school import card_line, days_off, means_no_school, parse_ics
from app.today import today_board
from tests.test_migrations import alembic_config

GREEN, BLUE, PINK = "#2f6f5e", "#2563eb", "#db2777"
CODE = "246810"
TZ = ZoneInfo("America/New_York")


def today() -> date:
    return datetime.now(TZ).date()


def at(day: date, hhmm: str = "09:00") -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=TZ)


def plan(pattern, start, handoff="17:00", custom="", home1="Mom's", home2="Dad's"):
    return SimpleNamespace(enabled=True, pattern=pattern, start=start, handoff=handoff, custom=custom,
                           home1=home1, home2=home2)


def setup(client):
    client.post("/setup", data={"household_name": "T", "name": "Alex", "color": GREEN,
                                "passcode": CODE, "passcode_confirm": CODE})
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    client.post("/portal/members/new", data={"name": "Kim", "role": "kid", "color": PINK})


def rows(settings, sql):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql).fetchall()


# ---------- Two homes: the patterns ----------

MON = date(2026, 1, 5)  # a Monday


def test_week_on_week_off_switches_at_the_handoff():
    p = plan(WEEK_ON_OFF, MON)
    w = where(p, at(MON, "18:00"))
    assert w.home == "Mom's" and w.next_home == "Dad's" and w.switch_at == at(MON + timedelta(days=7), "17:00")
    # On the switch day: still at the first home before the handoff, at the second after it.
    switch_day = MON + timedelta(days=7)
    before, after = where(p, at(switch_day, "16:59")), where(p, at(switch_day, "17:00"))
    assert before.home == "Mom's" and before.switch_at == at(switch_day, "17:00")
    assert after.home == "Dad's" and after.switch_at == at(switch_day + timedelta(days=7), "17:00")
    assert before.line(at(switch_day, "16:59")) == "At Mom's · Dad picks up at 5"
    assert before.handoff(at(switch_day, "16:59")) == "Dad picks up at 5"  # the Today tile's note
    # Before the start date the pattern runs backwards too.
    assert where(p, at(MON - timedelta(days=3))).home == "Dad's"


def test_two_two_three():
    p = plan(TWO_TWO_THREE, MON, handoff="08:00")
    homes = [where(p, at(MON + timedelta(days=n), "12:00")).home for n in range(15)]
    assert homes == ["Mom's", "Mom's", "Dad's", "Dad's", "Mom's", "Mom's", "Mom's",
                     "Dad's", "Dad's", "Mom's", "Mom's", "Dad's", "Dad's", "Dad's", "Mom's"]
    w = where(p, at(MON, "12:00"))
    assert w.switch_at == at(MON + timedelta(days=2), "08:00")


def test_every_other_weekend():
    fri = MON + timedelta(days=4)
    p = plan(ALT_WEEKENDS, fri, handoff="18:00")
    assert where(p, at(fri, "17:00")).home == "Mom's"
    assert where(p, at(fri, "18:00")).home == "Dad's"
    sunday = fri + timedelta(days=2)
    assert where(p, at(sunday, "12:00")).home == "Dad's"
    w = where(p, at(sunday, "19:00"))
    assert w.home == "Mom's" and w.switch_at == at(fri + timedelta(days=14), "18:00")  # skips a weekend
    assert where(p, at(fri + timedelta(days=8), "12:00")).home == "Mom's"
    # Starting on any day of that week picks the same weekend.
    assert where(plan(ALT_WEEKENDS, MON, handoff="18:00"), at(fri, "19:00")).home == "Dad's"
    assert where(plan(ALT_WEEKENDS, sunday, handoff="18:00"), at(fri, "19:00")).home == "Dad's"


def test_custom_dates():
    p = plan(CUSTOM_DATES, MON, custom="2026-01-10 to 2026-01-12\n\n2026-02-01 to 2026-02-03")
    w = where(p, at(date(2026, 1, 8)))
    assert w.home == "Mom's" and w.switch_at == at(date(2026, 1, 10), "17:00")
    assert w.line(at(date(2026, 1, 8))) == "At Mom's · Dad picks up Sat 5 PM"
    w = where(p, at(date(2026, 1, 11)))
    assert w.home == "Dad's" and w.switch_at == at(date(2026, 1, 12), "17:00")
    assert w.line(at(date(2026, 1, 11))) == "At Dad's · Mom picks up tomorrow 5 PM"
    w = where(p, at(date(2026, 1, 13)))
    assert w.home == "Mom's" and w.line(at(date(2026, 1, 13))) == "At Mom's · Dad picks up Feb 1"
    assert where(p, at(date(2026, 3, 1))).line(at(date(2026, 3, 1))) == "At Mom's"  # no more stays
    with pytest.raises(RangeError):
        parse_ranges("next Friday")
    with pytest.raises(RangeError):
        parse_ranges("2026-01-10 to 2026-01-09")
    assert parse_ranges("2026-01-10") == [(date(2026, 1, 10), date(2026, 1, 11))]  # one night


def test_who_picks_up():
    now = at(MON, "09:00")
    assert where(plan(WEEK_ON_OFF, MON - timedelta(days=3), home2="Grandma’s"), now).line(now) == (
        "At Mom's · Grandma picks up Fri 5 PM")  # curly apostrophe too
    for home in ("Lake house", "Grandma's house", "'s"):
        w = where(plan(WEEK_ON_OFF, MON - timedelta(days=3), home2=home), now)
        assert w.line(now) == "At Mom's · switches Fri 5 PM", home
    w = where(plan(WEEK_ON_OFF, MON - timedelta(days=10), home1="Cabin"), now)
    assert w.line(now) == "At Dad's · switches Fri 5 PM"  # going back to "Cabin"


def test_when_words():
    now = at(MON, "09:00")
    assert when(at(MON, "17:30"), now) == "at 5:30"
    assert when(at(MON, "17:00"), now) == "at 5"
    assert when(at(MON, "11:00"), now) == "at 11 AM"  # mornings keep their AM
    assert when(at(MON + timedelta(days=1), "08:00"), now) == "tomorrow 8 AM"
    assert when(at(MON + timedelta(days=4), "17:00"), now) == "Fri 5 PM"
    assert when(at(MON + timedelta(days=10), "17:00"), now) == "Jan 15"


# ---------- Two homes: on the wall and in the portal ----------


def test_two_homes_form_and_card_line(client, settings):
    setup(client)
    page = client.get("/portal/members/2").text
    assert "Two Homes" in page and "Mom&#39;s" in page and "Week on, week off" in page
    assert "Two Homes" not in client.get("/portal/members/1").text  # not for parents

    first = today() + timedelta(days=2)
    bad = client.post("/portal/members/2/homes", data={
        "enabled": "1", "home1": "Mom's", "home2": "", "pattern": CUSTOM_DATES, "start": today().isoformat(),
        "handoff": "17:00", "custom": "soon"})
    assert bad.status_code == 400 and "Name the home." in bad.text and "should look like" in bad.text

    resp = client.post("/portal/members/2/homes", data={
        "enabled": "1", "home1": "Mom's", "home2": "Dad's", "pattern": CUSTOM_DATES, "start": today().isoformat(),
        "handoff": "17:00", "custom": f"{first.isoformat()} to {(first + timedelta(days=3)).isoformat()}"},
        follow_redirects=False)
    assert resp.status_code == 303
    assert rows(settings, "SELECT enabled, home1, home2, pattern, handoff FROM home_plan") == [
        (1, "Mom's", "Dad's", "custom", "17:00")]

    line = f"At Mom&#39;s · Dad picks up {first.strftime('%a')} 5 PM"
    html = client.get("/").text
    sam = html.split('data-name="Sam"')[1].split("</a>")[0]
    kim = html.split('data-name="Kim"')[1].split("</a>")[0]
    assert line not in sam and "At Mom&#39;s</span>" in sam and "picks up" not in kim  # tile: just where
    assert line in client.get("/people/2").text
    assert "Right now: " + line in client.get("/portal/members/2").text

    # Turning it off keeps the settings but hides the line.
    client.post("/portal/members/2/homes", data={
        "home1": "Mom's", "home2": "Dad's", "pattern": CUSTOM_DATES, "start": today().isoformat(),
        "handoff": "17:00", "custom": f"{first.isoformat()} to {(first + timedelta(days=3)).isoformat()}"})
    assert rows(settings, "SELECT enabled FROM home_plan") == [(0,)]
    assert "picks up" not in client.get("/").text


# ---------- School: reading the calendar ----------


def next_monday(weeks_ahead=2) -> date:
    """A Monday at least a week off, so every date in a test stays inside the kept window."""
    t = today()
    return t + timedelta(days=(7 - t.weekday()) + 7 * (weeks_ahead - 1))


def ics(base: date) -> str:
    """A school calendar: a two-week break (all day, over a weekend), a timed conference
    morning, a timed concert (not a day off), and a folded all-day teacher work day."""
    d = lambda n: (base + timedelta(days=n)).strftime("%Y%m%d")  # noqa: E731
    return "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//School//EN",
        "BEGIN:VEVENT", f"DTSTART;VALUE=DATE:{d(7)}", f"DTEND;VALUE=DATE:{d(19)}", "SUMMARY:Winter Break - No School",
        "END:VEVENT",
        "BEGIN:VEVENT", f"DTSTART:{d(2)}T130000Z", f"DTEND:{d(2)}T140000Z", "SUMMARY:Parent-Teacher Conferences",
        "END:VEVENT",
        "BEGIN:VEVENT", f"DTSTART;TZID=America/New_York:{d(3)}T183000",
        f"DTEND;TZID=America/New_York:{d(3)}T200000", "SUMMARY:Winter concert", "END:VEVENT",
        "BEGIN:VEVENT", f"DTSTART;VALUE=DATE:{d(4)}", "SUMMARY:Teacher Work Day\\, students",
        "  stay home", "END:VEVENT",
        "END:VCALENDAR", "",
    ])


def test_parsing_a_school_calendar():
    base = next_monday()
    events = parse_ics(ics(base), TZ)
    assert (base + timedelta(days=3), "Winter concert") in events
    assert (base + timedelta(days=4), "Teacher Work Day, students stay home") in events  # unfolded, unescaped
    off = days_off(ics(base), TZ)
    assert base + timedelta(days=2) in off and "Conferences" in off[base + timedelta(days=2)]  # timed, local day
    assert base + timedelta(days=3) not in off  # a concert isn't a day off
    assert base + timedelta(days=4) in off
    brk = [base + timedelta(days=n) for n in range(7, 19)]  # Mon to the Friday after next
    assert [d for d in brk if d in off] == [d for d in brk if d.weekday() < 5]  # weekends aren't flagged
    assert base + timedelta(days=19) not in off  # DTEND is the day after the break


def test_no_school_words():
    for yes in ["No School", "Thanksgiving Holiday", "Spring break", "Mid-winter Recess", "School closed",
                "Teacher work day", "Professional Development", "PD Day", "In-Service", "Staff development day",
                "Snow day", "Parent-teacher conferences", "MLK Day", "Memorial Day", "Labor Day Weekend",
                "President's Day/Mid-Winter Break", "Good Friday"]:
        assert means_no_school(yes), yes
    for no in ["Breakfast with Santa", "Winter concert", "Early release", "Picture day", ""]:
        assert not means_no_school(no), no


def test_card_lines_for_today_and_tomorrow():
    tue = date(2026, 3, 3)
    off = {2: {tue: "No school"}}
    assert card_line(2, tue, off) == "No School Today 🎉"
    assert card_line(2, tue - timedelta(days=1), off) == "No school tomorrow"
    assert card_line(2, tue + timedelta(days=1), off) is None
    assert card_line(3, tue, off) is None


# ---------- School: in the portal and on the wall ----------


class FakeSchool:
    def __init__(self, body: str, status: int = 200):
        self.body, self.status, self.calls = body, status, 0

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.calls += 1
        return httpx2.Response(self.status, text=self.body)


def school_client(settings, fake):
    return TestClient(create_app(settings, school_transport=httpx2.MockTransport(fake.handle)))


def add_school(client, kids=("2",)):
    return client.post("/portal/school/new", data={"name": "Maple Elementary", "url": "webcal://school.example/cal.ics",
                                                    "member_ids": list(kids)}, follow_redirects=False)


def board(settings, now):
    with Session(make_engine(settings.database_url)) as db:
        h = db.query(Household).one()
        members = list(db.query(Member).order_by(Member.id))
        return {c["member"].name: c for c in today_board(db, h, members, now)["cards"]}


def test_school_calendar_marks_days_off(settings):
    base = next_monday()
    fake = FakeSchool(ics(base))
    with school_client(settings, fake) as client:
        setup(client)
        assert "No school" not in client.get("/").text
        bad = client.post("/portal/school/new", data={"name": "", "url": "school calendar", "member_ids": []})
        assert bad.status_code == 400 and "Name the school." in bad.text and "Pick who goes" in bad.text
        assert add_school(client).status_code == 303 and fake.calls == 1
        assert rows(settings, "SELECT COUNT(*) FROM school_day_off")[0][0] == 12  # 10 break days, conference, work day

        # The Today card, the day before and the day of.
        cards = board(settings, at(base + timedelta(days=1)))
        assert cards["Sam"]["school"] == "No school tomorrow" and cards["Kim"]["school"] is None
        assert board(settings, at(base + timedelta(days=2)))["Sam"]["school"] == "No School Today 🎉"
        assert board(settings, at(base + timedelta(days=3)))["Sam"]["school"] == "No school tomorrow"  # work day
        assert board(settings, at(base + timedelta(days=5)))["Sam"]["school"] is None  # Saturday: weekends don't count

        # The week marks the day for the kids who go there.
        week = client.get(f"/week?start={base.isoformat()}").text
        assert week.count("school-band is-off") == 2  # the conference and the work day
        assert "school-band is-off" not in client.get(f"/week?start={(base - timedelta(days=7)).isoformat()}").text

        # Kim joins; the portal lists what's coming up.
        client.post("/portal/school/1/kids", data={"member_ids": ["2", "3"]})
        week = client.get(f"/week?start={base.isoformat()}").text
        assert week.count("school-band is-off") == 2 and '🎉: Sam, Kim"' in week
        portal = client.get("/portal/school").text
        assert "Read " in portal and "Couldn" not in portal
        assert "🏫" in client.get("/portal").text

        client.post("/portal/school/1/remove")
        assert rows(settings, "SELECT COUNT(*) FROM school_day_off") == [(0,)]


def test_a_huge_school_calendar_is_cut_off(monkeypatch):
    from app import school

    monkeypatch.setattr(school, "MAX_BYTES", 1000)
    head = "BEGIN:VCALENDAR\r\n"
    for headers in ({}, {"content-length": "5000"}):
        http = httpx2.Client(transport=httpx2.MockTransport(
            lambda r, h=headers: httpx2.Response(200, content=(head + "x" * 4000).encode(), headers=h)))
        with pytest.raises(ValueError, match="too big"):
            school.fetch(http, "https://school.example/cal.ics")
    http = httpx2.Client(transport=httpx2.MockTransport(lambda r: httpx2.Response(200, text=head + "END:VCALENDAR")))
    assert "VCALENDAR" in school.fetch(http, "webcal://school.example/cal.ics")


def test_a_school_calendar_that_wont_load_never_breaks_the_wall(settings):
    fake = FakeSchool("Server error", status=500)
    with school_client(settings, fake) as client:
        setup(client)
        assert add_school(client).status_code == 303
        assert client.get("/").status_code == 200 and client.get("/week").status_code == 200
        assert "Couldn't load the school calendar" in client.get("/portal/school").text
        assert "Couldn&#39;t load the school calendar" in client.get("/portal").text  # the School tile
        fake.status, fake.body = 200, "<html>Not a calendar</html>"
        client.post("/portal/school/1/refresh")
        assert "Couldn't load the school calendar" in client.get("/portal/school").text
        fake.body = ics(next_monday())
        client.post("/portal/school/1/refresh")
        assert "Couldn't load" not in client.get("/portal/school").text


def test_school_days_only_morning_steps(settings):
    base = next_monday()
    fake = FakeSchool(ics(base))
    with school_client(settings, fake) as client:
        setup(client)
        add_school(client)
        client.post("/portal/routines/new", data={"title": "Pack backpack", "periods": "morning",
                                                  "member_ids": ["2", "3"], "school_days_only": "1"})
        client.post("/portal/routines/new", data={"title": "Brush teeth", "periods": "morning", "member_ids": ["2"]})
        assert rows(settings, "SELECT title, school_days_only FROM routine_step ORDER BY id") == [
            ("Pack backpack", 1), ("Brush teeth", 0)]
        assert "School Days</span>" in client.get("/portal/routines").text
        assert 'name="school_days_only" value="1" checked' in client.get("/portal/routines/1").text

    def steps(day, who):
        with Session(make_engine(settings.database_url)) as db:
            members = list(db.query(Member).order_by(Member.id))
            r = routines_for(db, MORNING, day, members).get(who)
            return [s.title for s, _ in r["steps"]] if r else []

    assert steps(base, 2) == ["Pack backpack", "Brush teeth"]  # a school day
    assert steps(base + timedelta(days=2), 2) == ["Brush teeth"]  # Sam's conference day off
    assert steps(base + timedelta(days=2), 3) == ["Pack backpack"]  # Kim isn't on that school's calendar
    assert steps(base - timedelta(days=2), 2) == ["Brush teeth"]  # Saturday
    assert steps(base - timedelta(days=2), 3) == []  # weekends skip it for everyone


# ---------- Upgrading ----------


def test_upgrade_adds_two_homes_and_school_days(tmp_path):
    db = tmp_path / "old.db"
    url = f"sqlite:///{db}"
    command.upgrade(alembic_config(url), "c4f1a8e2d930")  # before two homes and school calendars
    with sqlite3.connect(db) as conn:
        conn.executescript("""
        INSERT INTO household (id,name,timezone,created_at,data_version) VALUES (1,'F','UTC','2026-01-01',0);
        INSERT INTO routine_step (id,household_id,title,period,sort_order,created_at)
          VALUES (1,1,'Pack bag','morning',0,'2026-01-01');
        """)

    upgrade_database(url)

    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT title, school_days_only FROM routine_step").fetchall() == [("Pack bag", 0)]
        for table in ("home_plan", "school_calendar", "school_calendar_member", "school_day_off"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)


# Shaped like a real district's 2026-27 feed from a school-calendar site: all-day
# events, some with no DTEND, one long weekend and two breaks over Christmas and New Year.
DISTRICT_FEED = "\r\n".join([
    "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Example//school-calendar//EN",
    "X-WR-CALNAME:Example Public Schools School Calendar 2026-27",
    *[line for start, end, name in [
        ("20260824", None, "First Day of School"),
        ("20260904", "20260908", "Labor Day Weekend"),
        ("20261125", "20261128", "Thanksgiving Break"),
        ("20261221", "20270102", "Holiday Break"),
        ("20270118", None, "MLK Day"),
        ("20270215", "20270217", "President's Day/Mid-Winter Break"),
        ("20270326", "20270403", "Spring Break"),
        ("20270531", None, "Memorial Day"),
        ("20270604", None, "Last Day of School"),
    ] for line in ["BEGIN:VEVENT", f"UID:{start}@school-calendar.example", f"DTSTART;VALUE=DATE:{start}",
                   *([f"DTEND;VALUE=DATE:{end}"] if end else []), f"SUMMARY:{name}", "END:VEVENT"]],
    "END:VCALENDAR", "",
])


def test_a_district_feed():
    tz = ZoneInfo("America/New_York")
    assert len({s for _, s in parse_ics(DISTRICT_FEED, tz)}) == 9
    off = days_off(DISTRICT_FEED, tz)
    d = date
    assert d(2026, 9, 4) in off and d(2026, 9, 7) in off  # Labor Day weekend: Friday and Monday
    assert d(2026, 9, 5) not in off and d(2026, 9, 6) not in off and d(2026, 9, 8) not in off  # weekend; DTEND exclusive
    assert [x for x in off if d(2026, 11, 20) <= x <= d(2026, 11, 30)] == [d(2026, 11, 25), d(2026, 11, 26), d(2026, 11, 27)]
    holiday = [d(2026, 12, 21) + timedelta(days=n) for n in range(12)]  # Dec 21 to Jan 1
    assert [x for x in off if d(2026, 12, 19) <= x <= d(2027, 1, 4)] == [x for x in holiday if x.weekday() < 5]
    assert d(2027, 1, 18) in off and d(2027, 1, 19) not in off  # no DTEND: just the one day
    assert d(2027, 5, 31) in off and d(2027, 6, 1) not in off
    assert d(2026, 8, 24) not in off and d(2027, 6, 4) not in off  # first and last days are school days
    assert len(off) == 25


def test_school_days_are_never_days_off():
    assert not means_no_school("First Day of School")
    assert not means_no_school("Last Day of School - Half Day")
    assert not means_no_school("Early release before Thanksgiving break")
    assert means_no_school("Columbus Day") and means_no_school("Indigenous Peoples' Day")
