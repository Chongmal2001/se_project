"""CPU-limited local scaling benchmark (real horizontal-scaling curve, no GCP).

Each node runs as its own Docker container pinned to `--cpus=N` on a shared
Docker network. Because every node gets *dedicated* CPU, adding nodes adds real
capacity — so throughput should climb 1 -> 3 -> 5, the same effect you'll see on
separate GCP VMs. (Contrast bench/run_local.py, where unconstrained processes
share the host cores and adding nodes only adds overhead.)

Requires Docker. Run with the venv python (needs locust + matplotlib):
    python bench/run_local_docker.py            # N = 1, 3, 5
    python bench/run_local_docker.py 1 3        # custom set
Env knobs: CPUS (per node, default 1), DURATION (25s), USERS (400), SPAWN (80).
"""
import os
import shutil
import subprocess
import sys
import time

import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
RESULTS = os.path.join(HERE, "results")
PY = sys.executable

IMAGE = "scalekv:local"
NETWORK = "scalekv-bench"
BASE_PORT = 8000
CPUS = os.environ.get("CPUS", "1")
DURATION = os.environ.get("DURATION", "25s")
USERS = os.environ.get("USERS", "400")
SPAWN = os.environ.get("SPAWN", "80")
SMART = os.environ.get("SMART", "0") == "1"  # partition-aware client (scales)


def sh(args, **kw):
    return subprocess.run(args, check=True, **kw)


def container(n, i):
    return f"scalekv-n{n}-node{i}"


def cleanup(n):
    for i in range(n):
        subprocess.run(["docker", "rm", "-f", container(n, i)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def start_cluster(n):
    peers = ",".join(f"{container(n, i)}:8000" for i in range(n))
    for i in range(n):
        host_port = BASE_PORT + i
        sh([
            "docker", "run", "-d", "--name", container(n, i),
            "--network", NETWORK, f"--cpus={CPUS}",
            "-p", f"{host_port}:8000",
            "-e", f"NODE_ID=node{i}",
            "-e", f"NODE_ADDR={container(n, i)}:8000",
            "-e", f"PEERS={peers}",
            "-e", "REPLICATION_FACTOR=2",
            "-e", "WRITE_CONCERN=one",
            "-e", "RATE_LIMIT=1000000",
            "-e", "RATE_BURST=50000",
            "-e", "MAX_INFLIGHT=1024",
            IMAGE,
        ], stdout=subprocess.DEVNULL)


def wait_healthy(n, timeout=60):
    deadline = time.time() + timeout
    for i in range(n):
        url = f"http://127.0.0.1:{BASE_PORT + i}/health"
        while time.time() < deadline:
            try:
                if httpx.get(url, timeout=1).status_code == 200:
                    break
            except Exception:
                time.sleep(0.4)
        else:
            raise RuntimeError(f"node{i} (port {BASE_PORT + i}) never healthy")


def run_one(n):
    cleanup(n)
    start_cluster(n)
    try:
        wait_healthy(n)
        mode = "smart" if SMART else "random-entry"
        print(f"[n={n}] cluster healthy ({CPUS} cpu/node, {mode} client), running locust {DURATION} ...")
        os.makedirs(RESULTS, exist_ok=True)
        prefix = os.path.join(RESULTS, f"docker_n{n}")
        env = dict(os.environ)
        env["SCALEKV_NODES"] = ",".join(f"127.0.0.1:{BASE_PORT + i}" for i in range(n))
        env["SCALEKV_RING"] = ",".join(f"{container(n, i)}:8000" for i in range(n))
        env["SCALEKV_LOCAL_PORTS"] = "1"  # smart client maps node index -> localhost port
        locustfile = "locustfile_smart.py" if SMART else "locustfile.py"
        sh([PY, "-m", "locust", "-f", os.path.join(HERE, locustfile),
            "--headless", "-u", USERS, "-r", SPAWN, "-t", DURATION,
            "--csv", prefix, "--only-summary", "--exit-code-on-error", "0"],
           cwd=ROOT, env=env)
        machine = f"local-{CPUS}cpu-{'smart' if SMART else 'random'}"
        sh([PY, os.path.join(HERE, "aggregate.py"),
            "--stats", f"{prefix}_stats.csv", "--nodes", str(n),
            "--machine", machine, "--label", "docker"])
    finally:
        cleanup(n)


def main():
    counts = [int(x) for x in (sys.argv[1:] or ["1", "3", "5"])]
    print("building image ...")
    sh(["docker", "build", "-t", IMAGE, os.path.join(ROOT, "scalekv")],
       stdout=subprocess.DEVNULL)
    subprocess.run(["docker", "network", "create", NETWORK],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    summ = os.path.join(RESULTS, "summary.csv")
    if os.path.exists(summ):
        os.remove(summ)
    for n in counts:
        run_one(n)
    sh([PY, os.path.join(HERE, "plot.py")])
    print("\nDone. See bench/results/summary.csv + throughput_vs_nodes.png")


if __name__ == "__main__":
    main()
