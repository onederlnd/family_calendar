"""School without events: hours, the school year, days off picked by hand, and a school with no
calendar link. Also the facts the event page shows."""

from datetime import date, datetime, timedelta, timezone

from app.event_view import countdown_text, maps_url, view_data, when_text
from sqlalchemy.orm import Session

from app import kid_day
from app.db import make_engine
from app.models import Event, Household, Member
from tests.test_homes_school import TZ, FakeSchool, at, board, rows, school_client, setup


def next_monday() -> date:
    d = datetime.now(TZ).date() + timedelta(days=7)
    return d - timedelta(days=d.weekday())


def add_plain_school(client, **extra):
    data = {"name": "Maple Elementary", "url": "", "member_ids": ["2"], "day_from": "08:10", "day_until": "15:00"}
    data.update(extra)
    return client.post("/portal/school/new", data=data, follow_redirects=False)


def test_a_school_with_no_link_still_knows_school_days_and_hours(settings):
    fake = FakeSchool("unused")
    mon = next_monday()
    with school_client(settings, fake) as client:
        setup(client)
        assert add_plain_school(client).status_code == 303 and fake.calls == 0
        assert rows(settings, "SELECT url, day_from, day_until FROM school_calendar") == [("", "08:10", "15:00")]

        before = board(settings, at(mon, "07:00"))
        assert before["Sam"]["school_hours"] == ("08:10", "15:00") and before["Kim"]["school_hours"] is None
        assert before["Sam"]["school_line"] == "School 8:10 to 3:00"
        band = before["Sam"]["day_line"]["bands"][0]
        assert 7 < band["from"] < band["to"] < 60
        assert board(settings, at(mon + timedelta(days=5)))["Sam"]["school_hours"] is None  # Saturday

        client.post("/portal/school/1/refresh")  # nothing to read; no error
        assert fake.calls == 0


def test_school_year_hand_picked_days_and_one_kid_off(settings):
    mon = next_monday()
    with school_client(settings, FakeSchool("unused")) as client:
        setup(client)
        add_plain_school(client, member_ids=["2", "3"])
        # The year starts on Wednesday: Monday and Tuesday are still summer.
        client.post("/portal/school/1/settings", data={"day_from": "08:10", "day_until": "15:00",
                                                       "first_day": (mon + timedelta(days=2)).isoformat(),
                                                       "last_day": (mon + timedelta(days=200)).isoformat()})
        assert board(settings, at(mon))["Sam"]["school"] == "Summer break 🎉"
        assert board(settings, at(mon + timedelta(days=1)))["Sam"]["school_hours"] is None
        assert board(settings, at(mon + timedelta(days=2)))["Sam"]["school_hours"] == ("08:10", "15:00")

        # Thursday off for the whole school; Friday off just for Kim.
        thu, fri = mon + timedelta(days=3), mon + timedelta(days=4)
        client.post("/portal/school/1/days-off", data={"dates": [thu.isoformat()], "reason": "Fair day"})
        client.post("/portal/school/1/days-off", data={"dates": [fri.isoformat()], "member_id": "3"})
        assert board(settings, at(mon + timedelta(days=2)))["Sam"]["school"] == "No school tomorrow"
        cards = board(settings, at(thu))
        assert cards["Sam"]["school"] == cards["Kim"]["school"] == "No School Today 🎉"
        cards = board(settings, at(fri))
        assert cards["Kim"]["school"] == "No School Today 🎉" and cards["Sam"]["school_hours"] == ("08:10", "15:00")
        week = client.get(f"/week?start={(mon - timedelta(days=1)).isoformat()}").text
        assert 'aria-label="No School! Fair day 🎉: Sam, Kim"' in week and 'aria-label="No School! 🎉: Kim"' in week
        assert week.count("school-band is-school") == 2  # Wednesday, and Sam on Friday; summer gets none

        # Unticking a day in the months shown clears it.
        client.post("/portal/school/1/days-off", data={"dates": [], "shown": [mon.isoformat(), (mon + timedelta(days=30)).isoformat()]})
        assert rows(settings, "SELECT day, member_id FROM school_picked_off") == [(fri.isoformat(), 3)]

        bad = client.post("/portal/school/1/settings", data={"day_from": "15:00", "day_until": "08:00"})
        assert bad.status_code == 400  # the page shows the message once the School page is redone


