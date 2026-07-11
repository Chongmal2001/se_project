"""ScaleKV gateway: the stateless tier. Holds no durable data of its own --
every read or write that isn't a cache hit goes over HTTP, either to this
node's storage service (its own shard) or to a peer gateway's /internal/*
(someone else's). That means this process can be killed, redeployed, or
scaled independently of the storage tier: there is no local disk state to
lose or reconcile, and the one thing it does hold in memory -- the read
cache, core/cache.py -- is ephemeral and disposable by design (see there).

Public API:
    PUT    /kv/{key}     body = raw value; rate-limited, then bulkhead-gated
    GET    /kv/{key}     rate-limited; a cache hit returns immediately with no
                         further gate, a miss is then bulkhead-gated like a write
    DELETE /kv/{key}     rate-limited, then bulkhead-gated

Internal API (node-to-node only, protected by a bulkhead partitioned per
calling peer, plus the caller's own outbound cap on its side):
    POST   /internal/apply
    GET    /internal/read/{key}

Ops:
    GET /health  /ring  /metrics
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from app.config import Config
from core.bulkhead import Bulkhead
from core.cache import ReadCache
from core.peer import PeerClient
from core.ratelimit import TokenBucket
from core.replication import Coordinator
from core.ring import HashRing
from core.storage_client import StorageClient, StorageError

cfg = Config()

metrics = {
    "accepted": 0, "writes": 0, "reads": 0,
    "rate_limited": 0, "shed": 0,
    "cache_hits": 0, "cache_misses": 0,
    "internal_accepted": 0, "internal_shed": 0,
    "peer_errors": 0, "peer_shed": 0, "breaker_short_circuits": 0,
    "quorum_failures": 0, "async_replication_failures": 0,
}

storage = StorageClient(cfg.storage_addr, breaker_threshold=cfg.breaker_threshold,
                        breaker_cooldown=cfg.breaker_cooldown)
ring = HashRing(cfg.peers, cfg.vnodes)
bucket = TokenBucket(cfg.rate_limit, cfg.rate_burst)
cache = ReadCache(cfg.cache_ttl_seconds, cfg.cache_max_entries)


def _split(total, n, reserved_fraction=0.5):
    """Soft-allocation split of a total budget across n partitions: half (by
    default) is carved into an equal reserved floor per partition, the rest is
    one shared overflow pool all partitions can borrow from. See the README's
    "Overload mitigation: dependency isolation" section for why soft beats
    hard (no borrowing, wastes idle capacity) or dynamic (needs a live-tuning
    control loop this fixed-membership cluster doesn't need and the
    assignment's rules make risky to lean on)."""
    n = max(1, n)
    reserved = max(1, int(total * reserved_fraction / n))
    shared = max(0, total - reserved * n)
    return reserved, shared

# Edge bulkhead: partitioned by which node owns the shard a request touches
# (ring.primary(key)) -- the same boundary the ring itself uses to split data,
# so a client hammering one struggling shard can't shed traffic meant for
# other, healthy shards. Rate limiting alone can't provide this: by Little's
# Law (L = lambda * W) the number of requests actually in flight depends on
# how long each one takes as much as on arrival rate, and W for a request
# stuck on a slow shard is much larger than for one served locally.
_edge_reserved, _edge_shared = _split(cfg.max_inflight, len(cfg.peers))
edge_bulkhead = Bulkhead(cfg.peers, reserved_per_partition=_edge_reserved, shared_capacity=_edge_shared)

# Internal bulkhead: partitioned by *calling* peer instead (identified by the
# X-Scalekv-From header PeerClient sets -- see core/peer.py). /internal/* is
# reachable directly since the GCP firewall opens the whole app port, not
# just the public routes, so without its own cap it would bypass overload
# protection entirely; partitioning it by caller means one peer forwarding
# too much (or an unidentified caller hitting the route directly) can't
# starve out another peer's legitimate replication/read traffic.
_internal_partitions = [p for p in cfg.peers if not cfg.is_self(p)]
_internal_reserved, _internal_shared = _split(cfg.max_internal_inflight, len(_internal_partitions))
internal_bulkhead = Bulkhead(_internal_partitions, reserved_per_partition=_internal_reserved,
                            shared_capacity=_internal_shared)

peers = PeerClient(cfg, metrics)
coordinator = Coordinator(cfg, ring, storage, peers, metrics)


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await peers.close()
    await storage.close()


app = FastAPI(title="ScaleKV", lifespan=lifespan)


# Public API
def _rate_limit_guard():
    """The cheap, blanket admission check: applies to every request,
    cache hit or not (see _edge_bulkhead_guard for the part that doesn't)."""
    if not bucket.try_acquire():
        metrics["rate_limited"] += 1
        return JSONResponse(status_code=429, content={"error": "rate_limited"},
                            headers={"Retry-After": "1"})
    return None


def _edge_bulkhead_guard(key: str):
    """Dependency isolation for requests that actually reach the backend
    (the storage service, local or via a peer). Returns (token, None) to
    proceed -- pass token to edge_bulkhead.leave() when done -- or
    (None, response) to reject. Deliberately NOT called for a cache hit: a
    hit never touches the backend, so it has nothing to be isolated from and
    must not be shed just because some *other* shard's backend calls have
    saturated their slice of this budget."""
    owner = ring.primary(key)
    token = edge_bulkhead.try_enter(owner)
    if token is None:
        metrics["shed"] += 1
        return None, JSONResponse(status_code=503, content={"error": "overloaded", "shard": owner})
    metrics["accepted"] += 1
    return token, None


def _guard(key: str):
    """Full guard for writes, which always must reach the backend (there is
    no such thing as a cached write here: every PUT/DELETE has to be
    durably applied and versioned to stay correct)."""
    blocked = _rate_limit_guard()
    if blocked is not None:
        return None, blocked
    return _edge_bulkhead_guard(key)


@app.put("/kv/{key}")
async def put_kv(key: str, request: Request):
    token, blocked = _guard(key)
    if blocked is not None:
        return blocked
    try:
        value = (await request.body()).decode("utf-8")
        res = await coordinator.write("set", key, value)
        metrics["writes"] += 1
        cache.put(key, value, res["version"])  # read-your-writes on this gateway
        return {"ok": True, **res}
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)})
    finally:
        edge_bulkhead.leave(token)


