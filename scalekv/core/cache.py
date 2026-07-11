"""In-process, per-gateway read cache -- the fourth requirement's second
additional strategy (the first being replication; see the README for why
sharding, previously listed here, was dropped: it's the mechanism requirement
2's own scaling evidence rests on, not something additional to it).

A small, deliberately simple, hand-rolled TTL cache in front of the backend
(the storage service, whether reached locally or through a peer). This is a
distinct strategy from replication/sharding/the bulkheads: it avoids calling
the backend at all for a repeated read within the TTL window, rather than
partitioning or bounding calls that do reach it. A hit costs a dict lookup;
it never touches the ring, a peer, or the storage service, so it is not
subject to -- and must not be gated by -- the bulkheads that protect those
(see app/main.py: only a cache *miss* acquires an edge-bulkhead token).

Ephemeral by design: this is not authoritative state. Losing every entry (a
restart, an eviction, a TTL expiry) never loses data -- the backend still has
the correct, durable copy, and a miss just falls back to it. That is what
keeps this compatible with the gateway staying "stateless" in the sense that
matters for requirement 1: nothing here needs to survive a restart or be
replicated for correctness, unlike the storage service's append-only log.

Consistency note: this adds a second, independent staleness bound on top of
the one WRITE_CONCERN=one already has (async replication lag to followers).
A read can be up to `ttl_seconds` stale in addition to that. A write
coordinated through *this* gateway updates or invalidates its own cache entry
immediately, so this node sees its own writes right away; other nodes' cache
entries for the same key are unaffected and simply expire on their own TTL.

Bounded by entry count (not just TTL) so a workload touching unboundedly many
distinct keys can't grow this without limit -- evicts the oldest-inserted
entry, a simple FIFO policy rather than true LRU, which is enough to bound
memory without the bookkeeping a proper LRU needs.
"""
import time


class ReadCache:
    def __init__(self, ttl_seconds: float, max_entries: int = 10000):
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._store = {}  # key -> (value, version, expires_at)

    def get(self, key):
        """Returns (value, version) on a live hit, or None (miss/expired)."""
        entry = self._store.get(key)
        if entry is None:
            return None
        value, version, expires_at = entry
        if time.monotonic() >= expires_at:
            del self._store[key]
            return None
        return value, version

    def put(self, key, value, version):
        if self.ttl_seconds <= 0:
            return
        if key not in self._store and len(self._store) >= self.max_entries:
            oldest = next(iter(self._store))
            del self._store[oldest]
        self._store[key] = (value, version, time.monotonic() + self.ttl_seconds)

    def invalidate(self, key):
        self._store.pop(key, None)

    def clear(self):
        self._store.clear()

    def __len__(self):
        return len(self._store)
