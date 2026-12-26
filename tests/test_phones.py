"""Connecting phones, PINs, disconnecting, and syncing changes both ways."""

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import phones as P
from tests.test_chores import CODE, add_chore, balance, family, rows, today, unlock  # noqa: F401 (fixture)

PIN = "4826"


@pytest.fixture(autouse=True)
def home_network(monkeypatch):
    monkeypatch.setattr(P, "lan_address", lambda: "192.168.1.20")


class FakePhone:
    """What the phone app does, without the phone."""

    def __init__(self, client, token, snapshot):
        self.client, self.token, self.snap = client, token, snapshot

    @property
    def headers(self):
        return {"Authorization": f"Bearer {self.token}"}

    def post(self, path, **body):
        return self.client.post(f"/api/phone/{path}", json=body, headers=self.headers)

    def op(self, type_, at=None, **fields):
        at = at or datetime.now(timezone.utc)
        return {"id": str(uuid.uuid4()), "type": type_, "at": at.isoformat(), "by": self.snap["me"], **fields}

    def sync(self, *ops, clock=None):
        r = self.post("sync", now=(clock or datetime.now(timezone.utc)).isoformat(), stamp=self.snap["stamp"], ops=list(ops))
        assert r.status_code == 200, r.text
        data = r.json()
        self.snap = data["snapshot"] or self.snap
        return data["answers"]

    def chore(self, title, member_id, day=None):
        day = (day or today()).isoformat()
        return next(c for c in self.snap["chores"][day] if c["title"] == title and c["member_id"] == member_id)

    def event(self, title):
        return next(e for e in self.snap["events"] if e["title"] == title)


def new_code(client, settings, member_id):
    r = client.post("/portal/phones/new", data={"member_id": member_id}, follow_redirects=False)
    code_id = int(r.headers["location"].rsplit("/", 1)[1])
    secret, number = rows(settings, "SELECT secret, number FROM pair_code WHERE id = ?", code_id)[0]
    return code_id, secret, number


def connect(client, settings, member_id, pin=PIN):
    _, secret, _ = new_code(client, settings, member_id)
    r = client.post("/api/phone/connect", json={"secret": secret, "pin": pin, "device": "Pixel"})
    assert r.status_code == 200, r.text
    return FakePhone(client, r.json()["token"], r.json()["snapshot"])


def ref(chore):
    return {k: chore[k] for k in ("chore_id", "day", "member_id")}


def event_fields(event, **changes):
    keys = ("title", "location", "notes", "all_day", "start_date", "start_time", "end_date", "end_time", "member_ids")
    return {**{k: event[k] for k in keys}, "event_id": event["id"], "occ": event["occ"], "seen": event["edited"], **changes}


def add_event(client, title="Piano", **fields):
    d = today().isoformat()
    client.post("/events/new", data={"title": title, "start_date": d, "start_time": "15:00", "end_date": d,
                                     "end_time": "16:00", **fields})


# ---------- The Phones page ----------


def test_only_parents_can_open_the_pages(client, family):
    client.post("/portal/lock")
    for path in ("/portal/phones", "/portal/phones/new"):
        assert client.get(path, follow_redirects=False).headers["location"] == "/portal/unlock"
    r = client.post("/portal/phones/new", data={"member_id": family["Sam"]}, follow_redirects=False)
    assert r.headers["location"] == "/portal/unlock"


def test_connecting_step_by_step(client, settings, family):
    assert "No phones connected yet" in client.get("/portal/phones").text
    assert "Sam" in client.get("/portal/phones/new").text
    code_id, secret, number = new_code(client, settings, family["Sam"])
    page = client.get(f"/portal/phones/connect/{code_id}").text
    assert "<svg" in page and "192.168.1.20" in page and f"{number[:3]} {number[3:]}" in page

    found = client.post("/api/phone/code", json={"secret": secret}).json()
    assert found["member"]["name"] == "Sam" and found["need"] == "new_pin"
    assert client.get(f"/portal/phones/connect/{code_id}/state").json() == {"state": "found"}

    r = client.post("/api/phone/connect", json={"secret": secret, "pin": PIN, "device": "Pixel"}).json()
    assert r["snapshot"]["me"] == family["Sam"]
    assert client.get(f"/portal/phones/connect/{code_id}/state").json() == {"state": "done"}
    assert "Sam's phone" in client.get("/portal/phones").text
    assert "1 connected" in client.get("/portal/app").text


