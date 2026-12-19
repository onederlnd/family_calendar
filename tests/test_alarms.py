"""Alarms and quick timers: when they ring (school days, days off, clock changes), snooze and
"I'm Up!", who can set them, and the ⏰ circle on the wall."""

from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app import alarms as al
from app.db import make_engine
from app.models import Alarm, AlarmTimer, Member
from tests.test_homes_school import TZ, at, setup


def db_for(settings) -> Session:
    return Session(make_engine(settings.database_url))


def add(db: Session, at_: str = "06:45", days: str = "every", names=(), **extra) -> Alarm:
    a = Alarm(at=at_, name=extra.pop("name", "Wake Up!"), icon="☀️", days=days, sound="rooster", enabled=True, **extra)
    a.members = [db.query(Member).filter_by(name=n).one() for n in names]
    db.add(a)
    db.commit()
    return a


MON = date(2027, 1, 4)  # a Monday, school in session


def add_school(client, kids=("2",), **extra):
    data = {"name": "Maple Elementary", "url": "", "member_ids": list(kids), "day_from": "08:10", "day_until": "15:00"}
    data.update(extra)
    client.post("/portal/school/new", data=data)


def test_days_choices():
    a = Alarm(at="06:45", name="x", days="weekdays")
    off, kids = {}, set()
    assert [al._rings_on(a, MON + timedelta(days=i), off, kids) for i in range(7)] == [True] * 5 + [False] * 2
    a.days = "weekends"
    assert [al._rings_on(a, MON + timedelta(days=i), off, kids) for i in range(7)] == [False] * 5 + [True] * 2
    a.days = "0,2,4"
    assert [al._rings_on(a, MON + timedelta(days=i), off, kids) for i in range(7)] == [True, False, True, False, True, False, False]
    a.days, a.once_on = "once", MON + timedelta(days=1)
    assert [al._rings_on(a, MON + timedelta(days=i), off, kids) for i in range(3)] == [False, True, False]
    assert al.days_text(Alarm(days="1,3")) == "Tue, Thu" and al.days_text(Alarm(days="school")) == "School Days"
    assert al.clock("06:45") == "6:45 AM" and al.clock("00:05") == "12:05 AM" and al.clock("19:30") == "7:30 PM"


def test_school_days_follow_the_school(client, settings):
    """School Days: weekdays the alarm's kids have school. Not days off, not summer, not weekends."""
    setup(client)
    add_school(client, kids=["2"], first_day=(MON - timedelta(days=30)).isoformat(),
               last_day=(MON + timedelta(days=10)).isoformat())
    wed = MON + timedelta(days=2)
    client.post("/portal/school/1/days-off", data={"dates": [wed.isoformat()], "reason": "Snow day"})
    with db_for(settings) as db:
        a = add(db, days="school", names=["Sam"])
        days = [t.date() for t in al.occurrences(db, a, MON, 20, TZ)]
        # Mon, Tue, Thu, Fri; then the next week; then summer (after the last day) is quiet.
        assert days[:4] == [MON, MON + timedelta(days=1), MON + timedelta(days=3), MON + timedelta(days=4)]
        assert wed not in days and MON + timedelta(days=5) not in days
        assert max(days) <= MON + timedelta(days=10)
        # An alarm for nobody at a school rings on weekdays the school's kids have school.
        everyone = add(db, days="school")
        assert wed not in [t.date() for t in al.occurrences(db, everyone, MON, 6, TZ)]


def test_school_days_without_a_school_are_weekdays(client, settings):
    setup(client)
    with db_for(settings) as db:
        a = add(db, days="school", names=["Kim"])
        assert [t.date().weekday() for t in al.occurrences(db, a, MON, 6, TZ)] == [0, 1, 2, 3, 4]


def test_clock_changes(client, settings):
    """6:45 is 6:45 on both sides of a clock change; a time the clock skips rings just after."""
    setup(client)
    spring = date(2027, 3, 14)  # clocks go forward at 2:00
    with db_for(settings) as db:
        a = add(db, at_="06:45")
        before, on = al.occurrences(db, a, spring - timedelta(days=1), 1, TZ)
        assert (before.hour, before.minute, on.hour, on.minute) == (6, 45, 6, 45)
        assert before.astimezone(timezone.utc).hour == 11 and on.astimezone(timezone.utc).hour == 10
        skipped = al.local_moment(spring, "02:30", TZ)
        assert (skipped.hour, skipped.minute) == (3, 30)
        fall = date(2026, 11, 1)
        assert al.local_moment(fall, "06:45", TZ).astimezone(timezone.utc).hour == 11
        # Rings at 6:45 on the spring morning, not an hour off.
        assert al.plan(db, at(spring, "06:46")).ringing and not al.plan(db, at(spring, "05:46")).ringing


