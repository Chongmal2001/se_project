"""Leader/follower replication.

The ring gives an ordered replica set [leader, follower, ...] per key. Writes go
to the leader and fan out to followers. Reads can come from any replica. Conflict
resolution is last-writer-wins by version.

write_concern:
  "one"    ack after the leader write, replicate to followers in the background
  "quorum" ack once a majority of replicas have applied
"""
import asyncio
import time

from .peer import PeerError
from .storage_client import StorageError


class Coordinator:
    def __init__(self, cfg, ring, storage, peers, metrics):
        self.cfg = cfg
        self.ring = ring
        self.storage = storage
        self.peers = peers
        self.metrics = metrics
        self._rr = 0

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

        await self._apply(leader, op, key, value, version)
        acks = 1

        if self.cfg.write_concern == "one":
            for f in followers:
                asyncio.create_task(self._replicate_quietly(f, op, key, value, version))
        else:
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
        except (PeerError, StorageError):
            self.metrics["async_replication_failures"] += 1

    async def read(self, key):
        replica_set = self.ring.replicas(key, self.cfg.effective_r)

        # If we hold a replica, serve it locally and skip the network hop.
        if self.cfg.node_addr in replica_set:
            try:
                local = await self.storage.get(key)
            except StorageError:
                # Our own storage service is down or shedding load. Don't treat
                # that as an authoritative miss -- fall through to the other
                # replicas instead of returning a false 404.
                local = None
            else:
                if local is not None:
                    return local
                if self.cfg.node_addr == replica_set[0]:
                    # We are the primary and storage answered cleanly: a miss
                    # here is authoritative.
                    return None
                # A follower miss might just be replication lag, so check the others.

        self._rr += 1
        start = self._rr % len(replica_set)
        order = replica_set[start:] + replica_set[:start]

        last_err = None
        for node in order:
            try:
                if self.cfg.is_self(node):
                    return await self.storage.get(key)
                return await self.peers.read(node, key)
            except (PeerError, StorageError) as e:
                last_err = e
        raise RuntimeError(f"all replicas failed: {last_err}")

    @staticmethod
    def _quorum(n):
        return (n // 2) + 1
