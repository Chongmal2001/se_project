"""Local benchmark driver. For each N, spins up an N-node cluster on localhost,
runs Locust against it, and aggregates the results. This only exercises the
measurement pipeline; real scaling numbers come from the multi-VM Terraform
deployment, since on one laptop all nodes share the same cores.

    python bench/run_local.py            # runs N=1 and N=3
"""
import os
import shutil
import subprocess
import sys
import time

import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCALEKV = os.path.join(ROOT, "scalekv")
RESULTS = os.path.join(HERE, "results")
PY = sys.executable

BASE_PORT = 8000
DURATION = os.environ.get("DURATION", "20s")
USERS = os.environ.get("USERS", "150")
SPAWN = os.environ.get("SPAWN", "50")


STORAGE_BASE_PORT = 9000


def addrs(n):
    return [f"127.0.0.1:{BASE_PORT + i}" for i in range(n)]


def storage_addrs(n):
    return [f"127.0.0.1:{STORAGE_BASE_PORT + i}" for i in range(n)]


def start_cluster(n):
    peers = ",".join(addrs(n))
    procs = []
    # One storage service per node first, then its paired gateway.
    for i in range(n):
        data_dir = os.path.join(HERE, f"_bench_data/n{n}_node{i}")
        shutil.rmtree(data_dir, ignore_errors=True)
        os.makedirs(data_dir, exist_ok=True)
        env = dict(os.environ)
        env.update({"NODE_ID": f"node{i}", "DATA_DIR": data_dir,
                    "STORAGE_MAX_INFLIGHT": "4096"})
        procs.append(subprocess.Popen(
            [PY, "-m", "uvicorn", "storage_service.main:app", "--host", "127.0.0.1",
             "--port", storage_addrs(n)[i].split(":")[1], "--log-level", "warning"],
            cwd=SCALEKV, env=env))
    for i in range(n):
        addr = addrs(n)[i]
        env = dict(os.environ)
        env.update({
            "NODE_ID": f"node{i}", "NODE_ADDR": addr, "PEERS": peers,
            "STORAGE_ADDR": storage_addrs(n)[i],
            "REPLICATION_FACTOR": "2", "WRITE_CONCERN": "one",
            "RATE_LIMIT": "1000000", "RATE_BURST": "50000", "MAX_INFLIGHT": "1024",
            "MAX_INTERNAL_INFLIGHT": "4096",
        })
        procs.append(subprocess.Popen(
            [PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
             "--port", addr.split(":")[1], "--log-level", "warning"],
            cwd=SCALEKV, env=env))
    return procs


def wait_healthy(n, timeout=30):
    deadline = time.time() + timeout
    for a in storage_addrs(n) + addrs(n):
        while time.time() < deadline:
            try:
                if httpx.get(f"http://{a}/health", timeout=1).status_code == 200:
                    break
            except Exception:
                time.sleep(0.3)
        else:
            raise RuntimeError(f"{a} not healthy")


def stop(procs):
    for p in procs:
        if p.poll() is None:
            p.terminate()
    for p in procs:
        try:
            p.wait(timeout=10)
        except Exception:
            p.kill()


def run_one(n):
    procs = start_cluster(n)
    try:
        wait_healthy(n)
        print(f"[n={n}] cluster healthy, running locust {DURATION} ...")
        os.makedirs(RESULTS, exist_ok=True)
        prefix = os.path.join(RESULTS, f"local_n{n}")
        env = dict(os.environ)
        env["SCALEKV_NODES"] = ",".join(addrs(n))
        subprocess.run(
            [PY, "-m", "locust", "-f", os.path.join(HERE, "locustfile.py"),
             "--headless", "-u", USERS, "-r", SPAWN, "-t", DURATION,
             "--csv", prefix, "--only-summary", "--exit-code-on-error", "0"],
            cwd=ROOT, env=env, check=True)
        subprocess.run(
            [PY, os.path.join(HERE, "aggregate.py"),
             "--stats", f"{prefix}_stats.csv", "--nodes", str(n),
             "--machine", "local", "--label", "local"],
            check=True)
    finally:
        stop(procs)
        shutil.rmtree(os.path.join(HERE, "_bench_data"), ignore_errors=True)


if __name__ == "__main__":
    counts = [int(x) for x in (sys.argv[1:] or ["1", "3"])]
    # fresh summary for a clean run
    summ = os.path.join(RESULTS, "summary.csv")
    if os.path.exists(summ):
        os.remove(summ)
    for n in counts:
        run_one(n)
    subprocess.run([PY, os.path.join(HERE, "plot.py")], check=True)
    print("\nDone. See bench/results/summary.csv + throughput_vs_nodes.png")
