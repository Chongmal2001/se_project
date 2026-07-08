# T07 — Benchmark harness (Locust) + metric collection

**Epic:** E6 Measurement · **Milestone:** M4 · **Depends on:** T06
**Requirement:** #2 (track a performance metric expected to scale)

## Goal
A repeatable load test that measures **throughput (ops/s)** and latency (p50/p95/p99) at
saturation, so we can show the metric scaling with node count.

## Tasks
- [ ] `bench/locustfile.py`: mixed workload (e.g. 80% GET / 20% PUT) over a key space large enough to spread across shards. Configurable read/write mix + key cardinality.
- [ ] Drive load from a **separate** machine/VM (not a cluster node) so the load generator isn't a bottleneck or competing for CPU.
- [ ] Ramp users until throughput plateaus (find saturation); record peak sustained ops/s + latency percentiles per config.
- [ ] Export results to `bench/results/*.csv` (config, node_count, machine_type, ops/s, p50, p95, p99, error%).
- [ ] `bench/plot.py`: throughput-vs-nodes line chart + latency bars (matplotlib). Produces the **required scalability-results slide figure**.
- [ ] Sanity: confirm 429/503 from T04 show up as controlled errors past saturation, not timeouts.

## Acceptance criteria
- One command runs a full config sweep and writes CSV + PNG.
- Throughput numbers are stable across repeated runs (report mean of ≥3 runs).
- Output figure is directly usable on the results slide.