def test_ringing_snooze_and_im_up(client, settings):
    setup(client)
    with db_for(settings) as db:
        a = add(db, at_="06:45", names=["Sam"])
        p = al.plan(db, at(MON, "06:40"))
        assert not p.ringing and p.next_alarm[0] == at(MON, "06:45")
        assert [r["id"] for r in al.plan(db, at(MON, "06:45")).ringing] == [a.id]
        assert al.plan(db, at(MON, "06:54")).ringing and not al.plan(db, at(MON, "06:55")).ringing  # ten minutes
        # Snooze: quiet for five minutes, then rings again.
        al.snooze(a, at(MON, "06:47"))
        db.commit()
        assert not al.plan(db, at(MON, "06:50")).ringing
        assert al.plan(db, at(MON, "06:51")).next_alarm[0] == at(MON, "06:52")
        assert al.plan(db, at(MON, "06:53")).ringing
        # I'm Up: done for today, back tomorrow, and never rings twice.
        al.handle(a, at(MON, "06:53"))
        db.commit()
        assert not al.plan(db, at(MON, "06:54")).ringing
        assert al.plan(db, at(MON, "06:54")).next_alarm[0] == at(MON + timedelta(days=1), "06:45")
        assert al.plan(db, at(MON + timedelta(days=1), "06:45")).ringing


def test_skip_off_and_once(client, settings):
    setup(client)
    with db_for(settings) as db:
        a = add(db, at_="07:00")
        a.skip_on = MON
        db.commit()
        assert not al.plan(db, at(MON, "07:01")).ringing
        assert al.plan(db, at(MON, "06:00")).next_alarm[0] == at(MON + timedelta(days=1), "07:00")
        a.enabled = False
        db.commit()
        assert al.plan(db, at(MON, "06:00")).next_alarm is None
        once = add(db, at_="08:00", days="once", once_on=MON)
        assert al.plan(db, at(MON, "08:00")).ringing
        al.handle(once, at(MON, "08:01"))
        assert once.enabled is False


def test_quick_timers(client, settings):
    """Anyone can start one; it counts down on the circle, rings, and can be stopped."""
    setup(client)
    client.cookies.clear()  # the wall, locked
    assert client.post("/alarms/timer", data={"minutes": "10"}).json() == {"ok": True}
    assert client.post("/alarms/timer", data={"minutes": "999"}).status_code == 400
    state = client.get("/api/alarms").json()
    assert state["circle"]["state"] == "timer" and state["ring"] is None
    with db_for(settings) as db:
        t = db.query(AlarmTimer).one()
        t.ends_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()
    state = client.get("/api/alarms").json()
    assert state["circle"] == {"state": "ring", "text": "Now!"}
    assert state["ring"]["kind"] == "timer" and "Time&#39;s up!" in state["ring"]["html"] and 'data-ring="stop"' in state["ring"]["html"]
    assert client.post(f"/alarms/timer/{state['ring']['id']}/stop").json() == {"ok": True}
    assert client.get("/api/alarms").json() == {"circle": {"state": "off", "text": "Off"}, "ring": None}


