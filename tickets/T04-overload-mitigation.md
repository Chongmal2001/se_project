# T04 — Overload mitigation (rate limiting + load shedding + circuit breaking)

**Epic:** E3 Resilience · **Milestone:** M2 · **Depends on:** T03
**Requirement:** #3 (scaled component must not overload another — self-implemented)

## Goal
Self-built protection so that under very high load, no node can overwhelm a downstream
node. **No rate-limiting / resilience libraries** — all logic is ours and auditable.

## Tasks
- [ ] `core/ratelimit.py`: hand-rolled **token-bucket** per node (configurable rate + burst). Reject over-rate requests with HTTP `429` + `Retry-After`.
- [ ] `core/admission.py`: bounded in-flight concurrency (our own counter/semaphore). When in-flight ≥ limit → **load shed** with `503` instead of queuing unboundedly (backpressure to the client).
- [ ] Per-peer outbound concurrency cap + timeout on intra-cluster RPC, so a slow storage node can't cause unbounded pile-up on coordinators.
- [ ] Minimal **circuit breaker** per peer: after N consecutive timeouts, fast-fail calls to that peer for a cooldown window (isolates a sick node).
- [ ] Expose counters (`/metrics`: accepted, rate-limited, shed, breaker-open) for the demo + benchmark plots.
- [ ] Load test that pushes past capacity and confirms: downstream latency stays bounded, errors are *shed* (429/503) not cascading timeouts.

## Acceptance criteria
- Under 2–3× saturating load, a downstream node's p99 latency stays bounded (no collapse); excess load is rejected with 429/503, not silently dropped or cascaded.
- All four mechanisms (token bucket, admission/load-shed, peer cap+timeout, breaker) are in our own modules with no third-party scalability lib.
- README + slide clearly explain the mitigation (req 3 explicitly asks for this).
