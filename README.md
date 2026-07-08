# ScaleKV — a from-scratch distributed key-value store

A horizontally + vertically scalable key-value store built for the Scalability
Engineering (SS26) prototyping assignment. It demonstrates a clean
stateless/stateful split, self-implemented overload protection, and two extra
lecture-grounded scalability strategies: **consistent-hashing sharding** and
**leader/follower replication**.

> Planning lives in [`PLAN.md`](PLAN.md) and [`tickets/`](tickets/).

## Architecture

Every node (one GCP VM) runs the **same image** and plays two roles. Config
(peer list, replication factor) is injected via env at boot.

```
                 ┌─────────────────────────────────────────────────┐
   client ──────▶│  NODE  (Compute Engine VM)                       │
 (Locust)        │  ┌────────── STATELESS layer ──────────────┐     │
                 │  │  HTTP API  (GET/PUT/DELETE /kv/{key})    │     │
                 │  │  Token-bucket rate limiter   (req 3)     │     │
                 │  │  Admission control / load shed (req 3)   │     │
                 │  │  Consistent-hash router      (req 4a)    │     │
                 │  │  Replication coordinator     (req 4b)    │     │
                 │  └──────────────────┬───────────────────────┘     │
                 │   intra-cluster RPC (httpx, per-peer cap+breaker) │
                 │  ┌──────────────────▼───── STATEFUL layer ───┐     │
                 │  │  Storage: in-mem map + append-only log     │     │
                 │  │  Owns 1 partition + replicas of others     │     │
                 │  └────────────────────────────────────────────┘    │
                 └─────────────────────────────────────────────────┘
        peers ◀───────────────── consistent hash ring ───────────────▶ peers
```

A client may hit **any** node (the *coordinator*). The coordinator rate-limits,
admission-checks, hashes the key onto the ring to find the replica set
`[leader, follower…]`, sends writes to the leader (which fans out to followers)
and spreads reads across replicas.

> Replace this ASCII with `docs/architecture.png` for the slides (T09).

### Stateless vs stateful split
| Layer | Module(s) | State? |
|---|---|---|
| Stateless | `app/main.py`, `core/ring.py`, `core/ratelimit.py`, `core/admission.py`, `core/peer.py`, `core/replication.py` | none durable — only derived ring config + ephemeral counters |
| Stateful | `core/storage.py` | in-memory map + append-only log on local disk |

The stateless tier can be restarted freely with zero data loss; all durable
state is isolated in the storage engine.

## Requirement → implementation map
| Req | Implementation | Code |
|---|---|---|
| 1 — state + separation | stateful storage engine vs stateless API/router | `core/storage.py` vs `app/`, `core/ring.py` |
| 2 — horizontal + vertical scaling | `node_count` (1/3/5) + `machine_type` Terraform vars; sharding spreads load | `infra/`, `core/ring.py` |
| 2d — **bonus** perf machines | re-run on `e2-standard-2` | `infra/variables.tf` |
| 3 — overload mitigation | token bucket + admission/load-shed + per-peer cap/timeout/circuit-breaker | `core/ratelimit.py`, `core/admission.py`, `core/peer.py`, `core/breaker.py` |
| 4a — sharding | consistent hash ring w/ virtual nodes | `core/ring.py` |
| 4b — replication | leader/follower, read-scaling, failover, LWW | `core/replication.py`, `core/storage.py` |

### Compliance note (assignment rule)
All logic for requirements 1–4 is **hand-written** in the modules above. We use
libraries only at the allowed "infrastructure" level: FastAPI/uvicorn (web
server), httpx (HTTP client), and the Python stdlib (hashing, file I/O). **No**
library implements rate limiting / sharding / replication for us, and **no**
auto-scaling cloud service is used — clusters are fixed-size, provisioned by
Terraform.

## Run locally

