"""The database, one SQLite file. Clock times are never changed or deleted: a correction is added beside them."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

TABLES = """
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS supervisors (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, supervisor INTEGER NOT NULL REFERENCES supervisors, ends INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS phones (id INTEGER PRIMARY KEY, name TEXT NOT NULL, token TEXT NOT NULL UNIQUE, added INTEGER NOT NULL, seen INTEGER, removed INTEGER);
CREATE TABLE IF NOT EXISTS people (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, job TEXT NOT NULL DEFAULT '', pin TEXT NOT NULL,
  starts TEXT NOT NULL DEFAULT '08:00', days TEXT NOT NULL DEFAULT '12345', active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS punches (
  id TEXT PRIMARY KEY, person INTEGER NOT NULL REFERENCES people, kind TEXT NOT NULL CHECK (kind IN ('in', 'out')), at INTEGER NOT NULL,
  received INTEGER NOT NULL, phone INTEGER REFERENCES phones, late INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL CHECK (state IN ('counted', 'check', 'removed')), why TEXT NOT NULL DEFAULT '',
  changed_by TEXT, changed_at INTEGER, reason TEXT);
CREATE INDEX IF NOT EXISTS punches_by_person ON punches (person, at);
"""


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self.change() as c:
            c.execute("SELECT 1")
        c = self._open()
        c.execute("PRAGMA journal_mode = WAL")
        c.executescript(TABLES)
        c.close()

    def _open(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        return c

    @contextmanager
    def read(self):
        c = self._open()
        try:
            yield c
        finally:
            c.close()

    @contextmanager
    def change(self):
        """Everything inside happens, or none of it."""
        c = self._open()
        try:
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.execute("COMMIT")
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        finally:
            c.close()
