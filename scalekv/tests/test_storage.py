"""Storage tests: put/get/delete, LWW, and AOF replay across a restart."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.storage import Storage  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


def test_put_get_delete(tmp_path):
    s = Storage(str(tmp_path), "n")
    _run(s.apply("set", "k", "v1", [1, "n"]))
    assert _run(s.get("k"))["value"] == "v1"
    _run(s.apply("del", "k", None, [2, "n"]))
    assert _run(s.get("k")) is None
    s.close()


def test_lww_rejects_stale(tmp_path):
    s = Storage(str(tmp_path), "n")
    _run(s.apply("set", "k", "new", [10, "n"]))
    applied = _run(s.apply("set", "k", "old", [5, "n"]))  # older version
    assert applied is False
    assert _run(s.get("k"))["value"] == "new"
    s.close()


def test_aof_replay_survives_restart(tmp_path):
    s = Storage(str(tmp_path), "n")
    _run(s.apply("set", "a", "1", [1, "n"]))
    _run(s.apply("set", "b", "2", [1, "n"]))
    s.close()

    s2 = Storage(str(tmp_path), "n")  # fresh process simulation
    assert _run(s2.get("a"))["value"] == "1"
    assert _run(s2.get("b"))["value"] == "2"
    s2.close()