### Option A — docker-compose (3-node cluster)
```bash
docker compose up --build
# entry points: http://localhost:8000  :8001  :8002  (hit any node)
curl -X PUT  http://localhost:8000/kv/foo -d 'hello'
curl         http://localhost:8001/kv/foo      # served via routing+replication
curl         http://localhost:8002/ring        # key distribution
curl         http://localhost:8000/metrics
```

### Option B — Python venv (no Docker)
```bash
python -m venv .venv && .venv/Scripts/activate    # (Windows)
pip install -r scalekv/requirements.txt
cd scalekv && uvicorn app.main:app --port 8000    # single node
```

### Tests + end-to-end smoke test
```bash
pip install pytest
python -m pytest scalekv/tests          # ring + storage unit tests
python scalekv/tests/smoke_test.py      # spawns a 3-node cluster: routing,
                                        # replication, failover, metrics
```

## Deploy to GCP (Terraform)

Prereqs: a GCP project on your $50 grant, `gcloud auth application-default login`,
Terraform ≥ 1.5, and your repo pushed publicly (the VMs clone + build it).

```bash
cd infra
cp example.tfvars terraform.tfvars     # set project_id, repo_url
terraform init

# Assignment configs (same instance type within each):
terraform apply -var-file=terraform.tfvars -var node_count=1   # config a
terraform apply -var-file=terraform.tfvars -var node_count=3   # config b
terraform apply -var-file=terraform.tfvars -var node_count=5   # config c

terraform output entry_urls          # where to send traffic
terraform output scalekv_nodes_env   # for SCALEKV_NODES below

terraform destroy                    # ALWAYS tear down to protect the budget
```

**Bonus (req 2d):** repeat the three applies with `-var machine_type=e2-standard-2`.

### Scaling process
- **Scale out/in (horizontal):** change `node_count`. The ring is rebuilt from the
  new peer set; consistent hashing remaps only ~`1/N` of keys. Aggregate
  throughput rises because keys (and their load) spread across more nodes.
- **Scale up/down (vertical):** change `machine_type`. More CPU/network per node
  raises single-node ceiling; same code, no app changes.

## Benchmark (throughput metric)

```bash
pip install locust matplotlib
# point at the deployed cluster:
$env:SCALEKV_NODES = (terraform -chdir=infra output -raw scalekv_nodes_env)
locust -f bench/locustfile.py --headless -u 300 -r 50 -t 60s \
       --csv bench/results/n3_base --only-summary --exit-code-on-error 0
python bench/aggregate.py --stats bench/results/n3_base_stats.csv --nodes 3 --machine e2-small
python bench/plot.py      # -> bench/results/throughput_vs_nodes.png
```

Drive load from a **separate** VM so the generator isn't the bottleneck. Run the
full matrix (1/3/5 × base/performant) per [`tickets/T08`](tickets/T08-scaling-experiments.md).

A local proof-of-pipeline driver also exists:
```bash
python bench/run_local.py 1 3   # spins local clusters, runs locust, plots
```
Note: on a single machine, more nodes is *slower* (shared cores + loopback hops),
so real scaling numbers must come from the multi-VM deployment.

## Known limitations (be honest — it's graded)
- **Hot keys / skew:** a single very hot key lands on one leader; sharding can't
  split a single key. Mitigated only by replication for reads.
- **Write amplification:** replication factor R multiplies write work.
- **Coordinator hop:** a request not owned locally costs one extra intra-cluster
  hop (latency floor on small clusters).
- **Consistency:** `WRITE_CONCERN=one` is eventually consistent (AP-leaning);
  `quorum` trades throughput for stronger reads (CAP/PACELC).
- **Durability:** AOF is `flush()`ed (survives process kill) but not `fsync()`ed
  every write (would survive power loss) — a deliberate throughput trade-off.

## Repo layout
```
scalekv/   app/ (stateless tier) · core/ (ring, storage, ratelimit, admission, breaker, peer, replication) · tests/
infra/     Terraform (main.tf, variables.tf, outputs.tf, startup.sh)
bench/     locustfile.py · aggregate.py · plot.py · run_local.py
docs/      architecture figure (add for slides)
PLAN.md  tickets/
```
