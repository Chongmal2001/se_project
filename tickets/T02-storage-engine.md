# T02 — Stateful storage engine (in-mem + append-only log)

**Epic:** E1 Stateful core · **Milestone:** M0 · **Depends on:** T01
**Requirement:** #1 (state / stateful component)

## Goal
The single stateful component: a local KV engine that persists writes durably and can be
restarted without data loss. This is the "stateful" half of the stateless/stateful split.

## Tasks
- [ ] `core/storage.py`: `get(key)`, `put(key, value, version)`, `delete(key, version)` over an in-memory dict.
- [ ] Append-only log (AOF): every mutating op appended to `data/<node>.aof` (op, key, value, version, ts) before ack.
- [ ] On startup, replay AOF to rebuild memory state.
- [ ] Per-key version/timestamp (monotonic) — needed later for replication conflict resolution (last-writer-wins).
- [ ] Local HTTP endpoints for the *storage* role only: `PUT/GET/DELETE /internal/kv/{key}` (called by coordinators/peers, not end users).
- [ ] Unit tests: put→get, delete, overwrite, restart-and-replay.

## Acceptance criteria
- Killing and restarting the process preserves all previously acked writes.
- Storage layer has **no** awareness of clustering/routing — it only stores what it's told.
- State is cleanly isolated in this module (separation-of-state best practice, req 1).
