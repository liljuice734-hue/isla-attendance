import base64
import csv
import io
import threading
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient

from app.add_supervisor import save
from app.main import create_app
from app.security import OAEP, new_pin

ZONE = ZoneInfo("Africa/Lusaka")


def at(text):  # "4 08:00" is Monday 4 January 2027
    day, clock = text.split()
    return int(datetime.fromisoformat(f"2027-01-{int(day):02d}T{clock}").replace(tzinfo=ZONE).timestamp())


class World:
    def __init__(self, path):
        self.time = at("4 07:55")
        self.app = create_app(str(path), clock=lambda: self.time)
        self.a = self.app.state.attendance
        save(self.a.db, "Mary", "a-long-password")
        self.signed_in, self.office, self.phone = 0, TestClient(self.app), TestClient(self.app)
        self.phone.headers["Authorization"] = "Phone " + self.boss.post("/api/phones", json={"name": "Front door"}).json()["token"]
        self.key = serialization.load_der_public_key(base64.b64decode(self.phone.get("/api/board").json()["key"]))
        self.pins = {}

    @property
    def boss(self):
        """The supervisor, who signs in again when the test moves on by most of a day."""
        if self.time - self.signed_in > 9 * 3600:
            assert self.office.post("/api/sign-in", json={"name": "mary", "password": "a-long-password"}).status_code == 200
            self.signed_in = self.time
        return self.office

    def add(self, name="Ann", **more):
        made = self.boss.post("/api/people", json={"name": name, **more}).json()
        self.pins[made["id"]] = made["pin"]
        return made["id"]

    def punch(self, person, kind, when=None, waited=False, pin=None, id=None):
        id = id or str(uuid.uuid4())
        hidden = base64.b64encode(self.key.encrypt(f"{id}|{pin or self.pins[person]}".encode(), OAEP)).decode()
        return {"id": id, "person": person, "kind": kind, "at": when or self.time, "pin": hidden, "waited": waited}

    def send(self, *punches, sent_at=None):
        r = self.phone.post("/api/punches", json={"sent_at": sent_at or self.time, "punches": list(punches)})
        assert r.status_code == 200, r.text
        return [x["result"] for x in r.json()["results"]]

    def clock(self, person, kind, when):
        self.time = at(when)
        assert self.send(self.punch(person, kind)) == ["saved"]

    def row(self, person, day="2027-01-04"):
        return next(p for p in self.boss.get(f"/api/day?day={day}").json()["people"] if p["id"] == person)

    def check(self):
        return self.boss.get("/api/check").json()


@pytest.fixture
def w(tmp_path):
    return World(tmp_path / "t.db")


def wrong(w, person):
    return "0000" if w.pins[person] != "0000" else "1111"


def test_a_working_day(w):
    ann = w.add()
    w.clock(ann, "in", "4 07:58")
    assert w.row(ann)["state"] == "working" and w.phone.get("/api/board").json()["people"][0]["since"] == at("4 07:58")
    w.clock(ann, "out", "4 17:00")
    row = w.row(ann)
    assert (row["state"], row["minutes"], row["late"]) == ("done", 542, 0)


def test_late_absent_and_day_off(w):
    ann, ben, sun = w.add("Ann"), w.add("Ben"), w.add("Sun", days="7")
    w.time = at("4 08:04")
    assert w.row(ben)["state"] == "due"
    w.clock(ann, "in", "4 08:20")
    assert w.row(ann)["late"] == 20 and w.row(ben)["state"] == "absent" and w.row(sun)["state"] == "off"


def test_a_night_shift_counts_on_the_day_it_began(w):
    guard = w.add("Guard", starts="18:00")
    w.clock(guard, "in", "4 18:00")
    w.clock(guard, "out", "5 06:00")
    assert w.row(guard)["minutes"] == 720 and w.row(guard, "2027-01-05")["minutes"] == 0
    week = w.boss.get("/api/week?day=2027-01-06").json()["people"][0]
    assert [d["minutes"] for d in week["days"]] == [720, 0, 0, 0, 0, 0, 0]


