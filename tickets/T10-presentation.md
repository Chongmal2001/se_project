# T10 — Presentation (5 min) — hand-authored

**Epic:** E7 Delivery · **Milestone:** M5 · **Depends on:** T08, T09
**Deliverable:** 5-minute talk for July 13 + slides in the ISIS .zip

> ⚠️ Rule: slides and talk must **not** be AI-generated. Write these yourselves.

## Required slide content (from the brief)
- [ ] **Architecture** — the figure; why this design; how reqs 1–4 are implemented.
- [ ] **Scalability results** — *exactly one* slide with the chosen metric (throughput vs 1/3/5 nodes), from T08. Overlay bonus machine-type comparison if doing the bonus.
- [ ] **Overload mitigation** — how a scaled component can't overload another (req 3).
- [ ] **The two extra strategies** — sharding + replication, tied to lecture content.
- [ ] **Limitations** — where linear scaling breaks (hot keys, write amplification, coordinator hop, network), honest edge cases.

## Tasks
- [ ] Draft slides (~5–7 slides for 5 min). Practice timing.
- [ ] Prepare a short **live/recorded demo**: PUT/GET across the cluster, kill a node → reads survive (replication), push load → see 429/503 shedding (overload mitigation).
- [ ] Final submission .zip: slides + repo link (or grant access to the listed instructor accounts if private).

## Acceptance criteria
- Talk fits in 5 minutes and covers all required points.
- Results slide matches the repo's measured data.
- Demo shows scaling, failover, and overload protection live.
- Submitted to ISIS before July 12, 23:59.