def test_school_rows_for_the_family_column(settings):
    mon = next_monday()
    with school_client(settings, FakeSchool("unused")) as client:
        setup(client)
        add_plain_school(client)
    from sqlalchemy.orm import Session

    from app.db import make_engine
    from app.models import Household, Member
    from app.today import today_board
    with Session(make_engine(settings.database_url)) as db:
        h = db.query(Household).one()
        members = list(db.query(Member).order_by(Member.id))
        early = today_board(db, h, members, at(mon, "07:00"))
        later = next(p for p in early["panels"] if p["kind"] == "later")
        during = today_board(db, h, members, at(mon, "10:00"))
        now = next(p for p in during["panels"] if p["kind"] == "now")
    assert later["school_rows"][0]["title"] == "School until 3 PM" and later["school_rows"][0]["time"] == "8:10 AM"
    assert [m.name for m in later["school_rows"][0]["who"]] == ["Sam"]
    assert now["school"]["title"] == "School" and now["school"]["until"] == "3 PM" and now["school"]["sub"] == "Sam"


# ---------- The event page's facts ----------

def test_event_page_facts():
    now = datetime(2026, 12, 18, 10, 0, tzinfo=TZ)
    e = Event(title="Soccer", all_day=False, location="Riverside Park, Field 2",
              starts_at=datetime(2026, 12, 22, 22, 0, tzinfo=timezone.utc), ends_at=datetime(2026, 12, 22, 23, 30, tzinfo=timezone.utc),
              rrule="FREQ=WEEKLY;BYDAY=TU", icon="")
    assert when_text(e, TZ) == "Tue Dec 22 · 5 PM – 6:30 PM"
    assert countdown_text(e, now) == "In 4 days!"
    assert countdown_text(e, datetime(2026, 12, 22, 9, 0, tzinfo=TZ)) == "Today at 5 PM!"
    assert countdown_text(e, datetime(2026, 12, 21, 9, 0, tzinfo=TZ)) == "Tomorrow!"
    assert countdown_text(e, datetime(2026, 12, 22, 17, 30, tzinfo=TZ)) == "Happening now 🎉"
    assert countdown_text(e, datetime(2026, 12, 23, 9, 0, tzinfo=TZ)) == "Yesterday"
    assert maps_url(e.location) == "https://www.google.com/maps/search/?api=1&query=Riverside+Park%2C+Field+2"
    assert maps_url("  ") is None
    data = view_data(e, TZ, now)
    assert data["icon"] == "⚽" and data["repeat"] == "Every week on Tue" and not data["birthday"]

    party = Event(title="Sam's birthday party", all_day=True, start_date=date(2026, 12, 26), end_date=date(2026, 12, 28), icon="")
    assert when_text(party, TZ) == "Sat Dec 26 – Sun Dec 27 · All Day"
    assert countdown_text(party, datetime(2026, 12, 27, 9, 0, tzinfo=TZ)) == "Today! 🎉"
    assert countdown_text(party, now) == "In 1 week!"
    assert view_data(party, TZ, now)["birthday"]


def test_the_school_page_saves_everything_at_once(settings):
    mon = next_monday()
    with school_client(settings, FakeSchool("unused")) as client:
        setup(client)
        add_plain_school(client, member_ids=["2", "3"])
        page = client.get("/portal/school").text
        assert "School Hours" in page and "Days Off" in page and 'name="off_all"' in page and 'name="off_3"' in page
        thu = mon + timedelta(days=3)
        window = [datetime.now(TZ).date().replace(day=1).isoformat(), (mon + timedelta(days=300)).isoformat()]
        resp = client.post("/portal/school/1/save", data={
            "member_ids": ["2", "3"], "day_from": "08:00", "day_until": "14:30", "first_day": "", "last_day": "",
            "url": "", "window": window, "off_all": [thu.isoformat()], "off_3": [mon.isoformat()]},
            follow_redirects=False)
        assert resp.status_code == 303
        assert rows(settings, "SELECT day, member_id FROM school_picked_off ORDER BY day") == \
            [(mon.isoformat(), 3), (thu.isoformat(), None)]
        assert rows(settings, "SELECT day_from, day_until FROM school_calendar") == [("08:00", "14:30")]
        cards = board(settings, at(mon, "07:00"))
        assert cards["Kim"]["school_off"] == "No School! 🎉" and cards["Sam"]["school_line"] == "School 8:00 to 2:30"
        assert cards["Sam"]["next_up"]["title"] == "School" and cards["Sam"]["next_up"]["sub"].startswith("Starts 8 AM")
        assert client.get("/").status_code == 200
        bad = client.post("/portal/school/1/save", data={"member_ids": [], "use_link": "1", "url": ""})
        assert bad.status_code == 400 and "Pick who goes" in bad.text and "turn the link off" in bad.text