def test_a_code_works_once_and_runs_out(client, settings, family):
    _, secret, _ = new_code(client, settings, family["Sam"])
    body = {"secret": secret, "pin": PIN}
    assert client.post("/api/phone/connect", json=body).status_code == 200
    assert client.post("/api/phone/connect", json=body).status_code == 400

    code_id, secret, _ = new_code(client, settings, family["Sam"])
    with client.app.state.session_factory() as db:
        from app.models import PairCode
        db.get(PairCode, code_id).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    assert "ran out" in client.post("/api/phone/code", json={"secret": secret}).json()["detail"]["message"]
    assert "That Code Ran Out" in client.get(f"/portal/phones/connect/{code_id}").text


def test_typed_numbers_cant_be_guessed(client, settings, family):
    _, _, number = new_code(client, settings, family["Sam"])
    assert client.post("/api/phone/code", json={"number": f"{number[:3]} {number[3:]}"}).status_code == 200
    wrong = "000000" if number != "000000" else "111111"
    for _ in range(P.MAX_WRONG_NUMBERS):
        assert client.post("/api/phone/code", json={"number": wrong}).status_code == 400
    assert client.post("/api/phone/code", json={"number": number}).status_code == 400


def test_a_parent_needs_their_own_passcode(client, settings, family):
    _, secret, _ = new_code(client, settings, family["Alex"])
    assert client.post("/api/phone/code", json={"secret": secret}).json()["need"] == "passcode"
    r = client.post("/api/phone/connect", json={"secret": secret, "pin": "1357"})
    assert r.status_code == 403 and "Wrong passcode" in r.json()["detail"]["message"]
    assert client.post("/api/phone/connect", json={"secret": secret, "pin": CODE}).status_code == 200


def test_easy_pins_are_refused_and_the_code_still_works(client, settings, family):
    _, secret, _ = new_code(client, settings, family["Sam"])
    for pin in ("1234", "12", "48261", ""):
        assert client.post("/api/phone/connect", json={"secret": secret, "pin": pin}).status_code == 400
    assert client.post("/api/phone/connect", json={"secret": secret, "pin": PIN}).status_code == 200


# ---------- Who can do what ----------


def test_the_api_needs_a_connected_phone(client, family):
    nobody = FakePhone(client, "made-up", {"me": 1, "stamp": ""})
    assert nobody.post("sync", now=datetime.now(timezone.utc).isoformat()).status_code == 401
    assert client.post("/api/phone/switch", json={"member_id": 1, "pin": CODE}).status_code == 401


def test_a_kids_pin_doesnt_open_parents(client, settings, family):
    connect(client, settings, family["Sam"])
    client.post("/portal/lock")
    client.post(f"/portal/unlock/{family['Sam']}", data={"passcode": PIN})
    assert client.get("/portal", follow_redirects=False).headers["location"] == "/portal/unlock"


def test_switching_people_needs_their_pin(client, settings, family):
    phone = connect(client, settings, family["Sam"])
    r = phone.post("switch", member_id=family["Kim"], pin="1111")
    assert r.status_code == 400 and "doesn't have a PIN" in r.json()["detail"]["message"]
    client.post(f"/portal/members/{family['Kim']}/pin", data={"pin": "7391"})
    assert phone.post("switch", member_id=family["Kim"], pin="1111").status_code == 403
    assert phone.post("switch", member_id=family["Kim"], pin="7391").json()["snapshot"]["me"] == family["Kim"]
    assert "Kim is using it" in client.get("/portal/phones").text
    assert phone.post("switch", member_id=family["Alex"], pin="7391").status_code == 403


def test_wrong_pins_lock_for_a_while(client, settings, family):
    phone = connect(client, settings, family["Sam"])
    codes = [phone.post("switch", member_id=family["Alex"], pin="9999").status_code for _ in range(6)]
    assert codes[-1] == 429
    assert phone.post("switch", member_id=family["Alex"], pin=CODE).status_code == 429


def test_a_parent_clears_a_forgotten_pin(client, settings, family):
    phone = connect(client, settings, family["Sam"])
    assert phone.post("pin", pin="7391").status_code == 400  # has one
    client.post(f"/portal/members/{family['Sam']}/pin", data={"clear": "1"})
    phone.sync()
    assert phone.snap["needs_pin"]
    assert phone.post("pin", pin="1111").status_code == 400
    assert not phone.post("pin", pin="7391").json()["snapshot"]["needs_pin"]


