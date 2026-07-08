"""Ring tests: deterministic ownership, roughly uniform spread, consistent-hashing
property (adding a node remaps only a small fraction of keys)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.ring import HashRing  # noqa: E402


def test_deterministic_primary():
    r = HashRing(["a:8000", "b:8000", "c:8000"], vnodes=64)
    assert r.primary("hello") == r.primary("hello")


def test_replicas_distinct_and_leader_first():
    r = HashRing(["a:8000", "b:8000", "c:8000"], vnodes=64)
    reps = r.replicas("hello", 2)
    assert reps[0] == r.primary("hello")
    assert len(reps) == len(set(reps)) == 2


def test_replicas_capped_at_cluster_size():
    r = HashRing(["a:8000"], vnodes=64)
    assert r.replicas("k", 3) == ["a:8000"]


def test_uniform_distribution():
    nodes = ["a:8000", "b:8000", "c:8000"]
    r = HashRing(nodes, vnodes=256)
    keys = [f"key-{i}" for i in range(30000)]
    dist = r.distribution(keys)
    expected = len(keys) / len(nodes)
    for node in nodes:
        assert abs(dist[node] - expected) / expected < 0.15  # within ±15%


def test_consistent_hashing_minimal_remap():
    keys = [f"key-{i}" for i in range(20000)]
    before = HashRing(["a:8000", "b:8000", "c:8000"], vnodes=256)
    after = HashRing(["a:8000", "b:8000", "c:8000", "d:8000"], vnodes=256)
    moved = sum(1 for k in keys if before.primary(k) != after.primary(k))
    # Adding a 4th node should move roughly 1/4 of keys, well under half.
    assert moved / len(keys) < 0.40
