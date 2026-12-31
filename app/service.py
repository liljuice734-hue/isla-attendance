"""The rules of the app."""

import csv
import io
import re
import secrets
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.db import Database
from app.security import PinKey, digest, hash_secret, matches, new_pin
from app.shifts import LONGEST, pair

GRACE, TRIES, WAIT = 5 * 60, 5, 5 * 60  # late after 5 minutes; 5 wrong PINs, then wait 5 minutes
CLOCK_OFF, OLDEST = 120, 7 * 86400
WHY = {"pin": "The PIN was wrong", "clock": "The phone's clock was wrong", "old": "It arrived more than 7 days late", "future": "The time is in the future", "left": "This person was no longer on the list", "tries": "There were too many wrong PINs"}


class Problem(Exception):
    def __init__(self, status: int, text: str):
        self.status, self.text = status, text
        super().__init__(text)


class Attendance:
    def __init__(self, db: Database, zone: str, clock):
        self.db, self.zone, self.clock, self.wrong = db, ZoneInfo(zone), clock, {}
        with db.change() as c:
            if not (saved := c.execute("SELECT value FROM settings WHERE name = 'key'").fetchone()):
                self.key = PinKey()
                c.execute("INSERT INTO settings VALUES ('key', ?)", (self.key.pem,))
            else:
                self.key = PinKey(saved["value"])

    def now(self) -> int:
        return int(self.clock())

    def local(self, at: int) -> datetime:
        return datetime.fromtimestamp(at, self.zone)

    def moment(self, day: str, time: str) -> int:
        try:
            if not re.fullmatch(r"\d\d:\d\d", time):
                raise ValueError
            return int(datetime.fromisoformat(f"{day}T{time}").replace(tzinfo=self.zone).timestamp())
        except ValueError:
            raise Problem(422, "Enter a date and a time") from None

    def day_start(self, day: date) -> int:
        return int(datetime(day.year, day.month, day.day, tzinfo=self.zone).timestamp())

    # --- signing in and phones

    def sign_in(self, name: str, password: str) -> str:
        key = f"supervisor {name.strip().lower()}"
        self._may_try(key)
        with self.db.change() as c:
            found = c.execute("SELECT * FROM supervisors WHERE name = ?", (name.strip(),)).fetchone()
            if not matches(password, found["password"] if found else "00$00"):
                self._was_wrong(key)
                raise Problem(401, "The name or password is wrong")
            self.wrong.pop(key, None)
            token = secrets.token_urlsafe(32)
            c.execute("DELETE FROM sessions WHERE ends < ?", (self.now(),))
            c.execute("INSERT INTO sessions VALUES (?, ?, ?)", (digest(token), found["id"], self.now() + 10 * 3600))
        return token

    def supervisor(self, token: str | None) -> str:
        with self.db.read() as c:
            found = c.execute("SELECT s.name FROM sessions JOIN supervisors s ON s.id = supervisor WHERE token = ? AND ends > ?", (digest(token or ""), self.now())).fetchone()
        if not found:
            raise Problem(401, "Please sign in")
        return found["name"]

    def sign_out(self, token: str | None) -> None:
        with self.db.change() as c:
            c.execute("DELETE FROM sessions WHERE token = ?", (digest(token or ""),))

    def phone(self, token: str) -> int:
        with self.db.change() as c:
            found = c.execute("UPDATE phones SET seen = ? WHERE token = ? AND removed IS NULL RETURNING id", (self.now(), digest(token))).fetchone()
        if not found:
            raise Problem(401, "This phone is not set up")
        return found["id"]

    def add_phone(self, name: str) -> dict:
        token = secrets.token_urlsafe(32)
        with self.db.change() as c:
            c.execute("INSERT INTO phones (name, token, added) VALUES (?, ?, ?)", (name, digest(token), self.now()))
        return {"token": token}

    def phones(self) -> list[dict]:
        with self.db.read() as c:
            return [dict(r) for r in c.execute("SELECT id, name, added, seen FROM phones WHERE removed IS NULL ORDER BY name")]

    def remove_phone(self, phone: int) -> None:
        with self.db.change() as c:
            if not c.execute("UPDATE phones SET removed = ? WHERE id = ? AND removed IS NULL", (self.now(), phone)).rowcount:
                raise Problem(404, "This phone was already removed")

    # --- too many wrong tries

    def _locked(self, key) -> int:
        count, until = self.wrong.get(key, (0, 0))
        return max(0, until - self.now()) if count >= TRIES else 0

    def _may_try(self, key) -> None:
        if wait := self._locked(key):
            raise Problem(429, f"Too many wrong tries. Wait {wait // 60 + 1} minutes")

    def _was_wrong(self, key) -> None:
        count, until = self.wrong.get(key, (0, 0))
        self.wrong[key] = ((0 if count and until < self.now() else count) + 1, self.now() + WAIT)

    # --- clocking

    def _shifts(self, c: sqlite3.Connection, start: int, end: int) -> dict[int, list]:
        rows = c.execute("SELECT person, kind, at FROM punches WHERE state = 'counted' AND at >= ? AND at < ? ORDER BY at", (start - LONGEST, end + LONGEST)).fetchall()
        by: dict[int, list] = {}
        for r in rows:
            by.setdefault(r["person"], []).append((r["kind"], r["at"]))
        return {p: [s for s in pair(x, self.now()) if start <= s.day_of < end] for p, x in by.items()}

    def board(self) -> dict:
        """What the shared phone shows. It has no hours and no reasons in it."""
        now = self.now()
        with self.db.read() as c:
            people = c.execute("SELECT id, name FROM people WHERE active ORDER BY name").fetchall()
            shifts = self._shifts(c, now - LONGEST, now + 1)
        working = {p: s.start for p, all_ in shifts.items() for s in all_ if s.state == "working"}
        return {"people": [{"id": p["id"], "name": p["name"], "since": working.get(p["id"])} for p in people], "key": self.key.public, "zone": self.zone.key, "now": now}

    def take(self, phone: int, sent_at: int, punches: list) -> list[dict]:
        """Clock-ins from a phone. The same one may be sent again after a lost connection, and counts once."""
        off = self.now() - sent_at  # how wrong the phone's clock is; the same correction goes on every waiting time
        return [{"id": p.id, "result": self._take(phone, off, p)} for p in sorted(punches, key=lambda p: p.at)]

    def _take(self, phone: int, off: int, p) -> str:
        now, at = self.now(), p.at + off if abs(off) > CLOCK_OFF else p.at
        with self.db.change() as c:
            if c.execute("SELECT 1 FROM punches WHERE id = ?", (p.id,)).fetchone():
                return "saved"
            person = c.execute("SELECT * FROM people WHERE id = ?", (p.person,)).fetchone()
            if not person or not (person["active"] or p.waited):
                return "unknown"
            locked = self._locked(p.person)
            right = not locked and (pin := self.key.open(p.pin, p.id)) is not None and matches(pin, person["pin"])
            if right:
                self.wrong.pop(p.person, None)
            elif not locked:
                self._was_wrong(p.person)
            if not p.waited:
                if not right:
                    return "locked" if self._locked(p.person) else "wrong_pin"
                at = now  # with internet, only the server's clock counts
            why = "" if right else "tries" if locked else "pin"
            if p.waited:
                why = why or ("left" if not person["active"] else "future" if at > now + CLOCK_OFF else "old" if at < now - OLDEST else "clock" if abs(off) > CLOCK_OFF else "")
            if not why and c.execute("SELECT 1 FROM punches WHERE person = ? AND kind = ? AND state = 'counted' AND abs(at - ?) < 60", (p.person, p.kind, at)).fetchone():
                return "saved"  # pressed twice
            c.execute("INSERT INTO punches (id, person, kind, at, received, phone, late, state, why) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (p.id, p.person, p.kind, at, now, phone, p.waited, "check" if why else "counted", why))
        return "saved"  # a waiting one that needs checking also says this, so that a phone cannot be used to guess PINs

    # --- the supervisor's pages

    def day(self, day: date) -> dict:
        start, end, now = self.day_start(day), self.day_start(day + timedelta(1)), self.now()
        with self.db.read() as c:
            people = c.execute("SELECT * FROM people WHERE active OR id IN (SELECT person FROM punches WHERE at >= ? AND at < ? AND state = 'counted') ORDER BY name", (start, end)).fetchall()
            shifts = self._shifts(c, start, end)
            before = self._shifts(c, start - LONGEST, start) if start <= now < end else {}
        rows = []
        for p in people:
            mine = shifts.get(p["id"], [])
            due = self.moment(day.isoformat(), p["starts"]) if str(day.isoweekday()) in p["days"] else None
            first = mine[0].start if mine else None
            state = ("working" if any(s.state == "working" for s in mine) else "check" if any(s.state.startswith("no_") for s in mine) else "done") if mine else \
                "off" if due is None else "due" if now < due + GRACE else "absent"
            rows.append({"id": p["id"], "name": p["name"], "job": p["job"], "due": due, "state": state, "late": max(0, (first - due) // 60) if first and due and first > due + GRACE else 0,
                         "minutes": sum(s.minutes(now) for s in mine), "shifts": [{"start": s.start, "end": s.end, "state": s.state} for s in mine]})
        return {"day": day.isoformat(), "start": start, "now": now, "zone": self.zone.key, "people": rows,
                "night": [{"name": p["name"], "since": s.start} for p in people for s in before.get(p["id"], []) if s.state == "working"]}

    def week(self, day: date) -> dict:
        first, now = day - timedelta(day.weekday()), self.now()
        days = [first + timedelta(i) for i in range(7)]
        with self.db.read() as c:
            shifts = self._shifts(c, self.day_start(first), self.day_start(first + timedelta(7)))
            people = [p for p in c.execute("SELECT id, name, active FROM people ORDER BY name") if p["active"] or p["id"] in shifts]
        rows = []
        for p in people:
            cells = [{"minutes": 0, "check": False} for _ in days]
            for s in shifts.get(p["id"], []):
                cell = cells[(self.local(s.day_of).date() - first).days]
                cell["minutes"] += s.minutes(now)
                cell["check"] |= s.state.startswith("no_")
            rows.append({"id": p["id"], "name": p["name"], "days": cells, "minutes": sum(x["minutes"] for x in cells), "check": any(x["check"] for x in cells)})
        return {"days": [d.isoformat() for d in days], "today": self.local(now).date().isoformat(), "people": rows}

    def week_file(self, day: date) -> str:
        week, out = self.week(day), io.StringIO()
        safe = lambda t: "'" + t if t[:1] in "=+-@\t\r" else t  # noqa: E731  a name must not run as a formula in Excel
        table = csv.writer(out)
        table.writerow(["Name", *week["days"], "Total hours", "Note"])
        for p in week["people"]:
            table.writerow([safe(p["name"]), *(f"{x['minutes'] / 60:.2f}" for x in p["days"]), f"{p['minutes'] / 60:.2f}", "A clock time is missing" if p["check"] else ""])
        return "\ufeff" + out.getvalue()

    def to_check(self) -> list[dict]:
        now, found = self.now(), []
        with self.db.read() as c:
            names = {p["id"]: p["name"] for p in c.execute("SELECT id, name FROM people")}
            for r in c.execute("SELECT id, person, kind, at, why FROM punches WHERE state = 'check'"):
                found.append({"type": "waiting", "id": r["id"], "person": r["person"], "name": names[r["person"]], "kind": r["kind"], "at": r["at"], "why": WHY[r["why"]]})
            for person, shifts in self._shifts(c, now - 60 * 86400, now + 1).items():
                found += [{"type": s.state, "person": person, "name": names[person], "at": s.day_of} for s in shifts if s.state.startswith("no_")]
        return sorted(found, key=lambda x: -x["at"])

    def history(self, person: int, day: date) -> list[dict]:
        start = self.day_start(day)
        with self.db.read() as c:
            return [dict(r) for r in c.execute("SELECT p.id, kind, at, state, late, changed_by, changed_at, reason, phones.name AS phone FROM punches p LEFT JOIN phones ON phones.id = phone "
                                               "WHERE person = ? AND at >= ? AND at < ? ORDER BY at", (person, start, start + LONGEST + 86400))]

    def add_time(self, who: str, person: int, kind: str, at: int, reason: str) -> None:
        if at > self.now():
            raise Problem(422, "This time has not come yet")
        with self.db.change() as c:
            if not c.execute("SELECT 1 FROM people WHERE id = ?", (person,)).fetchone():
                raise Problem(404, "This person was not found")
            if c.execute("SELECT 1 FROM punches WHERE person = ? AND kind = ? AND at = ? AND state = 'counted'", (person, kind, at)).fetchone():
                raise Problem(409, "This time is already there")
            c.execute("INSERT INTO punches (id, person, kind, at, received, state, changed_by, changed_at, reason) VALUES (?, ?, ?, ?, ?, 'counted', ?, ?, ?)",
                      (str(uuid.uuid4()), person, kind, at, self.now(), who, self.now(), reason))

    def decide(self, who: str, punch: str, count: bool, reason: str) -> None:
        """Count a time that was waiting for a check, or stop counting one. The record stays either way."""
        allowed = "'check'" if count else "'check', 'counted'"
        with self.db.change() as c:
            if not c.execute(f"UPDATE punches SET state = ?, changed_by = ?, changed_at = ?, reason = ? WHERE id = ? AND state IN ({allowed})",
                             ("counted" if count else "removed", who, self.now(), reason, punch)).rowcount:
                raise Problem(409, "Someone has already dealt with this")

    # --- people

    def people(self) -> list[dict]:
        with self.db.read() as c:
            return [dict(r) for r in c.execute("SELECT id, name, job, starts, days, active FROM people ORDER BY active DESC, name")]

    def add_person(self, name: str, job: str, starts: str, days: str) -> dict:
        pin = new_pin()
        try:
            with self.db.change() as c:
                person = c.execute("INSERT INTO people (name, job, pin, starts, days) VALUES (?, ?, ?, ?, ?) RETURNING id", (name, job, hash_secret(pin), starts, days)).fetchone()["id"]
        except sqlite3.IntegrityError:
            raise Problem(409, "Someone with this name is already on the list") from None
        return {"id": person, "pin": pin}

    def edit_person(self, person: int, values: dict) -> None:
        try:
            with self.db.change() as c:
                if not c.execute(f"UPDATE people SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", (*values.values(), person)).rowcount:
                    raise Problem(404, "This person was not found")
        except sqlite3.IntegrityError:
            raise Problem(409, "Someone with this name is already on the list") from None

    def reset_pin(self, person: int) -> dict:
        pin = new_pin()
        self.edit_person(person, {"pin": hash_secret(pin)})
        self.wrong.pop(person, None)
        return {"pin": pin}
