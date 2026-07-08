"""Per-peer circuit breaker (req 3) — isolate a slow/dead downstream node.

CLOSED  -> calls allowed; consecutive failures counted.
OPEN    -> after `threshold` failures, calls fast-fail for `cooldown` seconds.
HALF    -> after cooldown, one trial call is allowed; success closes, failure re-opens.
"""
import time


class CircuitBreaker:
    def __init__(self, threshold: int, cooldown: float):
        self.threshold = threshold
        self.cooldown = cooldown
        self.failures = 0
        self._opened_at = None

    def allow(self) -> bool:
        if self._opened_at is None:
            return True
        if time.monotonic() - self._opened_at >= self.cooldown:
            return True  # half-open trial
        return False

    def record_success(self):
        self.failures = 0
        self._opened_at = None

    def record_failure(self):
        self.failures += 1
        if self.failures >= self.threshold:
            self._opened_at = time.monotonic()

    @property
    def is_open(self) -> bool:
        return self._opened_at is not None and (time.monotonic() - self._opened_at) < self.cooldown