def test_kids_cant_do_parent_things(client, settings, family):
    add_chore(client, assignee_ids=str(family["Kim"]))
    phone = connect(client, settings, family["Sam"])
    kims = ref(phone.chore("Feed the dog", family["Kim"]))
    answers = phone.sync(phone.op("chore.done", **kims), phone.op("chore.approve", **kims),
                         {**phone.op("chore.approve", **kims), "by": family["Alex"]})
    assert [a["ok"] for a in answers] == [False, False, False]
    assert phone.snap["approvals"] == []
    add_event(client, "Kim's recital", member_ids=str(family["Kim"]))
    phone.sync()
    assert not phone.sync(phone.op("event.delete", event_id=phone.event("Kim's recital")["id"]))[0]["ok"]


def test_private_things_are_not_sent(client, settings, family):
    with client.app.state.session_factory() as db:
        from app.models import Member
        db.get(Member, family["Sam"]).care_notes = "Peanut allergy"
        db.commit()
    phone = connect(client, settings, family["Kim"])
    text = str(phone.snap)
    assert "Peanut" not in text and "hash" not in text and "argon2" not in text


# ---------- Disconnecting ----------


def test_a_lost_phone_is_told_to_erase_itself(client, settings, family):
    phone = connect(client, settings, family["Sam"])
    phone_id = rows(settings, "SELECT id FROM phone")[0][0]
    client.post(f"/portal/phones/{phone_id}/disconnect")
    r = phone.post("sync", now=datetime.now(timezone.utc).isoformat())
    assert r.status_code == 410 and r.json()["detail"]["code"] == "erase"
    assert "not erased yet" in client.get("/portal/phones").text
    phone.post("erased")
    assert "No phones connected yet" in client.get("/portal/phones").text


def test_removing_someone_disconnects_their_phone(client, settings, family):
    sams, kims = connect(client, settings, family["Sam"]), connect(client, settings, family["Kim"], "7391")
    assert kims.post("switch", member_id=family["Sam"], pin=PIN).status_code == 200
    client.post(f"/portal/members/{family['Sam']}/remove")
    now = datetime.now(timezone.utc).isoformat()
    assert sams.post("sync", now=now).status_code == 410
    assert kims.post("sync", now=now).json()["snapshot"]["me"] is None  # asks who's using it
    assert kims.post("switch", member_id=family["Kim"], pin="7391").status_code == 200


# ---------- Syncing ----------


def test_nothing_new_sends_no_copy(client, settings, family):
    phone = connect(client, settings, family["Sam"])
    phone.sync()
    r = phone.post("sync", now=datetime.now(timezone.utc).isoformat(), stamp=phone.snap["stamp"]).json()
    assert r["snapshot"] is None and r["urls"][0].startswith("http://192.168.1.20:")
    add_event(client)
    phone.sync()
    assert phone.event("Piano")["start_time"] == "15:00"


def test_a_chore_done_away_from_home_is_approved_and_paid_once(client, settings, family):
    add_chore(client, assignee_ids=str(family["Sam"]))
    sams, moms = connect(client, settings, family["Sam"]), connect(client, settings, family["Alex"], CODE)
    done = sams.op("chore.done", **ref(sams.chore("Feed the dog", family["Sam"])))
    assert sams.sync(done)[0]["ok"]
    assert sams.sync(done)[0]["ok"]  # the answer got lost: sent again
    assert balance(settings, family["Sam"]) == 0  # waiting for a parent

    moms.sync()
    assert [a["title"] for a in moms.snap["approvals"]] == ["Feed the dog"]
    approve = [moms.op("chore.approve", **ref(moms.snap["approvals"][0])) for _ in range(2)]
    moms.sync(*approve)
    assert balance(settings, family["Sam"]) == 150
    assert "already approved" in sams.sync(sams.op("chore.undo", **ref(sams.chore("Feed the dog", family["Sam"]))))[0]["note"]


def test_a_chore_from_a_day_nobody_opened_the_wall(client, settings, family):
    add_chore(client, assignee_ids=str(family["Sam"]))
    phone = connect(client, settings, family["Sam"])
    chore = ref(phone.chore("Feed the dog", family["Sam"]))
    yesterday = {**chore, "day": (today() - timedelta(days=1)).isoformat()}
    tomorrow = {**chore, "day": (today() + timedelta(days=1)).isoformat()}
    ancient = {**chore, "day": "2020-01-01"}
    answers = phone.sync(*(phone.op("chore.done", **c) for c in (yesterday, tomorrow, ancient)))
    assert [a["ok"] for a in answers] == [True, False, False]


