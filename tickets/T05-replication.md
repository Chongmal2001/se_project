# T05 — Leader/follower replication (read-scaling + failover)

**Epic:** E4 Replication · **Milestone:** M1 · **Depends on:** T03
**Requirement:** #4b (replication — second extra strategy, lecture content)

## Goal
Replicate each partition to R nodes (leader + followers) for fault tolerance and
read-scaling — the lecture's "standard mechanism of scaling out." Hand-rolled.

## Tasks
- [ ] Each key's primary (from ring) is its **leader**; followers = next R-1 nodes clockwise. `R = min(configured_R, node_count)` so single-node config still works.
- [ ] **Writes:** coordinator → leader applies + forwards to followers. Configurable write ack: `W=1` (leader only, async fanout) vs `W=quorum` (wait for majority) — lets us *demo the consistency/throughput trade-off* (ties to CAP/PACELC lecture slide).
- [ ] **Reads:** coordinator may read from any replica (round-robin) → read-scaling. Last-writer-wins via version/timestamp from T02 to resolve stale replicas.
- [ ] **Failover demo:** kill the leader node → a follower serves reads; on leader return, it catches up via AOF/anti-entropy (simple re-sync of missed keys).
- [ ] Tests: write to leader is visible on followers; reads survive 1 node down (for R≥2); LWW resolves conflicting versions deterministically.

## Acceptance criteria
- With R≥2, killing one node loses no acked data and reads still succeed (availability under failure — lecture's "why replication").
- Read throughput visibly increases when reads are spread across replicas vs leader-only.
- Write path documents the W (quorum vs async) trade-off; choice is configurable.