def test_off_pill_words():
    from app.school import off_pill
    assert off_pill("Snow day") == "No School! Snow day 🎉"
    assert off_pill("Winter Break - No School") == "No School! 🎉"
    assert off_pill("") == "No School! 🎉"
    assert off_pill("Summer break") == "No School! Summer break 🎉"


def test_school_shows_on_the_week_a_day_a_kid_and_the_sitter(settings):
    mon = next_monday()
    with school_client(settings, FakeSchool("unused")) as client:
        setup(client)
        add_plain_school(client, member_ids=["2", "3"])
        client.post("/portal/school/1/days-off", data={"dates": [(mon + timedelta(days=1)).isoformat()],
                                                       "reason": "Snow day"})
        week = client.get(f"/week?start={(mon - timedelta(days=1)).isoformat()}").text
        assert week.count('aria-label="School 8:10 to 3:00: Sam, Kim"') == 4  # Mon, Wed, Thu, Fri; not the weekend
        assert week.count("&#127979; 8:10–3:00") == 4  # a thin line: the time, short
        assert week.count("&#127881; No School · Snow day") == 1
        assert 'id="school-pop-1"' in week and "Manage School" in week and 'data-open-dialog="school-pop-1"' in week

        day = client.get(f"/day/{mon.isoformat()}").text
        assert "School 8:10 to 3:00" in day and "school-pop-1" in day
        assert "school-band" not in client.get(f"/day/{(mon + timedelta(days=5)).isoformat()}").text  # Saturday

        # Sam's own day has School on the path at its hours, and nothing on the snow day.
        def path(now):
            with Session(make_engine(settings.database_url)) as db:
                h = db.query(Household).one()
                return kid_day.path_for(db, h, db.get(Member, 2), now)
        stop = next(s for s in path(at(mon, "09:00")) if s.title == "School")
        assert stop.time == "8:10 AM" and stop.sub == "until 3 PM" and stop.icon == "🏫"
        assert not any(s.title == "School" for s in path(at(mon + timedelta(days=1), "09:00")))


def _save(client, **extra):
    data = {"member_ids": ["2"], "day_from": "08:10", "day_until": "15:00", "first_day": "", "last_day": ""}
    data.update(extra)
    return client.post("/portal/school/1/save", data=data, follow_redirects=False)


def test_a_link_added_later_changed_or_cleared(settings):
    from tests.test_homes_school import ics

    base = next_monday() + timedelta(days=7)
    fake = FakeSchool(ics(base))
    count = lambda: rows(settings, "SELECT COUNT(*) FROM school_day_off")[0][0]  # noqa: E731
    with school_client(settings, fake) as client:
        setup(client)
        add_plain_school(client)
        assert fake.calls == 0 and count() == 0
        mon = base + timedelta(days=21)
        window = [base.replace(day=1).isoformat(), (base + timedelta(days=60)).isoformat()]

        # Added later, on the school page: read right away. A day tapped by hand stays.
        resp = _save(client, use_link="1", url="webcal://school.example/cal.ics", window=window,
                     off_all=[mon.isoformat()])
        assert resp.headers["location"].startswith("/portal/school?notice=saved#") and fake.calls == 1
        assert count() == 12 and "12 days off found" in client.get("/portal/school").text

        # The same link saved again reads it again (the school may have added days).
        fake.body = ics(base).replace("SUMMARY:Winter concert", "SUMMARY:No School")
        _save(client, use_link="1", url="webcal://school.example/cal.ics", window=window, off_all=[mon.isoformat()])
        assert fake.calls == 2 and count() == 13

        # A changed link replaces the days the old one brought.
        later = base + timedelta(days=28)
        fake.body = ics(later)
        _save(client, use_link="1", url="https://school.example/new.ics", window=window, off_all=[mon.isoformat()])
        assert fake.calls == 3 and count() == 12
        assert rows(settings, "SELECT MIN(day) FROM school_day_off")[0][0] == (later + timedelta(days=2)).isoformat()

        # A link that won't load says so plainly, and keeps nothing from the old link.
        fake.status = 404
        resp = _save(client, use_link="1", url="https://school.example/gone.ics", window=window,
                     off_all=[mon.isoformat()])
        assert "notice=saved_unread" in resp.headers["location"] and count() == 0
        page = client.get(resp.headers["location"]).text
        assert "didn&#39;t load" in page and "notice error" in page
        assert "notice=unread" in client.post("/portal/school/1/refresh", follow_redirects=False).headers["location"]

        # Turning the link off drops what it brought; the day tapped by hand stays.
        fake.status = 200
        _save(client, use_link="1", url="https://school.example/new.ics", window=window, off_all=[mon.isoformat()])
        assert count() == 12
        _save(client, url="https://school.example/new.ics", window=window, off_all=[mon.isoformat()])
        assert count() == 0 and rows(settings, "SELECT url FROM school_calendar") == [("",)]
        assert rows(settings, "SELECT day FROM school_picked_off") == [(mon.isoformat(),)]
        assert "No link" in client.get("/portal/school").text


