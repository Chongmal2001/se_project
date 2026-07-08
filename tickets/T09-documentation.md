# T09 — Documentation & reproducibility

**Epic:** E7 Delivery · **Milestone:** M5 · **Depends on:** T06, T08
**Requirement:** repo docs — architecture figure, stateless/stateful split, scaling process, reproducible deploy

## Goal
Make the repo fully self-explanatory and the deployment reproducible "exactly" from docs —
this is explicitly graded.

## Tasks
- [ ] **Architecture figure** (`docs/architecture.*`) — the required diagram: nodes, stateless vs stateful layers, ring, replication, request flow.
- [ ] README sections:
  - Overview + architecture (with figure) and how each component maps to reqs 1–4.
  - **Stateless vs stateful split** — which modules, why.
  - **Scale-out/in & scale-up/down process** — how `node_count` / `machine_type` change behavior; measured elasticity impacts.
  - **Overload mitigation** explanation (req 3).
  - **Reproduce the deployment** — exact `terraform`/`docker` commands, prerequisites, GCP setup, grant code usage.
  - **Run benchmarks** — exact Locust commands + how to regenerate figures.
  - Explicit statement that reqs 1–4 logic is hand-rolled (which modules), no off-the-shelf scalability libs / autoscalers.
  - Known limitations / edge cases (hot keys, write amplification, single-hop coordinator).
- [ ] Verify reproducibility: a teammate (or fresh clone) follows README only and reaches a working 3-node cluster.

## Acceptance criteria
- A grader can reproduce the deployment using only the repo docs.
- Architecture figure present; stateless/stateful split and scaling process clearly described.
- Compliance with the "no auto-solving libraries" rule is explicitly documented.
