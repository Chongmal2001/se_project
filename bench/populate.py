"""Pre-populate the keyspace so read benchmarks hit real data.

Writes keys 0..KEYSPACE-1, each sent to its owning node (partition-aware), so
both the leader and its follower end up holding the value.

    SCALEKV_RING=ip:port,... KEYSPACE=5000 python populate.py
"""
import os
import sys

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scalekv"))
from core.ring import HashRing  # noqa: E402

RING = [n.strip() for n in os.environ["SCALEKV_RING"].split(",") if n.strip()]
KEYSPACE = int(os.environ.get("KEYSPACE", "5000"))
VNODES = int(os.environ.get("VNODES", "128"))
ring = HashRing(RING, vnodes=VNODES)

n = 0
with httpx.Client(timeout=10) as c:
    for i in range(KEYSPACE):
        key = f"key-{i}"
        owner = ring.primary(key)
        r = c.put(f"http://{owner}/kv/{key}", content=f"val-{i}")
        if r.status_code == 200:
            n += 1
print(f"populated {n}/{KEYSPACE} keys")
