"""Adds a supervisor, or gives one a new password:  python -m app.add_supervisor "Name" """

import getpass
import os
import sys

from app.db import Database
from app.security import hash_secret


def save(db: Database, name: str, password: str) -> None:
    if len(password) < 10:
        raise SystemExit("Use a password of 10 characters or more.")
    with db.change() as c:
        c.execute("INSERT INTO supervisors (name, password) VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET password = excluded.password", (name, hash_secret(password)))
        c.execute("DELETE FROM sessions WHERE supervisor = (SELECT id FROM supervisors WHERE name = ?)", (name,))


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].strip():
        raise SystemExit(__doc__)
    save(Database(os.environ.get("ATTENDANCE_DB", "attendance.db")), sys.argv[1].strip(), getpass.getpass("Password: "))
    print("Saved.")
