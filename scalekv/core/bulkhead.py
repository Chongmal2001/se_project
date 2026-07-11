"""Partition-aware concurrency bulkhead.

A single flat concurrency counter (the old `InFlightLimiter`) treats every
dependency the same. That's a problem by Little's Law: L = lambda * W, i.e.
concurrency in flight isn't just a function of arrival rate, it's arrival
rate times how long each request takes to finish, and W varies a lot across
dependencies. A request served from a healthy local shard finishes in
microseconds; one stuck waiting on a struggling peer, or a write competing
for the storage engine's lock, does not. Rate limiting the *arrivals* doesn't
bound *how many are simultaneously in flight*, and a single shared pool can't
tell a slow dependency's requests apart from a fast one's -- so one bad
partition fills the whole pool with long-lived occupants and starts shedding
requests to every *other*, perfectly healthy partition too. That's blast
radius, and it defeats the purpose of sharding in the first place: the
protection mechanism has to know the same boundaries as the thing it
protects, or it ends up protecting nothing in particular.

This bulkhead gives each partition (a peer node, a calling peer, an operation
type -- whatever boundary the caller chooses) a guaranteed floor of
concurrency slots that only it can use, plus shared access to a smaller
overflow pool so an idle partition's unused capacity doesn't just sit there.
See the README ("Overload mitigation: dependency isolation") for the
reserved-vs-shared budget allocation reasoning (soft allocation, and why).
"""


class Bulkhead:
    def __init__(self, partitions, reserved_per_partition, shared_capacity: int):
        """reserved_per_partition: an int applied to every partition, or a
        dict of {partition: reserved_slots} for asymmetric floors (e.g. a
        smaller floor for a slower operation type).
        """
        partitions = list(partitions)
        if isinstance(reserved_per_partition, dict):
            self._reserved_capacity = {p: max(0, reserved_per_partition.get(p, 0)) for p in partitions}
        else:
            self._reserved_capacity = {p: max(0, reserved_per_partition) for p in partitions}
        self._shared_capacity = max(0, shared_capacity)
        self._reserved_used = {p: 0 for p in partitions}
        self._reserved_peak = {p: 0 for p in partitions}
        self._rejected = {p: 0 for p in partitions}
        self._shared_used = 0
        self._shared_peak = 0

    def _bucket(self, partition):
        """Partitions are pre-declared from the known, fixed peer/shard set at
        boot (see README). A caller outside that set -- e.g. a request with no
        (or a forged) caller-identity header -- lands in a shared bucket with
        no reserved floor of its own, rather than either crashing or silently
        being handed a legitimate peer's guaranteed capacity.
        """
        if partition not in self._reserved_used:
            partition = "_unknown"
            self._reserved_capacity.setdefault(partition, 0)
            self._reserved_used.setdefault(partition, 0)
            self._reserved_peak.setdefault(partition, 0)
            self._rejected.setdefault(partition, 0)
        return partition

    def try_enter(self, partition):
        """Returns an opaque token to pass to leave(), or None if both this
        partition's reserved floor and the shared overflow are exhausted.
        Only ever called from the single asyncio event loop with no `await`
        between acquiring and using the token, so no lock is needed (same
        assumption as the plain InFlightLimiter it replaces).
        """
        partition = self._bucket(partition)
        if self._reserved_used[partition] < self._reserved_capacity[partition]:
            self._reserved_used[partition] += 1
            self._reserved_peak[partition] = max(self._reserved_peak[partition], self._reserved_used[partition])
            return ("reserved", partition)
        if self._shared_used < self._shared_capacity:
            self._shared_used += 1
            self._shared_peak = max(self._shared_peak, self._shared_used)
            return ("shared", partition)
        self._rejected[partition] += 1
        return None

    def leave(self, token):
        if token is None:
            return
        pool, partition = token
        if pool == "reserved":
            self._reserved_used[partition] = max(0, self._reserved_used[partition] - 1)
        else:
            self._shared_used = max(0, self._shared_used - 1)

    def snapshot(self):
        """For /metrics: per-partition reserved usage/peak/rejects, plus the
        shared pool's own usage/peak."""
        return {
            "reserved_used": dict(self._reserved_used),
            "reserved_peak": dict(self._reserved_peak),
            "rejected": dict(self._rejected),
            "shared_used": self._shared_used,
            "shared_peak": self._shared_peak,
            "shared_capacity": self._shared_capacity,
        }