def test_parents_set_alarms_kids_answer_them(client, settings):
    setup(client)
    form = {"hour": "6", "minute": "45", "ampm": "am", "pick": "☀️|Wake Up!", "days": "school",
            "member_ids": ["2", "3"], "sound": "bells", "next": "/week"}
    new = client.get("/portal/alarms/new?next=/week")
    assert new.status_code == 200 and "Save Alarm" in new.text and "data-step=\"hour\"" in new.text
    r = client.post("/portal/alarms/new", data=form, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/week"
    with db_for(settings) as db:
        a = db.query(Alarm).one()
        assert (a.at, a.icon, a.name, a.days, a.sound) == ("06:45", "☀️", "Wake Up!", "school", "bells")
        assert [m.name for m in a.members] == ["Sam", "Kim"]
    # Other name, picked days, PM.
    r = client.post("/portal/alarms/1/edit", data={**form, "pick": "other", "other": "Piano", "days": "custom",
                                            "weekday": ["1", "3"], "ampm": "pm", "hour": "12", "member_ids": []})
    with db_for(settings) as db:
        a = db.query(Alarm).one()
        assert (a.at, a.icon, a.name, a.days, a.members) == ("12:45", "⏰", "Piano", "1,3", [])
    bad = client.post("/portal/alarms/new", data={**form, "pick": "other", "other": "", "days": "custom"})
    assert bad.status_code == 400 and "Give the alarm a name." in bad.text and "Pick at least one day." in bad.text

    panel = client.get("/alarms/panel").text
    assert "Piano" in panel and "Tue, Thu" in panel and 'data-alarm-toggle="1"' in panel and "12:45<small> PM" in panel
    assert client.post("/portal/alarms/1/toggle").json() == {"ok": True, "enabled": False}

    # Locked: anyone can look, start timers and answer a ringing alarm; setting alarms asks for the passcode.
    client.cookies.clear()
    assert client.get("/alarms/panel").status_code == 200
    for url in ["/portal/alarms/new", "/portal/alarms/1/edit", "/portal/alarms"]:
        assert client.get(url, follow_redirects=False).headers["location"] == "/portal/unlock", url
    for url in ["/portal/alarms/1/toggle", "/portal/alarms/1/delete", "/portal/alarms/1/skip", "/portal/alarms/new"]:
        assert client.post(url, data=form, follow_redirects=False).headers["location"] == "/portal/unlock", url
    assert client.post("/alarms/1/snooze").json() == {"ok": True}
    with db_for(settings) as db:
        assert db.query(Alarm).one().enabled is False  # unchanged by the locked tries


def test_ringing_wall_and_kid_page_next(client, settings):
    setup(client)
    with db_for(settings) as db:
        now = datetime.now(TZ)
        start = now - timedelta(minutes=1)
        sam = db.query(Member).filter_by(name="Sam").one()
        sam.pet_kind, sam.pet_name = "bunny", "Clover"
        a = add(db, at_=start.strftime("%H:%M"), names=["Sam"])
        alarm_id = a.id
    if start.date() != now.date():
        return  # just after midnight: yesterday's minute; covered by the plan tests
    state = client.get("/api/alarms").json()
    ring = state["ring"]
    assert state["circle"]["state"] == "ring" and ring["kind"] == "alarm" and ring["sound"] == "rooster"
    assert "data-sound-locked" in ring["html"]  # "Tap Here to Turn On the Sound" while the browser keeps it quiet
    assert "data-test-sound" in client.get("/alarms/panel").text
    assert "Wake up, Sam!" in ring["html"] and "Clover says" in ring["html"] and "Snooze 5 min" in ring["html"]
    assert client.get("/api/alarms").json()["ring"]["key"] == ring["key"]  # the same ring, not a new one
    # A snooze shows its time on the circle, and rings again as a new ring (the wall answered the first).
    assert client.post(f"/alarms/{alarm_id}/snooze").json() == {"ok": True}
    state = client.get("/api/alarms").json()
    snoozed = (datetime.now(TZ) + al.SNOOZE).strftime("%H:%M")
    assert state["ring"] is None and state["circle"]["text"] == al.clock(snoozed)[:-3]
    with db_for(settings) as db:
        db.get(Alarm, alarm_id).snooze_until = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    again = client.get("/api/alarms").json()["ring"]
    assert again and again["key"] != ring["key"]
    # I'm Up with one kid opens their page next; the ring is gone and stays gone.
    assert client.post(f"/alarms/{alarm_id}/up").json() == {"ok": True, "go": "/people/2"}
    state = client.get("/api/alarms").json()
    assert state["ring"] is None and state["circle"]["state"] == "next"


def test_wall_shows_the_circle_and_pop_up(client):
    setup(client)
    page = client.get("/").text
    assert 'id="alarm-circle"' in page and 'id="alarm-pop"' in page and "js/alarms.js" in page
    assert 'id="ring-wall"' in page and "Tap to turn on sound" in page
    assert client.get("/week").text.count('id="alarm-circle"') == 1
    portal = client.get("/portal").text
    assert "/portal/alarms?next=/portal" in portal