@app.get("/kv/{key}")
async def get_kv(key: str):
    blocked = _rate_limit_guard()
    if blocked is not None:
        return blocked

    cached = cache.get(key)
    if cached is not None:
        metrics["cache_hits"] += 1
        value, version = cached
        return {"key": key, "value": value, "version": version, "cached": True}
    metrics["cache_misses"] += 1

    token, blocked = _edge_bulkhead_guard(key)
    if blocked is not None:
        return blocked
    try:
        res = await coordinator.read(key)
        metrics["reads"] += 1
        if res is None:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        cache.put(key, res["value"], res["version"])
        return {"key": key, "value": res["value"], "version": res["version"], "cached": False}
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)})
    finally:
        edge_bulkhead.leave(token)


@app.delete("/kv/{key}")
async def delete_kv(key: str):
    token, blocked = _guard(key)
    if blocked is not None:
        return blocked
    try:
        res = await coordinator.write("del", key, None)
        metrics["writes"] += 1
        cache.invalidate(key)
        return {"ok": True, **res}
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)})
    finally:
        edge_bulkhead.leave(token)


# Internal node-to-node API
def _internal_guard(request: Request):
    caller = request.headers.get("x-scalekv-from", "_unknown")
    token = internal_bulkhead.try_enter(caller)
    if token is None:
        metrics["internal_shed"] += 1
        return None, JSONResponse(status_code=503, content={"error": "internal_overloaded"})
    metrics["internal_accepted"] += 1
    return token, None


@app.post("/internal/apply")
async def internal_apply(payload: dict, request: Request):
    token, blocked = _internal_guard(request)
    if blocked is not None:
        return blocked
    try:
        applied = await storage.apply(payload["op"], payload["key"],
                                      payload.get("value"), payload["version"])
        return {"applied": applied}
    except StorageError as e:
        return JSONResponse(status_code=503, content={"error": str(e)})
    finally:
        internal_bulkhead.leave(token)


@app.get("/internal/read/{key}")
async def internal_read(key: str, request: Request):
    token, blocked = _internal_guard(request)
    if blocked is not None:
        return blocked
    try:
        return await storage.get(key)
    except StorageError as e:
        return JSONResponse(status_code=503, content={"error": str(e)})
    finally:
        internal_bulkhead.leave(token)


# Ops endpoints
@app.get("/health")
async def health():
    return {"status": "ok", "node": cfg.node_id, "addr": cfg.node_addr,
            "peers": cfg.peers, "effective_r": cfg.effective_r}


@app.get("/ring")
async def ring_info(sample: int = 1000):
    keys = [f"key-{i}" for i in range(sample)]
    return {"nodes": cfg.peers, "vnodes": cfg.vnodes,
            "distribution_sample": ring.distribution(keys)}


@app.get("/metrics", response_class=PlainTextResponse)
async def metrics_endpoint():
    lines = [f"scalekv_{k} {v}" for k, v in metrics.items()]
    lines.append(f"scalekv_cache_size {len(cache)}")

    edge_snap = edge_bulkhead.snapshot()
    for shard, used in edge_snap["reserved_used"].items():
        lines.append(f'scalekv_edge_bulkhead_reserved_used{{shard="{shard}"}} {used}')
        lines.append(f'scalekv_edge_bulkhead_rejected{{shard="{shard}"}} {edge_snap["rejected"][shard]}')
    lines.append(f"scalekv_edge_bulkhead_shared_used {edge_snap['shared_used']}")
    lines.append(f"scalekv_edge_bulkhead_shared_peak {edge_snap['shared_peak']}")

    internal_snap = internal_bulkhead.snapshot()
    for caller, used in internal_snap["reserved_used"].items():
        lines.append(f'scalekv_internal_bulkhead_reserved_used{{caller="{caller}"}} {used}')
        lines.append(f'scalekv_internal_bulkhead_rejected{{caller="{caller}"}} {internal_snap["rejected"][caller]}')
    lines.append(f"scalekv_internal_bulkhead_shared_used {internal_snap['shared_used']}")
    lines.append(f"scalekv_internal_bulkhead_shared_peak {internal_snap['shared_peak']}")

    for peer, state in peers.breaker_state().items():
        lines.append(f'scalekv_breaker{{peer="{peer}"}} {1 if state == "open" else 0}')
    lines.append(f'scalekv_breaker{{peer="storage"}} {1 if storage.is_open else 0}')

    return "\n".join(lines) + "\n"