def test_the_night_guard_is_still_shown_after_midnight(w):
    guard = w.add("Guard", starts="18:00")
    w.clock(guard, "in", "4 18:00")
    w.time = at("5 00:12")
    assert w.boss.get("/api/day?day=2027-01-05").json()["night"] == [{"name": "Guard", "since": at("4 18:00")}]
    assert w.boss.get("/api/day?day=2027-01-04").json()["night"] == []
    w.clock(guard, "out", "5 06:00")
    assert w.boss.get("/api/day?day=2027-01-05").json()["night"] == []


def test_a_shift_over_the_end_of_the_week_is_not_lost_or_counted_twice(w):
    guard = w.add("Guard", days="1234567")
    w.clock(guard, "in", "10 18:00")
    w.clock(guard, "out", "11 06:00")
    assert [w.boss.get(f"/api/week?day=2027-01-{d}").json()["people"][0]["minutes"] for d in (10, 11)] == [720, 0]
    assert w.check() == []


def test_the_same_clock_in_sent_again_counts_once(w):
    ann = w.add()
    p = w.punch(ann, "in")
    assert w.send(p) == ["saved"] and w.send({**p, "waited": True}) == ["saved"] and w.send({**p, "waited": True}, {**p, "waited": True}) == ["saved"] * 2
    assert len(w.boss.get(f"/api/history?person={ann}&day=2027-01-04").json()) == 1


def test_the_same_clock_in_arriving_at_the_same_moment(w):
    ann = w.add()
    p, out = w.punch(ann, "in", waited=True), []
    jobs = [threading.Thread(target=lambda: out.append(w.send(p))) for _ in range(8)]
    [j.start() for j in jobs]
    [j.join() for j in jobs]
    assert out == [["saved"]] * 8 and len(w.boss.get(f"/api/history?person={ann}&day=2027-01-04").json()) == 1


def test_with_internet_the_phone_cannot_choose_the_time(w):
    ann = w.add()
    w.time = at("4 09:30")
    w.send(w.punch(ann, "in", at("4 08:00")))
    assert w.row(ann)["late"] == 90


def test_waiting_times_keep_their_own_time(w):
    ann = w.add()
    day = [w.punch(ann, "out", at("4 17:00"), True), w.punch(ann, "in", at("4 08:00"), True)]
    w.time = at("5 09:00")
    assert w.send(*day) == ["saved"] * 2
    assert w.row(ann)["minutes"] == 540 and w.check() == []


def test_a_wrong_phone_clock_is_corrected_and_shown(w):
    ann = w.add()
    p = w.punch(ann, "in", at("4 08:00") + 7200, True)  # the phone is 2 hours fast
    w.time = at("4 10:00")
    w.send(p, sent_at=at("4 12:00"))
    c = w.check()
    assert c[0]["at"] == at("4 08:00") and "clock" in c[0]["why"] and w.row(ann)["minutes"] == 0
    assert w.boss.post(f"/api/times/{c[0]['id']}", json={"count": True, "reason": "I saw her arrive"}).status_code == 200
    assert w.row(ann)["minutes"] == 120 and w.check() == []
    assert w.boss.post(f"/api/times/{c[0]['id']}", json={"count": True, "reason": "again"}).status_code == 409


@pytest.mark.parametrize(("when", "why"), [("4 11:00", "future"), ("old", "7 days")])
def test_strange_waiting_times_wait_for_the_supervisor(w, when, why):
    ann = w.add()
    w.time = at("4 10:00")
    w.send(w.punch(ann, "in", w.time - 8 * 86400 if when == "old" else at(when), True))
    assert why in w.check()[0]["why"]


def test_a_wrong_pin_is_refused_at_once_but_kept_when_it_waited(w):
    ann = w.add()
    assert w.send(w.punch(ann, "in", pin=wrong(w, ann))) == ["wrong_pin"] and w.check() == []
    assert w.send(w.punch(ann, "in", waited=True, pin=wrong(w, ann))) == ["saved"]  # the phone learns nothing
    assert "PIN" in w.check()[0]["why"] and w.row(ann)["shifts"] == []


