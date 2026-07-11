"""Deterministic proof that /internal/* is bulkhead-protected, and that the
protection is partition-aware: traffic from one calling peer being saturated
must not block traffic from another. This is the "blast radius" property a
flat admission counter can't provide (see core/bulkhead.py, README).

The original design let /internal/apply and /internal/read run with no cap of
their own at all: since the GCP firewall opens the whole app port (not just
the public routes), that was a real bypass of the overload protection
required by the assignment. These tests don't rely on a live race under real
network latency (too fast/CPU-bound locally to reproduce reliably); instead
they saturate the bulkhead directly and assert on the route's response,
exactly like test_ring.py and test_storage.py exercise their units without
spinning up a live cluster.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

CALLER_A = "127.0.0.1:9997"
CALLER_B = "127.0.0.1:9998"
SELF_ADDR = "127.0.0.1:9999"

os.environ.setdefault("NODE_ADDR", SELF_ADDR)
os.environ.setdefault("PEERS", f"{CALLER_A},{CALLER_B}")
os.environ.setdefault("DATA_DIR", "/tmp/scalekv_test_admission_data")
os.environ.setdefault("MAX_INTERNAL_INFLIGHT", "6")  # -> reserved=1/partition, shared=4

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main as appmain  # noqa: E402

client = TestClient(appmain.app)


@pytest.fixture(autouse=True)
def _stub_storage(monkeypatch):
    # These tests are about the bulkhead in front of /internal/*, not about
    # storage itself, so stub out the call to the (separate) storage service
    # rather than needing one running.
    async def fake_apply(op, key, value, version):
        return True

    async def fake_get(key):
        return {"value": "v", "version": [1, "n"]}

    monkeypatch.setattr(appmain.storage, "apply", fake_apply)
    monkeypatch.setattr(appmain.storage, "get", fake_get)


def _saturate(caller):
    """Drain a caller partition's reserved floor *and* the whole shared pool."""
    tokens = []
    while True:
        t = appmain.internal_bulkhead.try_enter(caller)
        if t is None:
            break
        tokens.append(t)
    return tokens


def _release(tokens):
    for t in tokens:
        appmain.internal_bulkhead.leave(t)


def test_internal_apply_rejected_when_its_caller_is_fully_saturated():
    tokens = _saturate(CALLER_A)
    try:
        r = client.post("/internal/apply",
                        json={"op": "set", "key": "k", "value": "v", "version": [1, "n"]},
                        headers={"X-Scalekv-From": CALLER_A})
        assert r.status_code == 503
        assert r.json()["error"] == "internal_overloaded"
    finally:
        _release(tokens)


def test_saturating_one_caller_does_not_block_another_caller():
    # This is the core partition-isolation property: draining caller A's
    # reserved floor *and* the entire shared overflow pool must not affect
    # caller B's own guaranteed floor.
    tokens = _saturate(CALLER_A)
    try:
        r = client.post("/internal/apply",
                        json={"op": "set", "key": "k", "value": "v", "version": [1, "n"]},
                        headers={"X-Scalekv-From": CALLER_B})
        assert r.status_code == 200, r.text
    finally:
        _release(tokens)


def test_internal_read_rejected_when_its_caller_is_fully_saturated():
    tokens = _saturate(CALLER_A)
    try:
        r = client.get("/internal/read/k", headers={"X-Scalekv-From": CALLER_A})
        assert r.status_code == 503
    finally:
        _release(tokens)


def test_unknown_caller_gets_no_reserved_floor_only_shared():
    # A request to /internal/* with no (or an unrecognized) caller-identity
    # header -- e.g. hit directly rather than by a peer's PeerClient -- must
    # not be handed a real peer's guaranteed capacity: it can only use the
    # shared pool, and gets shut out once that's gone even though CALLER_B's
    # own reserved floor is completely untouched.
    tokens = _saturate(CALLER_A)  # drains CALLER_A's floor + all of shared
    try:
        r_unknown = client.post("/internal/apply",
                                json={"op": "set", "key": "k3", "value": "v3", "version": [1, "n"]})
        assert r_unknown.status_code == 503

        r_b = client.post("/internal/apply",
                          json={"op": "set", "key": "k3", "value": "v3", "version": [1, "n"]},
                          headers={"X-Scalekv-From": CALLER_B})
        assert r_b.status_code == 200
    finally:
        _release(tokens)


def test_internal_apply_served_when_capacity_free():
    r = client.post("/internal/apply",
                    json={"op": "set", "key": "k2", "value": "v2", "version": [1, "n"]},
                    headers={"X-Scalekv-From": CALLER_A})
    assert r.status_code == 200
    assert r.json()["applied"] is True


def test_edge_and_internal_bulkheads_are_independent():
    # Saturating the internal bulkhead must not affect the public-facing one
    # (they're separate Bulkhead instances protecting different resources).
    tokens = _saturate(CALLER_A) + _saturate(CALLER_B)
    try:
        r = client.get("/health")
        assert r.status_code == 200
    finally:
        _release(tokens)
