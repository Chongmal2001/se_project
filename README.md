# ScaleKV: a distributed key-value store

A key-value store built from scratch for the Scalability Engineering (SS26)
prototyping assignment. It scales horizontally and vertically, keeps stateless
and stateful components separate, protects itself from overload, and adds two
scalability strategies from the lecture: consistent-hash sharding and
leader/follower replication.

## Architecture

![Architecture](docs/architecture.png)

Every node is one GCP VM running the same image. Configuration (peer list,
replication factor) is passed in through environment variables at boot. Each node
has two parts:

- **Stateless tier**: HTTP API, token-bucket rate limiter, admission control,
  consistent-hash router, and the replication coordinator. It holds no durable
  state, only the ring (derived from the peer list) and some counters.
- **Stateful store**: an in-memory map plus an append-only log on local disk. It
  owns one shard of the keyspace and replicas of others.

A client can hit any node. That node rate-limits and admission-checks the
request, hashes the key onto the ring to find its replica set `[leader,
follower, ...]`, sends writes to the leader (which replicates to followers), and
serves reads locally when it holds a replica. The benchmark uses a partition-aware
client that sends each request straight to the key's owner.

### Stateless vs stateful split

| Layer | Modules | Durable state |
|---|---|---|
| Stateless | `app/main.py`, `core/ring.py`, `core/ratelimit.py`, `core/admission.py`, `core/peer.py`, `core/replication.py` | none, only the ring config and counters |
| Stateful | `core/storage.py` | in-memory map + append-only log on disk |

Restarting the stateless tier loses nothing; all durable state lives in the
storage engine.

## How each requirement is met

| Req | Implementation | Code |
|---|---|---|
| 1. state + separation | storage engine vs stateless API/router | `core/storage.py`, `app/`, `core/ring.py` |
| 2. horizontal + vertical scaling | `node_count` (1/3/5) and `machine_type` Terraform variables; sharding spreads load | `infra/`, `core/ring.py` |
| 2d. bonus, faster machines | rerun on `e2-standard-2` | `infra/variables.tf` |
| 3. overload mitigation | token bucket + admission/load-shed + per-peer cap/timeout/circuit-breaker | `core/ratelimit.py`, `core/admission.py`, `core/peer.py`, `core/breaker.py` |
| 4a. sharding | consistent hash ring with virtual nodes | `core/ring.py` |
| 4b. replication | leader/follower, read-scaling, failover, last-writer-wins | `core/replication.py`, `core/storage.py` |

### Compliance with the assignment rule

All logic for requirements 1 to 4 is written by hand in the modules above.
Libraries are used only at the infrastructure level the assignment allows:
FastAPI/uvicorn (web server), httpx (HTTP client), and the standard library
(hashing, file I/O). Nothing off the shelf implements rate limiting, sharding, or
replication, and no auto-scaling cloud service is used. Clusters are fixed-size
and provisioned by Terraform.

## Results

Measured on Compute Engine (`europe-west1-b`), load driven from a separate
8-vCPU VM. Full detail in [`bench/RESULTS.md`](bench/RESULTS.md).

| Nodes | e2-small (req/s) | e2-standard-2 (req/s) |
|------:|-----------------:|----------------------:|
| 1 | 1608 | 2048 |
| 3 | 3907 | 4676 |
| 5 | 5393 | 5260 |

![Throughput](bench/results/throughput_vs_nodes.png)

## Run locally

Docker Compose, 3-node cluster:

```bash
docker compose up --build
# entry points: http://localhost:8000  :8001  :8002  (any node works)
curl -X PUT http://localhost:8000/kv/foo -d 'hello'
curl        http://localhost:8001/kv/foo      # routed + replicated
curl        http://localhost:8002/ring        # key distribution
curl        http://localhost:8000/metrics
```

Single node without Docker:

```bash
python -m venv .venv && .venv/Scripts/activate    # Windows
pip install -r scalekv/requirements.txt
cd scalekv && uvicorn app.main:app --port 8000
```

Tests and end-to-end smoke test:

```bash
pip install pytest
python -m pytest scalekv/tests          # ring + storage unit tests
python scalekv/tests/smoke_test.py      # 3-node cluster: routing, replication, failover
```

## Deploy to GCP

Prerequisites: a GCP project with billing, `gcloud auth application-default
login`, Terraform >= 1.5, and this repo pushed (the VMs clone and build it).

```bash
cd infra
cp example.tfvars terraform.tfvars     # set project_id
terraform init

# The three assignment configs (same machine type within each):
terraform apply -var node_count=1      # config a
terraform apply -var node_count=3      # config b
terraform apply -var node_count=5      # config c

terraform output entry_urls            # where to send traffic
terraform destroy                      # tear down to protect the budget
```

Each config is a fresh deploy so every node boots knowing the full membership.
Bonus (req 2d): rerun the three configs with `-var machine_type=e2-standard-2`.

### Scaling process

- Scale out/in: change `node_count`. The ring is rebuilt from the new peer set,
  so consistent hashing remaps only about `1/N` of keys. Throughput rises because
  keys and their load spread across more nodes.
- Scale up/down: change `machine_type`. More CPU and network per node raises the
  single-node ceiling with no code change.

## Benchmark

Drive load from a separate VM in the same zone so the generator is not the
bottleneck. Install Locust in a venv there, then for each deployed config:

```bash
# on the load-generator VM
SCALEKV_RING=<internal ip:port,...> KEYSPACE=5000 python bench/populate.py
SCALEKV_RING=<internal ip:port,...> KEYSPACE=5000 READ_RATIO=0.9 \
  python -m locust -f bench/locustfile_smart.py --headless -u 800 -r 200 -t 40s \
  --processes 8 --csv /tmp/run --only-summary --exit-code-on-error 0
```

Then aggregate and plot on your machine:

```bash
python bench/aggregate.py --stats run_stats.csv --nodes 3 --machine e2-small
python bench/plot.py       # writes bench/results/throughput_vs_nodes.png
```

`bench/gcp_bench.ps1` automates the per-config run (fetch internal IPs, populate,
run Locust on the load-gen VM, copy results back, aggregate). A CPU-limited local
version, `bench/run_local_docker.py`, reproduces the pipeline without GCP.

## Known limitations

- Hot keys: a single very hot key lands on one leader, and sharding cannot split
  one key. Only replication helps, and only for reads.
- Write amplification: replication factor R multiplies write work.
- Coordinator hop: a request not owned locally costs one extra internal hop.
- Consistency: `WRITE_CONCERN=one` is eventually consistent; `quorum` trades
  throughput for stronger reads (CAP/PACELC).
- Durability: the append-only log is flushed (survives a process kill) but not
  fsynced on every write (would survive power loss), a deliberate throughput
  trade-off.
- The 5-node numbers are limited by a single load generator, not the cluster
  (see `bench/RESULTS.md`).

## Repo layout

```
scalekv/   app/ (stateless tier), core/ (ring, storage, ratelimit, admission, breaker, peer, replication), tests/
infra/     Terraform (main.tf, variables.tf, outputs.tf, startup.sh)
bench/     locustfile.py, locustfile_smart.py, populate.py, aggregate.py, plot.py, gcp_bench.ps1
docs/      architecture figure
```
