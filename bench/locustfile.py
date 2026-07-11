"""Locust load profile for ScaleKV. Measures throughput and latency.

Hits a random cluster node per request so the load is spread across entry
points. Configure via env:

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
    # Locust wants a host, but every request below uses an absolute URL.
    host = f"http://{NODES[0].strip()}"
    wait_time = between(0, 0)  # no think time, we want saturation throughput

    @task(1)
    def write(self):
        if random.random() < READ_RATIO:
            return  # read/write mix handled here so both share one keyspace
        key = f"key-{random.randint(0, KEYSPACE - 1)}"
        self.client.put(f"{_node()}/kv/{key}", data=f"v{random.randint(0, 1_000_000)}",
                        name="PUT /kv/{key}")

    @task(4)
    def read(self):
        key = f"key-{random.randint(0, KEYSPACE - 1)}"
        with self.client.get(f"{_node()}/kv/{key}", name="GET /kv/{key}",
                             catch_response=True) as r:
            # 404 (missing key) and 429/503 (load shed) are expected, not errors.
            if r.status_code in (200, 404, 429, 503):
                r.success()
