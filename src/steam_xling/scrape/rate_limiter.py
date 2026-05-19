"""Token bucket for outbound HTTP. Single-process, single-thread (SPEC §4.1, §8)."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable


class TokenBucket:
    """Sliding-window limiter: at most `budget` requests per `window_seconds`.

    Not strictly a token bucket — it tracks recent call timestamps and blocks
    on `acquire()` until the oldest one falls outside the window. Simpler than
    a refilling bucket and accurate enough for polite scraping.
    """

    def __init__(
        self,
        budget: int,
        window_seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if budget <= 0:
            raise ValueError("budget must be positive")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.budget = budget
        self.window = window_seconds
        self._clock = clock
        self._sleep = sleep
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def acquire(self) -> None:
        """Block until a request slot is available, then record it."""
        while True:
            with self._lock:
                now = self._clock()
                while self._calls and now - self._calls[0] >= self.window:
                    self._calls.popleft()
                if len(self._calls) < self.budget:
                    self._calls.append(now)
                    return
                wait = self.window - (now - self._calls[0])
            # Release the lock while sleeping so tests can observe deterministically.
            self._sleep(max(wait, 0.0))
