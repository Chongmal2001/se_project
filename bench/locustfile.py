"""Locust load profile for ScaleKV — measures throughput (req/s) + latency.

Hits a random cluster node per request (client-side spread, so the load
generator is not biased to one entry point). Configure via env:

    SCALEKV_NODES   comma list "ip:port,ip:port,..."  (default localhost cluster)
    READ_RATIO      fraction of GETs (default 0.8)
    KEYSPACE        number of distinct keys (default 10000)

Run headless, e.g.:
    locust -f bench/locustfile.py --headless -u 200 -r 50 -t 60s \
        --csv bench/results/n3_base --only-summary
"""
import os
import random

from locust import HttpUser, between, task

NODES = os.environ.get("SCALEKV_NODES", "127.0.0.1:8000,127.0.0.1:8001,127.0.0.1:8002").split(",")
READ_RATIO = float(os.environ.get("READ_RATIO", "0.8"))
KEYSPACE = int(os.environ.get("KEYSPACE", "10000"))


def _node():
    return f"http://{random.choice(NODES).strip()}"


class KVUser(HttpUser):
    # Required by Locust, but every request below uses an absolute URL (random
    # node), so this base host is only a placeholder.
    host = f"http://{NODES[0].strip()}"
    # No artificial think time: we want to measure saturation throughput.
    wait_time = between(0, 0)

    @task(1)
    def write(self):
        if random.random() < READ_RATIO:
            return  # weighting handled here so read/write share one keyspace
        key = f"key-{random.randint(0, KEYSPACE - 1)}"
        self.client.put(f"{_node()}/kv/{key}", data=f"v{random.randint(0, 1_000_000)}",
                        name="PUT /kv/{key}")

    @task(4)
    def read(self):
        key = f"key-{random.randint(0, KEYSPACE - 1)}"
        with self.client.get(f"{_node()}/kv/{key}", name="GET /kv/{key}",
                             catch_response=True) as r:
            # 404 (missing key) and 429/503 (load shed) are expected, not failures.
            if r.status_code in (200, 404, 429, 503):
                r.success()
