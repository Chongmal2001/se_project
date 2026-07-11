"""HTTP client the gateway uses to reach its own node's storage service.

This is what makes the gateway genuinely stateless: it never opens a data
directory or an append-only log itself, it only ever calls out over HTTP --
to its local storage service for its own shard, or to a peer gateway's
/internal/* routes for someone else's. Both paths go through this same kind
of client, so a gateway process can be killed and replaced without touching
any data, and can in principle be scaled independently of how many storage
shards exist.

Guarded by a circuit breaker (same mechanism as peer calls, core/breaker.py)
so a struggling local storage service fails fast instead of piling up
requests that would each wait out the full timeout. It deliberately does not
get its own bulkhead the way peers do: every call here is awaited inside the
lifetime of a request the gateway's own edge/internal bulkheads already
admitted, so the number of concurrent calls to local storage is already
transitively bounded by those two -- unlike replication to peers, which can
outlive the request that triggered it (write_concern=one fires followers off
in the background), so peers need their own independent cap.
"""
import httpx

from .breaker import CircuitBreaker


class StorageError(Exception):
    pass


class StorageClient:
    def __init__(self, addr: str, timeout: float = 2.0,
                breaker_threshold: int = 50, breaker_cooldown: float = 2.0):
        self.addr = addr
        self._client = httpx.AsyncClient(timeout=timeout)
        self._breaker = CircuitBreaker(breaker_threshold, breaker_cooldown)

    async def _request(self, method, path, json=None):
        if not self._breaker.allow():
            raise StorageError(f"circuit open for storage {self.addr}")
        try:
            resp = await self._client.request(method, f"http://{self.addr}{path}", json=json)
            if resp.status_code == 503:
                # Storage's own bulkhead is correctly shedding load -- that's
                # healthy backpressure, not a broken dependency, so it must not
                # count toward opening this breaker (which should trip on
                # actual failures: timeouts, connection errors, 5xx bugs).
                raise StorageError(f"storage {self.addr} shed the request (overloaded)")
            resp.raise_for_status()
            self._breaker.record_success()
            return resp
        except StorageError:
            raise
        except Exception as e:
            self._breaker.record_failure()
            raise StorageError(f"storage {self.addr}: {e}")

    async def apply(self, op, key, value, version) -> bool:
        resp = await self._request("POST", "/apply",
                                   json={"op": op, "key": key, "value": value, "version": version})
        return resp.json()["applied"]

    async def get(self, key):
        resp = await self._request("GET", f"/read/{key}")
        return resp.json()

    @property
    def is_open(self) -> bool:
        return self._breaker.is_open

    async def close(self):
        await self._client.aclose()
