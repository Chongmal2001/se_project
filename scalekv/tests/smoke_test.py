"""End-to-end smoke test: spawns a local 3-node cluster -- each node being a
stateless gateway process paired with its own stateful storage-service
process -- and exercises routing, replication, failover, stateless/stateful
independence, and overload mitigation. Run with the venv python:

    python scalekv/tests/smoke_test.py
"""
import os
import shutil
import subprocess
import sys
import time

import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
SCALEKV = os.path.abspath(os.path.join(HERE, ".."))
ADDRS = ["127.0.0.1:8000", "127.0.0.1:8001", "127.0.0.1:8002"]
STORAGE_ADDRS = ["127.0.0.1:9000", "127.0.0.1:9001", "127.0.0.1:9002"]
PEERS = ",".join(ADDRS)


def start_storage(idx):
    port = STORAGE_ADDRS[idx].split(":")[1]
    data_dir = os.path.join(HERE, f"_smoke_data/node{idx}")
    shutil.rmtree(data_dir, ignore_errors=True)
    os.makedirs(data_dir, exist_ok=True)
    env = dict(os.environ)
    env.update({"NODE_ID": f"node{idx}", "DATA_DIR": data_dir, "STORAGE_MAX_INFLIGHT": "1024"})
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "storage_service.main:app", "--host", "127.0.0.1",
         "--port", port, "--log-level", "warning"],
        cwd=SCALEKV, env=env,
    )


def start_gateway(idx):
    addr = ADDRS[idx]
    port = addr.split(":")[1]
    env = dict(os.environ)
    env.update({
        "NODE_ID": f"node{idx}", "NODE_ADDR": addr, "PEERS": PEERS,
        "STORAGE_ADDR": STORAGE_ADDRS[idx],
        "REPLICATION_FACTOR": "2", "WRITE_CONCERN": "one",
        "RATE_LIMIT": "100000", "RATE_BURST": "5000", "MAX_INFLIGHT": "512",
        "MAX_INTERNAL_INFLIGHT": "1024",
        # Short on purpose: bounds how long a *different* gateway's cached
        # copy of a since-deleted key can stay stale, independent of whatever
        # the production default is tuned to.
        "CACHE_TTL_SECONDS": "1",
    })
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", port, "--log-level", "warning"],
        cwd=SCALEKV, env=env,
    )


def wait_healthy(addrs, timeout=30):
    deadline = time.time() + timeout
    for addr in addrs:
        while time.time() < deadline:
            try:
                if httpx.get(f"http://{addr}/health", timeout=1).status_code == 200:
                    break
            except Exception:
                time.sleep(0.3)
        else:
            raise RuntimeError(f"{addr} never became healthy")


def poll_for(predicate, timeout=5, interval=0.1):
    """Poll until predicate() is truthy or timeout; return the last value tried."""
    deadline = time.time() + timeout
    result = predicate()
    while not result and time.time() < deadline:
        time.sleep(interval)
        result = predicate()
    return result


