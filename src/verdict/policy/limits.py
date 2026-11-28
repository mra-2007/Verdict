"""Thread-safe rolling hourly case admission limit."""

import time
import sqlite3
from pathlib import Path
from collections import deque
from threading import Lock


class CaseRateLimiter:
    def __init__(self, max_cases=10, clock=None, state_path=None):
        if type(max_cases) is not int or max_cases < 1:
            raise ValueError("max_cases must be a positive integer")

        self.max_cases = max_cases
        self.state_path = state_path
        self.clock = clock or (
            time.time if state_path else time.monotonic
        )
        self.started = deque()
        self.lock = Lock()

    def admit(self):
        if self.state_path:
            return self._admit_persistent()
        with self.lock:
            now = self.clock()

            while self.started and now - self.started[0] >= 3600:
                self.started.popleft()

            if len(self.started) >= self.max_cases:
                return False

            self.started.append(now)
            return True


    def _admit_persistent(self):
        path = Path(self.state_path)
        path.parent.mkdir(parents=True, exist_ok=True)

        with sqlite3.connect(str(path), timeout=10) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS admissions "
                "(started REAL NOT NULL)"
            )

            now = self.clock()

            db.execute(
                "DELETE FROM admissions WHERE started <= ?",
                (now - 3600,)
            )

            count = db.execute(
                "SELECT COUNT(*) FROM admissions"
            ).fetchone()[0]

            if count >= self.max_cases:
                return False

            db.execute(
                "INSERT INTO admissions (started) VALUES (?)",
                (now,)
            )
            return True
