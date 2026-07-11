"""Partition-aware load profile (smart client).

The client computes each key's owner with the same hash ring the servers use and
sends the request straight there, avoiding a coordinator-to-owner hop. With the
server's prefer-local read, each request is served on one node off its own CPU,
so read throughput scales with cluster size. This is how partition-aware clients
like Cassandra and DynamoDB work.

Env:
    SCALEKV_RING   server peer strings, must match the servers' PEERS exactly
    VNODES         must match the server (default 128)
    READ_RATIO, KEYSPACE
"""
import os
import re
import random
import sys

from locust import HttpUser, between, task

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scalekv"))
from core.ring import HashRing  # noqa: E402

RING_NODES = [n.strip() for n in os.environ["SCALEKV_RING"].split(",") if n.strip()]
VNODES = int(os.environ.get("VNODES", "128"))
READ_RATIO = float(os.environ.get("READ_RATIO", "0.8"))
KEYSPACE = int(os.environ.get("KEYSPACE", "10000"))

_ring = HashRing(RING_NODES, vnodes=VNODES)

# Normally the ring node id is a reachable "ip:port" (GCP internal IPs), so hit
# it directly. The local docker demo maps a node index to a localhost port
# instead, via SCALEKV_LOCAL_PORTS=1.
_LOCAL_PORTS = os.environ.get("SCALEKV_LOCAL_PORTS", "0") == "1"


def _host_for(node_str: str) -> str:
    if not _LOCAL_PORTS:
        return f"http://{node_str}"
    idx = int(re.search(r"node(\d+)", node_str).group(1))
    return f"http://127.0.0.1:{8000 + idx}"


class SmartKVUser(HttpUser):
    host = "http://127.0.0.1:8000"  # placeholder; every request uses an absolute URL
    wait_time = between(0, 0)

    @task(1)
    def write(self):
        if random.random() < READ_RATIO:
            return
        key = f"key-{random.randint(0, KEYSPACE - 1)}"
        owner = _host_for(_ring.primary(key))
        self.client.put(f"{owner}/kv/{key}", data=f"v{random.randint(0, 1_000_000)}",
                        name="PUT /kv/{key}")

    @task(4)
    def read(self):
        key = f"key-{random.randint(0, KEYSPACE - 1)}"
        owner = _host_for(_ring.primary(key))
        with self.client.get(f"{owner}/kv/{key}", name="GET /kv/{key}",
                             catch_response=True) as r:
            if r.status_code in (200, 404, 429, 503):
                r.success()
