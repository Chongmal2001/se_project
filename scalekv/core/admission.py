"""Admission control: cap the number of in-flight requests.

Once the limit is reached, new requests are shed with HTTP 503 rather than
queued without bound. This pushes back on clients and stops a node from taking on
more work than it or its peers can handle.

Only touched from the single asyncio event loop, so a plain counter is enough.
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
