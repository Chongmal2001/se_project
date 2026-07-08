"""Intra-cluster RPC client (httpx) with per-peer overload protection (req 3).

Each peer has: a bounded outbound in-flight counter (shed instead of pile up),
a timeout, and a circuit breaker. These ensure a scaled-up coordinator cannot
overload a downstream storage node.
"""
import httpx

from .breaker import CircuitBreaker


class PeerError(Exception):
    pass


class PeerClient:
    def __init__(self, cfg, metrics):
        self.cfg = cfg
        self.metrics = metrics
        self._client = httpx.AsyncClient(timeout=cfg.peer_timeout)
        self._inflight = {p: 0 for p in cfg.peers}
        self._breakers = {p: CircuitBreaker(cfg.breaker_threshold, cfg.breaker_cooldown)
                          for p in cfg.peers}

    async def _call(self, peer, method, path, json=None):
        breaker = self._breakers.get(peer) or CircuitBreaker(
            self.cfg.breaker_threshold, self.cfg.breaker_cooldown)
        if not breaker.allow():
            self.metrics["breaker_short_circuits"] += 1
            raise PeerError(f"circuit open for {peer}")
        if self._inflight.get(peer, 0) >= self.cfg.peer_max_inflight:
            self.metrics["peer_shed"] += 1
            raise PeerError(f"peer {peer} outbound saturated")
        self._inflight[peer] = self._inflight.get(peer, 0) + 1
        try:
            resp = await self._client.request(method, f"http://{peer}{path}", json=json)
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
            self._inflight[peer] -= 1

    async def apply(self, peer, op, key, value, version):
        await self._call(peer, "POST", "/internal/apply",
                         json={"op": op, "key": key, "value": value, "version": version})

    async def read(self, peer, key):
        resp = await self._call(peer, "GET", f"/internal/read/{key}")
        return resp.json()

    def breaker_state(self):
        return {p: ("open" if b.is_open else "closed") for p, b in self._breakers.items()}

    async def close(self):
        await self._client.aclose()
