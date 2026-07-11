"""Token-bucket rate limiter, written from scratch.

Refills `rate` tokens per second up to `capacity`. If no token is available the
caller rejects the request with HTTP 429. Locked so it stays correct under a
threaded server.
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