def test_two_kids_claim_the_same_open_job(client, settings, family):
    add_chore(client, title="Rake leaves")
    sams, kims = connect(client, settings, family["Sam"]), connect(client, settings, family["Kim"], "7391")
    job = ref(sams.chore("Rake leaves", None))
    sams.sync(sams.op("chore.done", **job))
    answer = kims.sync(kims.op("chore.done", **job))[0]
    assert answer["note"].startswith("Sam already did")
    assert not kims.sync(kims.op("chore.undo", **job))[0]["ok"]
    assert kims.chore("Rake leaves", None)["done_by"] == family["Sam"]


def test_phone_and_wall_make_the_same_list_of_chores(client, settings, family):
    add_chore(client, assignee_ids=str(family["Sam"]))
    add_chore(client, title="Trash", schedule="once", due_date=(today() + timedelta(days=3)).isoformat())
    phone = connect(client, settings, family["Sam"])
    assert len(phone.snap["chores"]) == 14
    assert [d for d, c in phone.snap["chores"].items() if any(x["title"] == "Trash" for x in c)] == \
        [(today() + timedelta(days=3)).isoformat()]


def test_ticking_a_routine_twice_leaves_it_ticked(client, settings, family):
    client.post("/portal/routines/steps/new", data={"title": "Brush teeth", "periods": ["morning"], "member_ids": [family["Sam"]]})
    if not rows(settings, "SELECT id FROM routine_step"):
        with client.app.state.session_factory() as db:
            from app.models import Household, Member, RoutineStep
            db.add(RoutineStep(household_id=db.query(Household).first().id, title="Brush teeth", period="morning",
                               members=[db.get(Member, family["Sam"])]))
            db.commit()
    phone = connect(client, settings, family["Sam"])
    routine = phone.snap["routines"][today().isoformat()][0]
    fields = {"step_id": routine["steps"][0]["id"], "member_id": family["Sam"], "day": today().isoformat(), "period": "morning"}
    phone.sync(phone.op("routine.tick", done=True, **fields), phone.op("routine.tick", done=True, **fields))
    assert phone.snap["routines"][today().isoformat()][0]["steps"][0]["done"]
    phone.sync(phone.op("routine.tick", done=False, **fields))
    assert not phone.snap["routines"][today().isoformat()][0]["steps"][0]["done"]


def test_lists_work_with_items_the_phone_added_itself(client, settings, family):
    phone = connect(client, settings, family["Sam"])
    groceries = phone.snap["lists"][0]
    add = phone.op("list.add", list_id=groceries["id"], text="Milk")
    answers = phone.sync(add, phone.op("list.check", item_id=f"op:{add['id']}", done=True))
    assert all(a["ok"] for a in answers)
    item = next(i for i in phone.snap["lists"][0]["items"] if i["text"] == "Milk")
    assert item["done"] and item["id"] == answers[0]["ref"]
    phone.sync(phone.op("list.remove", item_id=item["id"]), phone.op("list.check", item_id=item["id"], done=False))
    assert not any(i["text"] == "Milk" for i in phone.snap["lists"][0]["items"])


def test_an_event_added_then_changed_before_syncing(client, settings, family):
    phone = connect(client, settings, family["Sam"])
    d = today().isoformat()
    fields = {"title": "Soccer", "start_date": d, "start_time": "16:00", "end_date": d, "end_time": "17:00",
              "member_ids": [family["Sam"]]}
    add = phone.op("event.add", **fields)
    phone.sync(add, phone.op("event.edit", event_id=f"op:{add['id']}", **{**fields, "title": "Soccer finals"}))
    assert phone.event("Soccer finals")["member_ids"] == [family["Sam"]]
    assert "Soccer finals" in client.get(f"/day/{d}").text
    kims = {**fields, "member_ids": [family["Kim"]]}
    assert not phone.sync(phone.op("event.add", **kims))[0]["ok"]
    assert not phone.sync(phone.op("event.add", **{**fields, "end_time": "15:00"}))[0]["ok"]


