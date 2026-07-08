# T03 — Stateless API tier + consistent-hashing sharding

**Epic:** E2 Stateless tier + sharding · **Milestone:** M0→M1 · **Depends on:** T02
**Requirements:** #1 (stateless component + separation), #4a (sharding — extra strategy)

## Goal
The stateless front door + the **sharding strategy**: a hand-rolled consistent hash ring
that maps each key to an owning node, so data is partitioned across the cluster and
aggregate throughput grows with node count.

## Tasks
- [ ] `core/ring.py`: consistent hash ring with **virtual nodes** (e.g. 128 vnodes/physical node) over a stable hash (sha1 of key). `primary(key)` + `replicas(key, R)` returning the next R distinct physical nodes clockwise.
- [ ] Ring built from a static peer list passed via env (`PEERS=ip1:port,ip2:port,...`) — no coordination service, no cloud discovery.
- [ ] `app/` FastAPI public API: `GET/PUT/DELETE /kv/{key}`. This tier holds **no durable state** — only the ring (derived config) + ephemeral counters.
- [ ] Coordinator logic: hash key → if owner is self, call local storage; else forward via httpx to owner's `/internal/kv/...`.
- [ ] `GET /ring` debug endpoint to visualize key→node mapping (useful for the demo).
- [ ] Tests: key distribution roughly uniform across nodes; same key always maps to same primary; adding a node only remaps ~1/N keys (consistent-hashing property — good talking point).

## Acceptance criteria
- A 3-node local cluster (docker-compose) serves any key from any entry node, routing to the correct owner.
- Stateless tier provably keeps no user data (restarting an API-only process loses nothing).
- Key distribution across nodes is within ~±15% of uniform for a random keyset.