def test_five_wrong_pins_stop_guessing(w):
    ann, ben = w.add("Ann"), w.add("Ben")
    got = [w.send(w.punch(ann, "in", pin=wrong(w, ann)))[0] for _ in range(5)]
    assert got == ["wrong_pin"] * 4 + ["locked"] and w.send(w.punch(ann, "in")) == ["locked"]
    assert w.send(w.punch(ben, "in")) == ["saved"]
    w.send(w.punch(ann, "in", waited=True))
    assert "too many" in w.check()[0]["why"]
    w.time += 301
    assert w.send(w.punch(ann, "in")) == ["saved"]


def test_waiting_guesses_also_count_as_guesses(w):
    ann = w.add()
    w.send(*[w.punch(ann, "in", waited=True, pin=wrong(w, ann)) for _ in range(5)])
    assert w.send(w.punch(ann, "in")) == ["locked"]


def test_a_hidden_pin_works_for_one_clock_in_only(w):
    ann = w.add()
    p = w.punch(ann, "in")
    assert w.send({**p, "id": str(uuid.uuid4())}) == ["wrong_pin"] and w.send({**p, "pin": "AAAA"}) == ["wrong_pin"]
    assert w.pins[ann] not in p["pin"]


def test_pressed_twice(w):
    ann = w.add()
    w.send(w.punch(ann, "in"))
    w.time += 20
    assert w.send(w.punch(ann, "in")) == ["saved"]
    assert len(w.boss.get(f"/api/history?person={ann}&day=2027-01-04").json()) == 1


def test_forgot_to_clock_out_is_corrected_with_a_reason(w):
    ann = w.add()
    w.clock(ann, "in", "4 08:00")
    w.time = at("5 09:00")
    assert w.check()[0]["type"] == "no_out" and w.row(ann)["state"] == "check"
    fix = {"person": ann, "kind": "out", "day": "2027-01-04", "time": "17:00", "reason": "  "}
    assert w.boss.post("/api/times", json=fix).status_code == 422
    assert w.boss.post("/api/times", json={**fix, "reason": "Forgot"}).status_code == 201
    assert w.boss.post("/api/times", json={**fix, "reason": "Forgot"}).status_code == 409
    assert w.row(ann)["minutes"] == 540 and w.check() == []
    last = w.boss.get(f"/api/history?person={ann}&day=2027-01-04").json()[-1]
    assert (last["changed_by"], last["reason"]) == ("Mary", "Forgot")


def test_a_time_that_does_not_count_stays_in_the_history(w):
    ann = w.add()
    w.clock(ann, "in", "4 08:00")
    one = w.boss.get(f"/api/history?person={ann}&day=2027-01-04").json()[0]
    assert w.boss.post(f"/api/times/{one['id']}", json={"count": False, "reason": "Not her"}).status_code == 200
    after = w.boss.get(f"/api/history?person={ann}&day=2027-01-04").json()
    assert after[0]["state"] == "removed" and after[0]["at"] == one["at"] and w.row(ann)["shifts"] == []


def test_a_future_time_cannot_be_added(w):
    ann = w.add()
    assert w.boss.post("/api/times", json={"person": ann, "kind": "in", "day": "2027-01-05", "time": "08:00", "reason": "early"}).status_code == 422


def test_someone_who_left(w):
    ann = w.add()
    w.clock(ann, "in", "4 08:00")
    waiting = w.punch(ann, "out", waited=True)
    w.boss.patch(f"/api/people/{ann}", json={"active": False})
    assert w.phone.get("/api/board").json()["people"] == [] and w.send(w.punch(ann, "out")) == ["unknown"]
    w.send(waiting)
    assert any("no longer" in c.get("why", "") for c in w.check()) and w.row(ann)["name"] == "Ann"


