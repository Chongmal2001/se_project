"""ReadCache tests: hit/miss, TTL expiry, invalidation, and bounded size."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.cache import ReadCache  # noqa: E402


def test_miss_then_hit():
    c = ReadCache(ttl_seconds=5)
    assert c.get("k") is None
    c.put("k", "v", [1, "n"])
    assert c.get("k") == ("v", [1, "n"])


def test_expires_after_ttl():
    c = ReadCache(ttl_seconds=0.05)
    c.put("k", "v", [1, "n"])
    assert c.get("k") == ("v", [1, "n"])
    time.sleep(0.1)
    assert c.get("k") is None


def test_invalidate_removes_entry():
    c = ReadCache(ttl_seconds=5)
    c.put("k", "v", [1, "n"])
    c.invalidate("k")
    assert c.get("k") is None


def test_put_overwrites_existing_entry():
    c = ReadCache(ttl_seconds=5)
    c.put("k", "old", [1, "n"])
    c.put("k", "new", [2, "n"])
    assert c.get("k") == ("new", [2, "n"])


def test_zero_ttl_disables_caching():
    c = ReadCache(ttl_seconds=0)
    c.put("k", "v", [1, "n"])
    assert c.get("k") is None
    assert len(c) == 0


def test_bounded_by_max_entries_fifo_eviction():
    c = ReadCache(ttl_seconds=5, max_entries=2)
    c.put("a", "1", [1, "n"])
    c.put("b", "2", [1, "n"])
    c.put("c", "3", [1, "n"])  # over capacity -> evicts the oldest ("a")
    assert len(c) == 2
    assert c.get("a") is None
    assert c.get("b") == ("2", [1, "n"])
    assert c.get("c") == ("3", [1, "n"])
