"""Thread-safe rolling hourly case admission limit."""

import time
from collections import deque
from threading import Lock


class CaseRateLimiter:
    def __init__(self, max_cases=10, clock=time.monotonic):
        if type(max_cases) is not int or max_cases < 1:
            raise ValueError("max_cases must be a positive integer")

        self.max_cases = max_cases
        self.clock = clock
        self.started = deque()
        self.lock = Lock()

    def admit(self):
        with self.lock:
            now = self.clock()

            while self.started and now - self.started[0] >= 3600:
                self.started.popleft()

            if len(self.started) >= self.max_cases:
                return False

            self.started.append(now)
            return True
