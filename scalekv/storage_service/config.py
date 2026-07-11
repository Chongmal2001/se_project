"""Storage service configuration. Deliberately has no notion of peers, rings, or
replication -- those belong to the gateway. The storage service only needs to
know who it is and where to put its data.
"""
import os


def _env(name, default=None, cast=str):
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return cast(v)


class StorageConfig:
    def __init__(self):
        self.node_id = _env("NODE_ID", "node0")
        self.data_dir = _env("DATA_DIR", "./data")
        self.max_inflight = _env("STORAGE_MAX_INFLIGHT", 1024, int)
