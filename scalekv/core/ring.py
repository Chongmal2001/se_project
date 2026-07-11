"""Consistent hash ring with virtual nodes, used for sharding.

Written from scratch since the assignment disallows libraries that implement the
scalability strategies. Uses only stdlib hashing.
"""
import bisect
import hashlib


def _hash(s: str) -> int:
    return int.from_bytes(hashlib.sha1(s.encode("utf-8")).digest(), "big")


class HashRing:
    def __init__(self, nodes, vnodes: int = 128):
        self.vnodes = vnodes
        self.nodes = list(nodes)
        self._ring = []   # sorted vnode hashes
        self._owner = {}  # vnode hash -> physical node
        self._build()

    def _build(self):
        self._ring = []
        self._owner = {}
        for node in self.nodes:
            for i in range(self.vnodes):
                h = _hash(f"{node}#{i}")
                self._owner[h] = node
                self._ring.append(h)
        self._ring.sort()

    def _start_index(self, key: str) -> int:
        h = _hash(key)
        idx = bisect.bisect(self._ring, h)
        return 0 if idx == len(self._ring) else idx

    def primary(self, key: str) -> str:
        """The node that owns this key (its leader)."""
        return self._owner[self._ring[self._start_index(key)]]

    def replicas(self, key: str, r: int):
        """Leader first, then the next r-1 distinct nodes clockwise."""
        r = max(1, min(r, len(self.nodes)))
        result = []
        n = len(self._ring)
        i = self._start_index(key)
        while len(result) < r:
            node = self._owner[self._ring[i % n]]
            if node not in result:
                result.append(node)
            i += 1
        return result

    def distribution(self, keys):
        """Count how many of `keys` land on each node."""
        counts = {node: 0 for node in self.nodes}
        for k in keys:
            counts[self.primary(k)] += 1
        return counts