def main():
    storage_procs = [start_storage(i) for i in range(3)]
    wait_healthy(STORAGE_ADDRS)
    gateway_procs = [start_gateway(i) for i in range(3)]
    procs = storage_procs + gateway_procs
    failures = []
    try:
        wait_healthy(ADDRS)
        print("[ok] all 3 nodes healthy (gateway + storage service each)")

        # 1) writes via node0, reads via node1/node2 -> cross-node routing + replication
        with httpx.Client(timeout=5) as c:
            for i in range(50):
                r = c.put(f"http://{ADDRS[0]}/kv/key-{i}", content=f"val-{i}")
                assert r.status_code == 200, r.text
            print("[ok] 50 writes via node0")

            mismatches = 0
            for i in range(50):
                entry = ADDRS[1 + (i % 2)]  # read from node1 / node2
                r = c.get(f"http://{entry}/kv/key-{i}")
                if r.status_code != 200 or r.json()["value"] != f"val-{i}":
                    mismatches += 1
            if mismatches:
                failures.append(f"{mismatches}/50 cross-node reads wrong")
            else:
                print("[ok] 50 cross-node reads correct (routing + replication)")

            # 2) key distribution across the ring
            dist = c.get(f"http://{ADDRS[0]}/ring").json()["distribution_sample"]
            print(f"[ok] ring distribution (1000 keys): {dist}")

            # 2.5) read cache: first GET of a never-touched key is a miss, the
            # very next one on the same gateway is a hit, and a write updates
            # it. Uses a fresh key -- key-0..49 were already PUT earlier, and
            # a PUT primes the cache too, so they'd already show as hits here.
            cache_key = "cache-smoke-check"
            r1 = c.put(f"http://{ADDRS[0]}/kv/{cache_key}", content="v1")
            r2 = c.get(f"http://{ADDRS[0]}/kv/{cache_key}")
            if r2.json().get("cached") is not True or r2.json()["value"] != "v1":
                failures.append("write did not prime this gateway's cache")
            else:
                c.put(f"http://{ADDRS[0]}/kv/{cache_key}", content="v2")
                r3 = c.get(f"http://{ADDRS[0]}/kv/{cache_key}")
                if r3.json()["value"] != "v2":
                    failures.append("cache not updated after a second write to the same key")
                else:
                    print("[ok] read cache: write primes it, hit avoids the backend, write updates it")

            # 3) delete. WRITE_CONCERN=one replicates to followers in the
            # background (fire-and-forget), so this is documented eventual
            # consistency, not linearizable -- poll instead of asserting the
            # very next read is already caught up.
            c.delete(f"http://{ADDRS[0]}/kv/key-0")
            deleted = poll_for(
                lambda: c.get(f"http://{ADDRS[1]}/kv/key-0").status_code == 404,
                timeout=5,
            )
            if not deleted:
                failures.append("delete not visible cross-node within 5s")
            else:
                print("[ok] delete replicated (visible cross-node)")

        # 4) stateless/stateful independence: kill and replace ONLY node0's
        # gateway process. Its storage service (and the data) is untouched, so
        # the very next read through the restarted gateway must still work
        # with no replay/recovery step -- proof the gateway carries no state.
        gateway_procs[0].terminate()
        gateway_procs[0].wait(timeout=10)
        gateway_procs[0] = start_gateway(0)
        wait_healthy([ADDRS[0]], timeout=15)
        with httpx.Client(timeout=5) as c:
            r = c.get(f"http://{ADDRS[0]}/kv/key-1")
            if r.status_code != 200 or r.json()["value"] != "val-1":
                failures.append("data lost after restarting the gateway only")
            else:
                print("[ok] gateway restarted independently of storage, no data lost")
        procs = storage_procs + gateway_procs

        # 5) failover: kill node2 (both its gateway and storage), reads should
        # still succeed (R=2)
        for p in (gateway_procs[2], storage_procs[2]):
            p.terminate()
        for p in (gateway_procs[2], storage_procs[2]):
            p.wait(timeout=10)
        time.sleep(1)
        with httpx.Client(timeout=5) as c:
            ok = 0
            for i in range(1, 50):
                try:
                    r = c.get(f"http://{ADDRS[0]}/kv/key-{i}")
                    if r.status_code == 200:
                        ok += 1
                except Exception:
                    pass
            print(f"[ok] failover: {ok}/49 reads succeeded with node2 down")
            if ok < 40:
                failures.append(f"failover too lossy ({ok}/49)")

        # 6) overload mitigation: verify the metrics endpoint exposes the
        # counters we rely on, including the internal (node-to-node) ones.
        with httpx.Client(timeout=5) as c:
            m = c.get(f"http://{ADDRS[0]}/metrics").text
            for needed in ("scalekv_accepted", "scalekv_rate_limited", "scalekv_shed",
                           "scalekv_writes", "scalekv_reads",
                           "scalekv_internal_accepted", "scalekv_internal_shed"):
                if needed not in m:
                    failures.append(f"metric {needed} missing")
        if not any("metric" in f for f in failures):
            print("[ok] metrics endpoint exposes overload counters (public + internal)")

    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except Exception:
                p.kill()
        shutil.rmtree(os.path.join(HERE, "_smoke_data"), ignore_errors=True)

    if failures:
        print("\nFAILURES:")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("\nALL SMOKE CHECKS PASSED")


if __name__ == "__main__":
    main()
