"""ScaleKV node — FastAPI app wiring the stateless tier on top of the stateful store.

Public API (rate-limited + admission-controlled):
    PUT    /kv/{key}     body = raw value
    GET    /kv/{key}
    DELETE /kv/{key}

Internal API (peer-to-peer only, not rate-limited; protected by peer-level caps):
    POST   /internal/apply
    GET    /internal/read/{key}

Ops:
    GET /health  /ring  /metrics
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from app.config import Config
from core.admission import InFlightLimiter
from core.peer import PeerClient
from core.ratelimit import TokenBucket
from core.replication import Coordinator
from core.ring import HashRing
from core.storage import Storage

cfg = Config()

metrics = {
    "accepted": 0, "writes": 0, "reads": 0,
    "rate_limited": 0, "shed": 0,
    "peer_errors": 0, "peer_shed": 0, "breaker_short_circuits": 0,
    "quorum_failures": 0, "async_replication_failures": 0,
}

storage = Storage(cfg.data_dir, cfg.node_id)
ring = HashRing(cfg.peers, cfg.vnodes)
bucket = TokenBucket(cfg.rate_limit, cfg.rate_burst)
admission = InFlightLimiter(cfg.max_inflight)
peers = PeerClient(cfg, metrics)
coordinator = Coordinator(cfg, ring, storage, peers, metrics)


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await peers.close()
    storage.close()


app = FastAPI(title="ScaleKV", lifespan=lifespan)


# --------------------------- public API (guarded) ---------------------------
def _guard():
    """Apply overload mitigation. Returns a response to short-circuit, or None to proceed."""
    if not bucket.try_acquire():
        metrics["rate_limited"] += 1
        return JSONResponse(status_code=429, content={"error": "rate_limited"},
                            headers={"Retry-After": "1"})
    if not admission.try_enter():
        metrics["shed"] += 1
        return JSONResponse(status_code=503, content={"error": "overloaded"})
    metrics["accepted"] += 1
    return None


@app.put("/kv/{key}")
async def put_kv(key: str, request: Request):
    blocked = _guard()
    if blocked is not None:
        return blocked
    try:
        value = (await request.body()).decode("utf-8")
        res = await coordinator.write("set", key, value)
        metrics["writes"] += 1
        return {"ok": True, **res}
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)})
    finally:
        admission.leave()


@app.get("/kv/{key}")
async def get_kv(key: str):
    blocked = _guard()
    if blocked is not None:
        return blocked
    try:
        res = await coordinator.read(key)
        metrics["reads"] += 1
        if res is None:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        return {"key": key, "value": res["value"], "version": res["version"]}
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)})
    finally:
        admission.leave()


@app.delete("/kv/{key}")
async def delete_kv(key: str):
    blocked = _guard()
    if blocked is not None:
        return blocked
    try:
        res = await coordinator.write("del", key, None)
        metrics["writes"] += 1
        return {"ok": True, **res}
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)})
    finally:
        admission.leave()


# --------------------------- internal API (peers) ---------------------------
@app.post("/internal/apply")
async def internal_apply(payload: dict):
    applied = await storage.apply(payload["op"], payload["key"],
                                  payload.get("value"), payload["version"])
    return {"applied": applied}


@app.get("/internal/read/{key}")
async def internal_read(key: str):
    return await storage.get(key)


# --------------------------- ops endpoints ---------------------------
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
    lines.append(f"scalekv_inflight {admission.current}")
    lines.append(f"scalekv_inflight_peak {admission.peak}")
    for peer, state in peers.breaker_state().items():
        lines.append(f'scalekv_breaker{{peer="{peer}"}} {1 if state == "open" else 0}')
    return "\n".join(lines) + "\n"
