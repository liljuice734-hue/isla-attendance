"""Starts the app with invented people and two weeks of invented times. Everything is made again at each start."""

import os
import random
import secrets
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

import uvicorn

from app.add_supervisor import save
from app.main import create_app

PEOPLE = [("Bwalya Mumba", "Driver", "07:00", "12345"), ("Chanda Phiri", "Shop", "08:00", "123456"), ("Grace Tembo", "Shop", "08:00", "12345"), ("Joseph Zulu", "Stores", "08:00", "12345"),
          ("Mutinta Hamoonga", "Accounts", "08:30", "12345"), ("Natasha Banda", "Shop", "09:00", "123456"), ("Peter Lungu", "Night guard", "18:00", "1234567"), ("Ruth Mwansa", "Cleaner", "06:30", "12345")]


def fill(a, today: date) -> dict:
    rnd, pins, now = random.Random(4), {}, a.now()
    for name, job, starts, days in PEOPLE:
        made = a.add_person(name, job, starts, days)
        pins[name] = made["pin"]
        for back in range(13, -1, -1):
            day = today - timedelta(back)
            if str(day.isoweekday()) not in days or rnd.random() < 0.04:
                continue
            begin = a.moment(day.isoformat(), starts) + rnd.choice([-9, -6, -4, -3, -1, 1, 2, 14, 26]) * 60 + rnd.randrange(60)
            end = begin + (12 if job == "Night guard" else 8) * 3600 + rnd.randrange(5, 50) * 60
            forgot = name == "Joseph Zulu" and back == 3 or name == "Ruth Mwansa" and back == 1
            with a.db.change() as c:
                for kind, at in [("in", begin)] + ([] if forgot else [("out", end)]):
                    if at <= now:
                        c.execute("INSERT INTO punches (id, person, kind, at, received, state) VALUES (?, ?, ?, ?, ?, 'counted')", (f"demo-{made['id']}-{kind}-{at}", made["id"], kind, at, at))
    return pins


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8100"))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        app = create_app(str(Path(folder) / "demo.db"), clock=lambda: time.time() + float(os.environ.get("DEMO_SHIFT_HOURS", "0")) * 3600)
        a = app.state.attendance
        password = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(9)
        save(a.db, "Demo Supervisor", password)
        pins = fill(a, a.local(a.now()).date())
        print(f"\nSupervisor page: http://127.0.0.1:{port}/supervisor\n  Name: Demo Supervisor\n  Password: {password}\n\nClock page (set the phone up on the supervisor page first): http://127.0.0.1:{port}/\nPINs of the invented people:", flush=True)
        for name, pin in pins.items():
            print(f"  {name:18} {pin}", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
