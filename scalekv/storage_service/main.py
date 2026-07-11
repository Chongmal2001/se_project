"""ScaleKV storage service: the only process that touches durable state.

Runs as its own process (its own container on the VM), separate from the
stateless gateway (app/main.py). The gateway holds no data at all: every read
or write it needs, including for its own node's shard, goes over HTTP to this
service, exactly the way it already talks to peer gateways. That means the two
tiers can be restarted, redeployed, or scaled independently of one another --
killing and replacing a gateway process touches no data, and this service
never has to know about the ring, peers, rate limiting, or HTTP routing.

API (called only by this node's own gateway, never by clients or other nodes):
    POST /apply       body = {op, key, value, version}
    GET  /read/{key}
    GET  /health
    GET  /metrics

Protected by its own bulkhead (see core/bulkhead.py and the README's
"Overload mitigation: dependency isolation" section): if the gateway tier is
scaled out (more stateless replicas per shard) or a client stampede fans in,
this is the "other component" requirement 3 asks not to let get silently
overloaded. Reads and writes get separate reserved floors rather than one
shared counter: a write holds its slot for longer (the storage lock plus an
AOF flush) than a read (a pure in-memory lookup), so by Little's Law a burst
of slow writes would otherwise be able to starve out fast reads that the
engine could easily keep serving.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse, PlainTextResponse

from core.bulkhead import Bulkhead
from core.storage import Storage
from storage_service.config import StorageConfig

cfg = StorageConfig()

metrics = {"applied": 0, "reads": 0, "shed": 0}

storage = Storage(cfg.data_dir, cfg.node_id)
# Soft allocation: reads (the majority, faster-finishing op) get most of the
# reserved floor; writes get a smaller guaranteed floor so they're never fully
# starved, but can't dominate the pool the way an equal split would let them.
# Both share the same overflow pool. See the README for the full argument for
# soft (floor + shared overflow) over hard or dynamic allocation.
_reserved_read = max(1, int(cfg.max_inflight * 0.35))
_reserved_write = max(1, int(cfg.max_inflight * 0.15))
_shared = max(0, cfg.max_inflight - _reserved_read - _reserved_write)
bulkhead = Bulkhead(["read", "write"],
                    reserved_per_partition={"read": _reserved_read, "write": _reserved_write},
                    shared_capacity=_shared)


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    storage.close()


app = FastAPI(title="ScaleKV-Storage", lifespan=lifespan)


def _guard(op_type: str):
    token = bulkhead.try_enter(op_type)
    if token is None:
        metrics["shed"] += 1
        return None, JSONResponse(status_code=503, content={"error": "storage_overloaded"})
    return token, None


@app.post("/apply")
async def apply(payload: dict):
    token, blocked = _guard("write")
    if blocked is not None:
        return blocked
    try:
        applied = await storage.apply(payload["op"], payload["key"],
                                      payload.get("value"), payload["version"])
        metrics["applied"] += 1
        return {"applied": applied}
    finally:
        bulkhead.leave(token)


@app.get("/read/{key}")
async def read(key: str):
    token, blocked = _guard("read")
    if blocked is not None:
        return blocked
    try:
        metrics["reads"] += 1
        return await storage.get(key)
    finally:
        bulkhead.leave(token)


@app.get("/health")
async def health():
    return {"status": "ok", "node": cfg.node_id, "component": "storage"}


@app.get("/metrics", response_class=PlainTextResponse)
async def metrics_endpoint():
    lines = [f"scalekv_storage_{k} {v}" for k, v in metrics.items()]
    snap = bulkhead.snapshot()
    for op in ("read", "write"):
        lines.append(f'scalekv_storage_bulkhead_reserved_used{{op="{op}"}} {snap["reserved_used"].get(op, 0)}')
        lines.append(f'scalekv_storage_bulkhead_reserved_peak{{op="{op}"}} {snap["reserved_peak"].get(op, 0)}')
        lines.append(f'scalekv_storage_bulkhead_rejected{{op="{op}"}} {snap["rejected"].get(op, 0)}')
    lines.append(f"scalekv_storage_bulkhead_shared_used {snap['shared_used']}")
    lines.append(f"scalekv_storage_bulkhead_shared_peak {snap['shared_peak']}")
    return "\n".join(lines) + "\n"
