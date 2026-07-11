"""Storage engine: in-memory map plus an append-only log for durability.

This is the only stateful part. It has no knowledge of clustering or routing; it
stores what it's told and resolves conflicting versions by last-writer-wins,
where version = [wall_clock_ns, node_id].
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
        # append mode, opened after replay so existing history isn't truncated
        self._aof = open(self.aof_path, "a", encoding="utf-8")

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
                    continue  # tolerate a torn last line after a crash
                self._merge(rec["op"], rec["key"], rec.get("value"), rec["version"])

    def _merge(self, op, key, value, version):
        cur = self._data.get(key)
        if cur is None or _vt(version) > _vt(cur["version"]):
            self._data[key] = {"value": value, "version": version, "deleted": op == "del"}
            return True
        return False

    async def apply(self, op, key, value, version):
        """Apply a mutation durably. Returns False if a newer version already won."""
        async with self._lock:
            cur = self._data.get(key)
            if cur is not None and _vt(version) <= _vt(cur["version"]):
                return False
            self._aof.write(json.dumps({"op": op, "key": key, "value": value, "version": version}) + "\n")
            self._aof.flush()  # flush survives a process kill; no fsync, for throughput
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
    """Turn a JSON [ts, node_id] version into a comparable tuple."""
    return (version[0], str(version[1]))
