"""Node configuration, read from environment variables.

Every node runs the same image; the Terraform startup script (or docker-compose)
sets these per node.
"""
import os


def _env(name, default=None, cast=str):
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return cast(v)


class Config:
    def __init__(self):
        # identity and membership
        self.node_id = _env("NODE_ID", "node0")
        self.node_addr = _env("NODE_ADDR", "127.0.0.1:8000")  # host:port peers use to reach us
        peers = _env("PEERS", self.node_addr)
        members = [p.strip() for p in peers.split(",") if p.strip()]
        members.append(self.node_addr)
        # Sort so every node builds the same ring from the same set.
        self.peers = sorted(set(members))

        # sharding and replication
        self.vnodes = _env("VNODES", 128, int)
        self.replication_factor = _env("REPLICATION_FACTOR", 2, int)
        self.write_concern = _env("WRITE_CONCERN", "one")  # "one" or "quorum"

        # overload mitigation
        self.rate_limit = _env("RATE_LIMIT", 8000, float)      # requests per second
        self.rate_burst = _env("RATE_BURST", 2000, int)        # bucket capacity
        self.max_inflight = _env("MAX_INFLIGHT", 512, int)     # edge admission limit
        self.peer_max_inflight = _env("PEER_MAX_INFLIGHT", 512, int)  # outbound cap per peer
        self.peer_timeout = _env("PEER_TIMEOUT", 2.0, float)
        # Keep the breaker tolerant so it trips on a dead peer, not on load spikes.
        # A twitchy breaker cascades into failure at high throughput.
        self.breaker_threshold = _env("BREAKER_THRESHOLD", 50, int)
        self.breaker_cooldown = _env("BREAKER_COOLDOWN", 2.0, float)

        # storage
        self.data_dir = _env("DATA_DIR", "./data")

    @property
    def effective_r(self):
        """Replication factor, capped at the cluster size (so 1 node gives 1)."""
        return max(1, min(self.replication_factor, len(self.peers)))

    def is_self(self, addr):
        return addr == self.node_addr
