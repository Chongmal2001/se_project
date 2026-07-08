"""Leader/follower replication coordinator (req 4b).

For each key the ring gives an ordered replica set [leader, follower1, ...].
Writes go to the leader, which fans out to followers; reads are spread across
the replica set (read-scaling). Versioning is last-writer-wins.

Write concern:
  "one"    -> ack after the leader write; followers updated asynchronously (AP-leaning,
              higher throughput, eventual consistency).
  "quorum" -> ack only once a majority of replicas have applied (CP-leaning).
This is the CAP/PACELC trade-off from the lecture, made configurable.
"""
import asyncio
import time

from .peer import PeerError


class Coordinator:
    def __init__(self, cfg, ring, storage, peers, metrics):
        self.cfg = cfg
        self.ring = ring
        self.storage = storage
        self.peers = peers
        self.metrics = metrics
        self._rr = 0  # round-robin cursor for read-scaling

    def _new_version(self):
        return [time.time_ns(), self.cfg.node_id]

    async def _apply(self, node, op, key, value, version):
        if self.cfg.is_self(node):
            return await self.storage.apply(op, key, value, version)
        await self.peers.apply(node, op, key, value, version)
        return True

    async def write(self, op, key, value):
        replica_set = self.ring.replicas(key, self.cfg.effective_r)
        leader, followers = replica_set[0], replica_set[1:]
        version = self._new_version()

        # 1) leader write (must succeed)
        await self._apply(leader, op, key, value, version)
        acks = 1

        if self.cfg.write_concern == "one":
            # async fan-out to followers; do not block the client
            for f in followers:
                asyncio.create_task(self._replicate_quietly(f, op, key, value, version))
        else:  # quorum
            results = await asyncio.gather(
                *[self._apply(f, op, key, value, version) for f in followers],
                return_exceptions=True,
            )
            acks += sum(1 for r in results if r is True)
            if acks < self._quorum(len(replica_set)):
                self.metrics["quorum_failures"] += 1
                raise RuntimeError(f"quorum not reached ({acks}/{len(replica_set)})")

        return {"version": version, "acks": acks, "replicas": replica_set, "leader": leader}

    async def _replicate_quietly(self, node, op, key, value, version):
        try:
            await self._apply(node, op, key, value, version)
        except PeerError:
            self.metrics["async_replication_failures"] += 1

    async def read(self, key):
        replica_set = self.ring.replicas(key, self.cfg.effective_r)

        # Prefer-local: if this coordinator already holds a replica, serve from
        # local memory and skip the network hop entirely. This is both a real
        # latency optimization and what lets a partition-aware client scale reads
        # linearly (each node serves its own share off its own CPU).
        if self.cfg.node_addr in replica_set:
            local = await self.storage.get(key)
            if local is not None:
                return local
            if self.cfg.node_addr == replica_set[0]:
                # We are the authoritative primary/leader for this key, so a
                # local miss is definitive — return without querying peers.
                # (A partition-aware client routes reads here, making every
                # read fully local: no hop on hit OR miss.)
                return None
            # otherwise (we are only a follower) fall through to other replicas

        # rotate starting replica -> spread reads across nodes (read-scaling)
        self._rr += 1
        start = self._rr % len(replica_set)
        order = replica_set[start:] + replica_set[:start]

        last_err = None
        for node in order:
            try:
                if self.cfg.is_self(node):
                    return await self.storage.get(key)
                return await self.peers.read(node, key)
            except PeerError as e:
                last_err = e  # try the next replica (availability under node failure)
        raise RuntimeError(f"all replicas failed: {last_err}")

    @staticmethod
    def _quorum(n):
        return (n // 2) + 1
