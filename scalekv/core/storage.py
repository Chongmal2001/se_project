"""Stateful storage engine: in-memory map + append-only log (req 1, req 4b LWW).

The *only* stateful component. Knows nothing about clustering or routing — it
just durably stores what it is told, and resolves concurrent versions with
last-writer-wins (version = [wall_clock_ns, node_id]).
"""
import asyncio
import json
import os


class Storage:
    def __init__(self, data_dir: str, node_id: str):
        os.makedirs(data_dir, exist_ok=True)
        self.aof_path = os.path.join(data_dir, f"{node_id}.aof")
        self._data = {}            # key -> {"value", "version": [ts, node], "deleted"}
        self._lock = asyncio.Lock()
        self._replay()
        # opened in append mode AFTER replay so we never truncate existing history
        self._aof = open(self.aof_path, "a", encoding="utf-8")

    # ---- durability ----
    def _replay(self):
        if not os.path.exists(self.aof_path):
            return
        with open(self.aof_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue  # tolerate a torn last line
                self._merge(rec["op"], rec["key"], rec.get("value"), rec["version"])

    def _merge(self, op, key, value, version):
        cur = self._data.get(key)
        if cur is None or _vt(version) > _vt(cur["version"]):
            self._data[key] = {"value": value, "version": version, "deleted": op == "del"}
            return True
        return False

    # ---- API used by the coordinator / replication ----
    async def apply(self, op, key, value, version):
        """Apply a mutation durably. Returns False if a newer version already won (LWW)."""
        async with self._lock:
            cur = self._data.get(key)
            if cur is not None and _vt(version) <= _vt(cur["version"]):
                return False
            self._aof.write(json.dumps({"op": op, "key": key, "value": value, "version": version}) + "\n")
            self._aof.flush()  # survives process kill (OS page cache); fsync omitted for throughput
            self._data[key] = {"value": value, "version": version, "deleted": op == "del"}
            return True

    async def get(self, key):
        async with self._lock:
            cur = self._data.get(key)
            if cur is None or cur["deleted"]:
                return None
            return {"value": cur["value"], "version": cur["version"]}

    def close(self):
        try:
            self._aof.close()
        except Exception:
            pass


def _vt(version):
    """Make a JSON [ts, node_id] version safely comparable as a tuple."""
    return (version[0], str(version[1]))
