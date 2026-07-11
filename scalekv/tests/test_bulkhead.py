"""Bulkhead tests: reserved-slot isolation, shared-pool borrowing, asymmetric
per-partition floors, and the unknown-caller fallback bucket.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.bulkhead import Bulkhead  # noqa: E402


def test_reserved_floor_guaranteed_per_partition():
    bh = Bulkhead(["a", "b"], reserved_per_partition=2, shared_capacity=0)
    assert bh.try_enter("a") is not None
    assert bh.try_enter("a") is not None
    assert bh.try_enter("a") is None  # a's reserved floor (2) is exhausted, no shared pool
    # b is a different partition -- untouched by a's saturation.
    assert bh.try_enter("b") is not None


def test_saturating_one_partition_does_not_block_a_healthy_one():
    # This is the core "blast radius" property: a struggling partition can
    # exhaust its own floor + all of the shared pool, but a healthy partition
    # keeps its own guaranteed floor regardless.
    bh = Bulkhead(["hot", "healthy"], reserved_per_partition=1, shared_capacity=3)
    for _ in range(1 + 3):  # hot's reserved (1) + the entire shared pool (3)
        assert bh.try_enter("hot") is not None
    assert bh.try_enter("hot") is None  # hot is now fully saturated
    assert bh.try_enter("healthy") is not None  # its own floor is untouched


def test_shared_pool_is_borrowed_first_come_first_served():
    bh = Bulkhead(["a", "b"], reserved_per_partition=0, shared_capacity=2)
    assert bh.try_enter("a") is not None
    assert bh.try_enter("b") is not None
    assert bh.try_enter("a") is None  # shared pool (2) is now exhausted


def test_leave_frees_the_correct_pool():
    bh = Bulkhead(["a"], reserved_per_partition=1, shared_capacity=1)
    t1 = bh.try_enter("a")  # reserved
    t2 = bh.try_enter("a")  # shared
    assert bh.try_enter("a") is None
    bh.leave(t2)
    assert bh.try_enter("a") is not None  # shared slot freed
    bh.leave(t1)
    assert bh.try_enter("a") is not None  # reserved slot freed


def test_asymmetric_reserved_floors_per_partition():
    # Mirrors the storage service's read/write split: a slower operation type
    # gets a smaller guaranteed floor so it can't dominate the pool.
    bh = Bulkhead(["read", "write"], reserved_per_partition={"read": 3, "write": 1}, shared_capacity=0)
    for _ in range(3):
        assert bh.try_enter("read") is not None
    assert bh.try_enter("read") is None
    assert bh.try_enter("write") is not None
    assert bh.try_enter("write") is None


def test_unknown_partition_gets_no_reserved_floor():
    bh = Bulkhead(["a"], reserved_per_partition=5, shared_capacity=1)
    # A caller identity outside the pre-declared set (e.g. missing/forged
    # header) must not be handed a's guaranteed floor.
    assert bh.try_enter("stranger") is not None  # only from the shared pool
    assert bh.try_enter("stranger") is None  # shared pool (1) now exhausted
    assert bh.try_enter("a") is not None  # a's own floor is untouched


def test_snapshot_reports_usage_and_rejections():
    bh = Bulkhead(["a"], reserved_per_partition=1, shared_capacity=0)
    bh.try_enter("a")
    bh.try_enter("a")  # rejected
    snap = bh.snapshot()
    assert snap["reserved_used"]["a"] == 1
    assert snap["reserved_peak"]["a"] == 1
    assert snap["rejected"]["a"] == 1
