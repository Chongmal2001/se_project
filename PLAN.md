# ScaleKV — Prototyping Assignment Plan

A from-scratch **distributed key-value store** in Python, deployed on GCP Compute Engine
VMs via Terraform, built to demonstrate horizontal + vertical scaling, self-implemented
overload protection, and two additional scalability strategies grounded in the lecture
content (sharding + replication).

> **Course:** Scalability Engineering, SS26 · **Group of 2** · **Demo:** July 13, 2026 ·
> **Submission:** July 12, 2026 23:59 (ISIS, .zip with slides + repo link).

---

## 1. Why this design

| Driver | Decision |
|---|---|
| Cleanest stateless/stateful split | KV store: stateless API+router tier vs. stateful storage engine |
| A metric that *genuinely* scales with nodes | Throughput (ops/s) — sharding spreads keys, so aggregate capacity grows with node count |
| Two extra strategies must be **lecture content** | Sharding (consistent hashing) + leader/follower replication — both explicitly in `02-Scaling Stateful Services` |
| "No libraries that solve reqs 1–4 directly" | We hand-roll the hash ring, rate limiter, load shedding, replication. Web framework / httpx / disk I/O libs are allowed (auth/logging/DB-access level) |
| "No auto-scaling cloud services" | Fixed-size clusters provisioned by Terraform (`node_count` var = 1/3/5). No MIG autoscaler, no managed LB doing the routing |
| $50 GCP budget | Cheap base instance (`e2-small`); bonus runs on `e2-standard-2`; clusters torn down between benchmark runs |

## 2. Architecture (one VM = one node)

Every node runs the **same Docker image** and plays both roles; config (peer list, ring
params) is injected via env at deploy time.

```
                 ┌─────────────────────────────────────────────────┐
   client ──────▶│  NODE  (Compute Engine VM)                       │
 (Locust)        │                                                  │
                 │  ┌────────── STATELESS layer ──────────────┐     │
                 │  │  HTTP API  (GET/PUT/DELETE /kv/{key})    │     │
                 │  │  Token-bucket rate limiter   (req 3)     │     │
                 │  │  Admission control / load shed (req 3)   │     │
                 │  │  Consistent-hash router      (req 4a)    │     │
                 │  │  Replication coordinator     (req 4b)    │     │
                 │  └──────────────────┬───────────────────────┘     │
                 │                     │ intra-cluster RPC (httpx)    │
                 │  ┌──────────────────▼───── STATEFUL layer ───┐     │
                 │  │  Storage engine: in-mem dict + AOF on disk │     │
                 │  │  Owns 1 partition + replicas of others     │     │
                 │  └────────────────────────────────────────────┘    │
                 └─────────────────────────────────────────────────┘
        peers ◀───────────────── consistent hash ring ───────────────▶ peers
```

**Request flow:** client hits *any* node (coordinator) → rate-limit + admission check →
hash key onto ring → forward to primary (writes) or any replica (reads) → primary applies
+ replicates to R-1 followers → ack. Stateless layer scales freely; stateful layer is
partitioned and replicated.

## 3. Requirement → implementation map

| Req | How we satisfy it | Tickets |
|---|---|---|
| **1** State + stateless/stateful separation | Stateless API/router vs stateful storage engine, separate modules, no client state in API tier | T02, T03 |
| **2** Vertical + horizontal scaling, measured | `node_count` (1/3/5) + `machine_type` Terraform vars; throughput measured with Locust | T06, T07, T08 |
| **2d** Bonus: more performant machines | Re-run a/b/c on `e2-standard-2`; compare plots | T07, T08 |
| **3** Overload mitigation (self-built) | Token-bucket rate limiter + bounded-concurrency load shedding + peer timeouts/circuit breaker | T04 |
| **4** Two more lecture strategies | (a) consistent-hashing **sharding**, (b) leader/follower **replication** w/ read-scaling + failover | T03, T05 |

## 4. Tech stack

- **Language:** Python 3.11.
- **HTTP:** FastAPI + uvicorn (allowed — it's a web server, not a scalability strategy).
  uvicorn `--workers` also gives us a vertical-scaling lever (use more cores).
- **Intra-cluster RPC:** httpx (async).
- **Persistence:** append-only log file per node, replayed on startup.
- **Packaging:** one Docker image, behavior driven by env vars.
- **IaC:** Terraform → GCE instances, firewall, startup script.
- **Load generator:** Locust (Python-native). Metric: throughput (ops/s) + p50/p95/p99 latency.

## 5. Milestones (work backward from July 12)

| # | Milestone | Target | Tickets |
|---|---|---|---|
| M0 | Repo + skeleton + local single-node KV runs | week 1 | T01, T02, T03 |
| M1 | Sharding + replication working locally (3-node via docker-compose) | week 2 | T03, T05 |
| M2 | Overload mitigation + correctness under load | week 2–3 | T04 |
| M3 | Terraform deploy: 1/3/5 nodes on GCP | week 3 | T06 |
| M4 | Benchmark harness + run a/b/c + **bonus** machine-type sweep | week 3–4 | T07, T08 |
| M5 | Docs, architecture figure, README reproducibility, slides | final week | T09, T10 |

## 6. Budget & risk notes

- **Budget:** base `e2-small` ×5 for ~hours of benchmarking is a few $; bonus `e2-standard-2`
  similar. **Always `terraform destroy` after each benchmark session.** Stay in one region/zone.
- **Allowed-library risk:** keep all of reqs 1–4 logic in our own modules (`ring.py`,
  `ratelimit.py`, `replication.py`, `admission.py`) so it's auditable that nothing off-the-shelf
  solves them. Document this explicitly in the README.
- **Scaling-limit honesty (graded):** hot keys / skewed workloads, replication write
  amplification, single-coordinator hop, and cross-node network as bottlenecks — discuss on the
  limitations slide.

See `tickets/` for the full breakdown.
