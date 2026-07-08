"""Token-bucket rate limiter (req 3) — hand-rolled, no rate-limit library.

Refills `rate` tokens/sec up to `capacity`. A request that cannot take a token
is rejected by the caller with HTTP 429. Thread-safe so it is correct even if a
node is ever run with a threaded server.
"""
import threading
import time


class TokenBucket:
    def __init__(self, rate: float, capacity: int):
        self.rate = float(rate)
        self.capacity = float(capacity)
        self.tokens = float(capacity)
        self._last = time.monotonic()
        self._lock = threading.Lock()

    def try_acquire(self, n: int = 1) -> bool:
        with self._lock:
            now = time.monotonic()
            self.tokens = min(self.capacity, self.tokens + (now - self._last) * self.rate)
            self._last = now
            if self.tokens >= n:
                self.tokens -= n
                return True
            return False