def test_the_newest_change_to_an_event_wins(client, settings, family):
    add_event(client)
    sams, moms = connect(client, settings, family["Sam"]), connect(client, settings, family["Alex"], CODE)
    seen = event_fields(sams.event("Piano"))
    now = datetime.now(timezone.utc)
    older = sams.op("event.edit", at=now + timedelta(milliseconds=1), **{**seen, "title": "Sam's title"})
    newer = moms.op("event.edit", at=now + timedelta(milliseconds=50), **{**seen, "title": "Mom's title"})
    import time
    time.sleep(0.1)
    assert moms.sync(newer)[0] == {"id": newer["id"], "ok": True}
    assert "newest one was kept" in sams.sync(older)[0]["note"]
    assert sams.event("Mom's title")

    late = sams.op("event.edit", **{**seen, "title": "Sam again"})  # hadn't seen Mom's, but is newer
    assert "Yours was newer" in sams.sync(late)[0]["note"]
    assert sams.event("Sam again")


def test_a_phone_with_the_wrong_time_is_allowed_for(client, settings, family):
    add_event(client)
    phone = connect(client, settings, family["Sam"])
    seen = {**event_fields(phone.event("Piano")), "seen": "something older"}
    slow = datetime.now(timezone.utc) - timedelta(hours=3)
    assert "newer" in phone.sync(phone.op("event.edit", at=slow, **{**seen, "title": "Mine"}), clock=slow)[0]["note"]
    assert phone.event("Mine")


def test_deleting_and_editing_a_deleted_event(client, settings, family):
    add_event(client)
    phone = connect(client, settings, family["Sam"])
    seen = event_fields(phone.event("Piano"))
    phone.sync(phone.op("event.delete", event_id=seen["event_id"], seen=seen["seen"]))
    assert not any(e["title"] == "Piano" for e in phone.snap["events"])
    assert "was deleted" in phone.sync(phone.op("event.edit", **seen))[0]["note"]


def test_one_time_of_a_repeating_event(client, settings, family):
    add_event(client, repeat="daily")
    phone = connect(client, settings, family["Sam"])
    times = [e for e in phone.snap["events"] if e["title"] == "Piano"]
    assert len(times) > 100 and times[0]["repeats"] == "Every day"
    phone.sync(phone.op("event.edit", scope="one", **event_fields(times[1], title="Piano recital")))
    assert len([e for e in phone.snap["events"] if e["title"] == "Piano"]) == len(times) - 1
    assert phone.event("Piano recital")["start_date"] == times[1]["start_date"]
    left = phone.event("Piano")
    phone.sync(phone.op("event.edit", scope="all", **event_fields(left, title="Violin")))
    assert len([e for e in phone.snap["events"] if e["title"] == "Violin"]) == len(times) - 1  # still repeats


def test_pets_and_stars(client, settings, family):
    add_chore(client, assignee_ids=str(family["Sam"]), stars="5")
    phone = connect(client, settings, family["Sam"])
    phone.sync(phone.op("pet.pick", kind="puppy"))
    answer = phone.sync(phone.op("pet.buy", item="crown"))[0]
    assert not answer["ok"] and "Crown wasn't bought" in answer["note"]
    phone.sync(phone.op("chore.done", **ref(phone.chore("Feed the dog", family["Sam"]))))
    sam = next(m for m in phone.snap["members"] if m["id"] == family["Sam"])
    assert sam["pet"]["kind"] == "puppy" and sam["pet"]["stars"] >= 1
    parents = connect(client, settings, family["Alex"], CODE)
    assert not parents.sync(parents.op("pet.pick", kind="fish"))[0]["ok"]


def test_a_broken_change_doesnt_stop_the_rest(client, settings, family):
    phone = connect(client, settings, family["Sam"])
    list_id = phone.snap["lists"][0]["id"]
    answers = phone.sync(phone.op("no.such.thing"), phone.op("chore.done", chore_id="x"), {"id": "short"},
                         phone.op("list.add", list_id=list_id, text="Eggs"))
    assert [a["ok"] for a in answers] == [False, False, False, True]


def test_the_qr_code_holds_the_address_and_secret(client, settings, family, monkeypatch):
    made = []
    real = P.segno.make
    monkeypatch.setattr(P.segno, "make", lambda link, **kw: made.append(link) or real(link, **kw))
    code_id, secret, _ = new_code(client, settings, family["Sam"])
    client.get(f"/portal/phones/connect/{code_id}")
    assert made[0].startswith(f"familycalendar://connect?k={secret}&u=http%3A%2F%2F192.168.1.20%3A")
