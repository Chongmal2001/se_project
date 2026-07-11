"""Proof that the read cache is wired in correctly at the gateway:

  - a cache hit is served even when every edge-bulkhead shard is fully
    saturated (dependency isolation applies only to requests that actually
    reach the backend -- a hit never does);
  - a miss is still gated exactly as before;
  - a successful write updates this gateway's own cache entry immediately;
  - a successful delete invalidates it.

Note: app.main is a module-level singleton, shared with whichever other test
file imports it first in this pytest session (e.g. test_admission.py also
imports it, with its own PEERS/NODE_ADDR). Rather than assume this file's
os.environ.setdefault calls win that race, everything below reads the
*actual* shared cfg/ring/edge_bulkhead after import instead of hardcoding
addresses, so it passes regardless of import order.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

os.environ.setdefault("NODE_ADDR", "127.0.0.1:9995")
os.environ.setdefault("PEERS", "127.0.0.1:9995")
os.environ.setdefault("DATA_DIR", "/tmp/scalekv_test_cache_data")
os.environ.setdefault("MAX_INFLIGHT", "4")
os.environ.setdefault("CACHE_TTL_SECONDS", "30")  # long enough to not expire mid-test

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main as appmain  # noqa: E402

client = TestClient(appmain.app)


@pytest.fixture(autouse=True)
def _reset_cache():
    appmain.cache.clear()
    yield
    appmain.cache.clear()


def _saturate_all_shards():
    """Drain every known shard partition's reserved floor + the shared pool,
    so *any* request that needs the backend gets shed regardless of which
    shard it maps to -- robust to whatever cfg.peers actually is."""
    tokens = []
    for shard in appmain.cfg.peers:
        while True:
            t = appmain.edge_bulkhead.try_enter(shard)
            if t is None:
                break
            tokens.append(t)
    return tokens


def _release(tokens):
    for t in tokens:
        appmain.edge_bulkhead.leave(t)


def test_miss_populates_cache_then_hit_avoids_the_backend(monkeypatch):
    calls = {"n": 0}

    async def fake_get(key):
        calls["n"] += 1
        return {"value": "v1", "version": [1, "n"]}

    monkeypatch.setattr(appmain.storage, "get", fake_get)

    r1 = client.get("/kv/cache-k1")
    assert r1.status_code == 200
    assert r1.json()["cached"] is False
    assert calls["n"] == 1

    r2 = client.get("/kv/cache-k1")
    assert r2.status_code == 200
    assert r2.json()["cached"] is True
    assert r2.json()["value"] == "v1"
    assert calls["n"] == 1  # backend not called again


def test_cache_hit_served_even_when_every_shard_is_fully_saturated(monkeypatch):
    async def fake_get(key):
        return {"value": "v2", "version": [1, "n"]}

    monkeypatch.setattr(appmain.storage, "get", fake_get)

    # Populate the cache first, while capacity is free.
    r = client.get("/kv/cache-k2")
    assert r.status_code == 200 and r.json()["cached"] is False

    # Now saturate every shard's edge bulkhead entirely, so any request that
    # needs the backend -- no matter which shard it maps to -- would be shed.
    tokens = _saturate_all_shards()
    try:
        hit = client.get("/kv/cache-k2")
        assert hit.status_code == 200
        assert hit.json()["cached"] is True

        # A genuinely uncached key must still be shed -- proving the
        # bulkhead itself still works, and it's specifically the hit that
        # bypassed it, not a fluke (e.g. an accidentally-empty bulkhead).
        miss = client.get("/kv/cache-never-seen-before-key")
        assert miss.status_code == 503
    finally:
        _release(tokens)


def test_successful_write_updates_this_gateways_cache(monkeypatch):
    async def fake_apply(op, key, value, version):
        return True

    async def fail_get(key):
        raise AssertionError("storage.get should not be called: the write already primed the cache")

    async def fake_peer_apply(peer, op, key, value, version):
        pass  # this key's leader might resolve to a peer instead of self; either path must work

    monkeypatch.setattr(appmain.storage, "apply", fake_apply)
    monkeypatch.setattr(appmain.storage, "get", fail_get)
    monkeypatch.setattr(appmain.peers, "apply", fake_peer_apply)

    r = client.put("/kv/cache-k3", content="hello")
    assert r.status_code == 200

    got = client.get("/kv/cache-k3")
    assert got.status_code == 200
    assert got.json()["cached"] is True
    assert got.json()["value"] == "hello"


def test_successful_delete_invalidates_the_cache(monkeypatch):
    async def fake_apply(op, key, value, version):
        return True

    async def fake_peer_apply(peer, op, key, value, version):
        pass  # this key's leader might resolve to a peer instead of self; either path must work

    get_calls = {"n": 0}

    async def fake_get(key):
        get_calls["n"] += 1
        return None  # deleted

    monkeypatch.setattr(appmain.storage, "apply", fake_apply)
    monkeypatch.setattr(appmain.storage, "get", fake_get)
    monkeypatch.setattr(appmain.peers, "apply", fake_peer_apply)

    put_r = client.put("/kv/cache-k4", content="v")
    assert put_r.status_code == 200
    assert client.get("/kv/cache-k4").json()["cached"] is True  # primed by the write

    del_r = client.delete("/kv/cache-k4")
    assert del_r.status_code == 200

    # Cache entry is gone, so this must miss and go to the (mocked) backend,
    # which reports the key as gone.
    r = client.get("/kv/cache-k4")
    assert r.status_code == 404
    assert get_calls["n"] == 1
