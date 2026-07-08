# T08 — Run scaling experiments (a/b/c) + bonus machine-type sweep

**Epic:** E6 Measurement · **Milestone:** M4 · **Depends on:** T07
**Requirements:** #2a–c (1/3/5 nodes), #2d **bonus +5** (more performant machines)

## Goal
Produce the actual numbers: horizontal scaling on the base instance, plus the bonus
vertical/performance comparison on a beefier instance.

## Experiment matrix
| Run | node_count | machine_type | Purpose |
|-----|-----------|--------------|---------|
| a | 1 | e2-small | baseline (req 2a) |
| b | 3 | e2-small | horizontal scale (req 2b) |
| c | 5 | e2-small | horizontal scale (req 2c) |
| a' | 1 | e2-standard-2 | **bonus**: perf machine vs a |
| b' | 3 | e2-standard-2 | **bonus**: perf machine vs b |
| c' | 5 | e2-standard-2 | **bonus**: perf machine vs c |

## Tasks
- [ ] For each row: `terraform apply` → warm up → run T07 sweep (≥3 reps) → save CSV → `terraform destroy`.
- [ ] Watch GCP spend between runs; keep total under the $50 grant (short-lived clusters, one zone).
- [ ] Compute scaling efficiency (ops/s per node) and discuss sub-/super-linearity.
- [ ] Build two figures: (1) throughput vs node_count for both machine types overlaid; (2) base vs performant delta per config (the bonus deliverable).
- [ ] Note observed bottlenecks (network hop, coordinator CPU, hot keys) for the limitations slide.

## Acceptance criteria
- Complete result set for a/b/c (required) and a'/b'/c' (bonus) with mean ± variance.
- A clear throughput-scaling story + an honest note on where linearity breaks down.
- Spend stayed within budget; clusters destroyed after each run.
