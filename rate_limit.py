import time
from collections import defaultdict, deque
from collections.abc import Callable


class RateLimiter:
    """Limit each visitor per minute, and all visitors together per 24 hours.

    Counts live in memory, so they reset on restart and are per server process.
    """

    def __init__(
        self, per_minute: int, per_day: int, clock: Callable[[], float] = time.monotonic
    ):
        self.per_minute = per_minute
        self.per_day = per_day
        self.clock = clock
        self.day_started = clock()
        self.day_count = 0
        self.recent: defaultdict[str, deque[float]] = defaultdict(deque)

    def allow(self, visitor: str) -> bool:
        now = self.clock()
        if now - self.day_started >= 86400:
            self.day_started = now
            self.day_count = 0
            self.recent.clear()
        if self.day_count >= self.per_day:
            return False

        times = self.recent[visitor]
        while times and now - times[0] >= 60:
            times.popleft()
        if len(times) >= self.per_minute:
            return False

        times.append(now)
        self.day_count += 1
        return True
