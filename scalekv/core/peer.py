"""HTTP client for talking to other nodes.

Each peer gets its own bulkhead (a guaranteed floor of outbound concurrency
plus shared overflow -- see core/bulkhead.py) and its own circuit breaker, so
one slow or failing peer can't exhaust the outbound capacity this node needs
to keep talking to its *other*, healthy peers, and can't make this node pile
up calls against a dependency that's already down.

This also carries this node's identity to the peer it calls (X-Scalekv-From),
so the receiving gateway can give its own /internal/* bulkhead a reserved
floor per *caller* -- see app/main.py.
"""
import httpx

from .breaker import CircuitBreaker
from .bulkhead import Bulkhead


class PeerError(Exception):
    pass


class PeerClient:
    def __init__(self, cfg, metrics):
        self.cfg = cfg
        self.metrics = metrics
        self._client = httpx.AsyncClient(timeout=cfg.peer_timeout)
        # Soft allocation: every peer is guaranteed peer_max_inflight outbound
        # slots of its own; on top of that, all peers share a smaller overflow
        # pool sized to one peer's worth of extra headroom, so a burst toward
        # one busy-but-healthy peer doesn't go to waste while others are idle,
        # without letting any single peer starve the rest indefinitely.
        self._bulkhead = Bulkhead(cfg.peers, reserved_per_partition=cfg.peer_max_inflight,
                                  shared_capacity=cfg.peer_max_inflight)
        self._breakers = {p: CircuitBreaker(cfg.breaker_threshold, cfg.breaker_cooldown)
                          for p in cfg.peers}

    async def _call(self, peer, method, path, json=None):
        breaker = self._breakers.get(peer) or CircuitBreaker(
            self.cfg.breaker_threshold, self.cfg.breaker_cooldown)
        if not breaker.allow():
            self.metrics["breaker_short_circuits"] += 1
            raise PeerError(f"circuit open for {peer}")
        token = self._bulkhead.try_enter(peer)
        if token is None:
            self.metrics["peer_shed"] += 1
            raise PeerError(f"peer {peer} outbound saturated")
        try:
            resp = await self._client.request(method, f"http://{peer}{path}", json=json,
                                              headers={"X-Scalekv-From": self.cfg.node_addr})
            if resp.status_code == 503:
                # peer's own bulkhead/rate limiter is shedding -- healthy
                # backpressure, not a broken peer, so it must not trip this
                # breaker (which should open on actual failures instead).
                self.metrics["peer_shed"] += 1
                raise PeerError(f"peer {peer} shed the request (overloaded)")
            resp.raise_for_status()
            breaker.record_success()
            return resp
        except PeerError:
            raise
        except Exception as e:
            breaker.record_failure()
            self.metrics["peer_errors"] += 1
            raise PeerError(f"{peer}: {e}")
        finally:
            self._bulkhead.leave(token)

    async def apply(self, peer, op, key, value, version):
        await self._call(peer, "POST", "/internal/apply",
                         json={"op": op, "key": key, "value": value, "version": version})

    async def read(self, peer, key):
        resp = await self._call(peer, "GET", f"/internal/read/{key}")
        return resp.json()

    def breaker_state(self):
        return {p: ("open" if b.is_open else "closed") for p, b in self._breakers.items()}

    def bulkhead_snapshot(self):
        return self._bulkhead.snapshot()

    async def close(self):
        await self._client.aclose()