def test_pins(w):
    ann = w.add()
    old = w.pins[ann]
    while (new := w.boss.post(f"/api/people/{ann}/pin").json()["pin"]) == old:
        pass
    assert w.send(w.punch(ann, "in")) == ["wrong_pin"]
    w.pins[ann] = new
    assert w.send(w.punch(ann, "in")) == ["saved"]
    made = {new_pin() for _ in range(3000)}
    assert not made & {"1234", "4321", "0000", "1111", "1212", "9012", "7890"} and all(len(p) == 4 for p in made)
    with w.a.db.read() as c:
        assert new not in str([tuple(r) for r in c.execute("SELECT * FROM people")])


def test_who_may_see_what(w):
    w.add()
    stranger = TestClient(w.app)
    for path in ("me", "day?day=2027-01-04", "week?day=2027-01-04", "week.csv?day=2027-01-04", "check", "history?person=1&day=2027-01-04", "people", "phones", "board"):
        assert stranger.get(f"/api/{path}").status_code == 401, path
        assert (w.phone.get(f"/api/{path}").status_code == 200) == (path == "board"), path
    assert stranger.post("/api/people", json={"name": "X"}).status_code == 401 and w.phone.post("/api/people", json={"name": "X"}).status_code == 401
    assert "pin" not in w.boss.get("/api/people").json()[0]


def test_a_removed_phone_stops_working(w):
    w.boss.delete(f"/api/phones/{w.boss.get('/api/phones').json()[0]['id']}")
    assert w.phone.get("/api/board").status_code == 401


def test_signing_in_and_out(w):
    c = TestClient(w.app)
    for n in range(5):
        assert c.post("/api/sign-in", json={"name": "Mary", "password": f"no{n}"}).status_code == 401
    assert c.post("/api/sign-in", json={"name": "Mary", "password": "a-long-password"}).status_code == 429
    assert w.boss.post("/api/sign-out").status_code == 200 and w.boss.get("/api/me").status_code == 401


def test_a_new_password_ends_old_sign_ins_and_time_does_too(w):
    assert w.boss.get("/api/me").status_code == 200
    save(w.a.db, "Mary", "another-password")
    assert w.boss.get("/api/me").status_code == 401
    assert w.boss.post("/api/sign-in", json={"name": "Mary", "password": "another-password"}).status_code == 200
    w.time += 10 * 3600 + 1
    assert w.office.get("/api/me").status_code == 401


def test_other_websites_cannot_send_changes(w):
    assert w.boss.post("/api/people", json={"name": "X"}, headers={"Origin": "https://elsewhere.example"}).status_code == 403


def test_the_excel_file(w):
    ann = w.add("=HYPERLINK(1)")
    w.clock(ann, "in", "4 08:00")
    w.clock(ann, "out", "4 16:30")
    w.clock(ann, "in", "5 08:00")
    w.time = at("6 12:00")
    rows = list(csv.reader(io.StringIO(w.boss.get("/api/week.csv?day=2027-01-06").text.removeprefix("\ufeff"))))
    assert rows[1] == ["'=HYPERLINK(1)", "8.50", "0.00", "0.00", "0.00", "0.00", "0.00", "0.00", "8.50", "A clock time is missing"]


def test_bad_input(w):
    ann = w.add()
    for body in ({"name": ""}, {"name": "B", "starts": "25:00"}, {"name": "B", "days": "8"}, {"name": "B", "x": 1}, {"name": "ann"}):
        assert w.boss.post("/api/people", json=body).status_code in (409, 422), body
    assert w.boss.patch(f"/api/people/{ann}", json={"name": None}).status_code == 422 and w.boss.patch(f"/api/people/{ann}", json={}).status_code == 422
    assert w.boss.get("/api/day?day=hello").status_code == 422


def test_it_remembers_after_a_restart(w, tmp_path):
    ann = w.add()
    p = w.punch(ann, "in", waited=True)
    again = create_app(str(tmp_path / "t.db"), clock=lambda: w.time)
    r = TestClient(again).post("/api/punches", json={"sent_at": w.time, "punches": [p]}, headers=dict(w.phone.headers))
    assert r.json()["results"][0]["result"] == "saved" and again.state.attendance.to_check() == []
