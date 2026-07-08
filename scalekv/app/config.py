"""Node configuration, read entirely from environment variables.

Every node runs the *same* image; behaviour is driven by these vars, which the
Terraform startup script (or docker-compose) injects per node.
"""
import os


def _env(name, default=None, cast=str):
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return cast(v)


class Config:
    def __init__(self):
        # identity / membership
        self.node_id = _env("NODE_ID", "node0")
        self.node_addr = _env("NODE_ADDR", "127.0.0.1:8000")  # host:port peers use to reach us
        peers = _env("PEERS", self.node_addr)
        members = [p.strip() for p in peers.split(",") if p.strip()]
        members.append(self.node_addr)
        # Deterministic membership: every node sorts the same set -> identical ring.
        self.peers = sorted(set(members))

        # sharding / replication
        self.vnodes = _env("VNODES", 128, int)
        self.replication_factor = _env("REPLICATION_FACTOR", 2, int)
        self.write_concern = _env("WRITE_CONCERN", "one")  # "one" (async fanout) | "quorum"

        # overload mitigation (req 3)
        self.rate_limit = _env("RATE_LIMIT", 8000, float)      # tokens (requests) per second
        self.rate_burst = _env("RATE_BURST", 2000, int)        # bucket capacity
        self.max_inflight = _env("MAX_INFLIGHT", 512, int)     # admission control at the edge
        self.peer_max_inflight = _env("PEER_MAX_INFLIGHT", 512, int)  # outbound cap per peer
        self.peer_timeout = _env("PEER_TIMEOUT", 2.0, float)
        # Breaker should trip on a genuinely dead peer, not on transient load —
        # a twitchy breaker causes cascading failure under high throughput.
        self.breaker_threshold = _env("BREAKER_THRESHOLD", 50, int)
        self.breaker_cooldown = _env("BREAKER_COOLDOWN", 2.0, float)

        # storage
        self.data_dir = _env("DATA_DIR", "./data")

    @property
    def effective_r(self):
        """Replication factor can never exceed the cluster size (1-node config => 1)."""
        return max(1, min(self.replication_factor, len(self.peers)))

    def is_self(self, addr):
        return addr == self.node_addr
