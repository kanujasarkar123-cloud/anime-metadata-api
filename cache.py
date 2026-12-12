"""Persistent response cache with bounded upstream concurrency."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import BoundedSemaphore, Lock
from time import time

from providers import NotFound, UpstreamError

DAY = 24 * 60 * 60


class MetadataCache:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.locks = [Lock() for _ in range(64)]
        self.upstream_slots = BoundedSemaphore(4)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS responses (
                    key TEXT PRIMARY KEY,
                    body TEXT NOT NULL,
                    fresh_until REAL NOT NULL,
                    stale_until REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS observations (
                    media_id INTEGER NOT NULL,
                    day INTEGER NOT NULL,
                    body TEXT NOT NULL,
                    PRIMARY KEY(media_id, day)
                );
                CREATE INDEX IF NOT EXISTS observations_date ON observations(day);
                CREATE INDEX IF NOT EXISTS responses_expiry ON responses(stale_until);
            """)

    def read(self, key):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                "SELECT body, fresh_until, stale_until FROM responses WHERE key = ?", (key,)
            ).fetchone()

    def write(self, key, data, ttl):
        now = time()
        stale_until = now + ttl + (7 * DAY if data is not None else 0)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM responses WHERE stale_until <= ?", (now,))
            db.execute(
                "INSERT OR REPLACE INTO responses VALUES (?, ?, ?, ?)",
                (key, json.dumps(data, ensure_ascii=False), now + ttl, stale_until),
            )

    def get(self, key, ttl, fetch):
        entry = self.read(key)
        if entry and entry[1] > time():
            return self.hit(entry)

        lock = self.locks[hash(key) % len(self.locks)]
        with lock:
            entry = self.read(key)
            if entry and entry[1] > time():
                return self.hit(entry)
            try:
                if not self.upstream_slots.acquire(timeout=3):
                    raise UpstreamError("The service is busy fetching metadata. Try again shortly.", 2)
                try:
                    data = fetch()
                finally:
                    self.upstream_slots.release()
            except NotFound:
                self.write(key, None, 300)
                raise
            except UpstreamError:
                if entry and entry[2] > time():
                    return json.loads(entry[0]), "STALE"
                raise
            self.write(key, data, ttl)
            return data, "MISS"

    @staticmethod
    def hit(entry):
        data = json.loads(entry[0])
        if data is None:
            raise NotFound
        return data, "HIT"
