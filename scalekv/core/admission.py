"""Admission control / load shedding (req 3) — bounded in-flight requests.

When the number of concurrently processed requests reaches the limit, new
requests are shed (HTTP 503) instead of being queued unboundedly. This applies
backpressure to clients and prevents a node from accepting more work than it (or
its downstream peers) can handle.

Accessed only from the single asyncio event loop, so a plain counter is safe.
"""


class InFlightLimiter:
    def __init__(self, max_inflight: int):
        self.max_inflight = max_inflight
        self.current = 0
        self.peak = 0

    def try_enter(self) -> bool:
        if self.current >= self.max_inflight:
            return False
        self.current += 1
        if self.current > self.peak:
            self.peak = self.current
        return True

    def leave(self):
        if self.current > 0:
            self.current -= 1