def test_adding_a_school_whose_link_wont_load_says_so(settings):
    fake = FakeSchool("<html>Sign in</html>")
    with school_client(settings, fake) as client:
        setup(client)
        resp = client.post("/portal/school/new", data={"name": "Maple", "url": "https://school.example/x",
                                                       "member_ids": ["2"]}, follow_redirects=False)
        assert resp.headers["location"] == "/portal/school?notice=added_unread"
        assert "its calendar didn&#39;t load" in client.get(resp.headers["location"]).text


def test_event_names_that_arent_days_off():
    from app.school import means_no_school

    for no in ["Holiday Concert", "Holiday Party", "Holiday Shop", "Holiday Program 6pm", "Thanksgiving Feast",
               "Veterans Day Assembly", "Winter Break Begins After School", "Conference Night",
               "Early dismissal - winter break", "Christmas Sing-Along", "Family Movie Night"]:
        assert not means_no_school(no), no
    for yes in ["Christmas Break", "Christmas Day", "Thanksgiving Break", "No School - Holiday",
                "School Closed - Holiday Party Canceled", "Snow day", "Parent-teacher conferences"]:
        assert means_no_school(yes), yes


def test_a_parent_unticks_a_day_the_school_calendar_got_wrong(settings):
    from tests.test_homes_school import add_school, ics

    base = next_monday()
    d = lambda n: base + timedelta(days=n)  # noqa: E731
    skipped = lambda: rows(settings, "SELECT day FROM school_skipped_day ORDER BY day")  # noqa: E731
    conf = f"{d(2).isoformat()}..{d(2).isoformat()}"
    work = f"{d(4).isoformat()}..{d(4).isoformat()}"
    brk = f"{d(7).isoformat()}..{d(18).isoformat()}"  # the weekend in between joins it
    with school_client(settings, FakeSchool(ics(base))) as client:
        setup(client)
        add_school(client)
        page = client.get("/portal/school").text
        assert "Found on the School Calendar" in page
        assert page.count('name="feed_keep"') == 3 and f'value="{brk}" checked' in page
        assert board(settings, at(d(2)))["Sam"]["school"] == "No School Today 🎉"

        # The conference morning isn't a day off at this school: untick it.
        link = {"use_link": "1", "url": "webcal://school.example/cal.ics"}
        everything = {"feed_shown": [conf, work, brk]}
        assert _save(client, **link, **everything, feed_keep=[work, brk]).status_code == 303
        assert skipped() == [(d(2).isoformat(),)]
        assert board(settings, at(d(2)))["Sam"]["school"] != "No School Today 🎉"
        assert board(settings, at(d(4)))["Sam"]["school"] == "No School Today 🎉"
        page = client.get("/portal/school").text
        assert f'value="{conf}" >' in page or f'value="{conf}">' in page  # shown unticked

        # Reading the calendar again keeps the untick.
        client.post("/portal/school/1/refresh")
        assert skipped() == [(d(2).isoformat(),)]

        # A save without the list changes nothing; ticking it again does.
        _save(client, **link)
        assert skipped() == [(d(2).isoformat(),)]
        _save(client, **link, **everything, feed_keep=[conf, work, brk])
        assert skipped() == []
        assert board(settings, at(d(2)))["Sam"]["school"] == "No School Today 🎉"

        # A different link is a different calendar: its days start ticked.
        _save(client, **link, **everything, feed_keep=[work, brk])
        _save(client, use_link="1", url="webcal://school.example/other.ics")
        assert skipped() == []
