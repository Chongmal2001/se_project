# ScaleKV: a distributed key-value store

A key-value store built from scratch for the Scalability Engineering (SS26)
prototyping assignment. It scales horizontally and vertically, keeps stateless
and stateful components separate, protects itself from overload, and adds two
further strategies from the lecture beyond what requirements 1-3 already
needed: a per-gateway read cache and leader/follower replication. (Sharding is
also in here and is essential to how the system works, but it's requirement
2's own mechanism, not counted as one of these two -- see below.)

## Architecture

![Architecture](docs/architecture.png)

Every node is one GCP VM running **two separate containers built from the same
image**:

- **Gateway (stateless)**: HTTP API, token-bucket rate limiter, admission
  control, consistent-hash router, replication coordinator, and a small
  read-through cache in front of the backend. It holds no *durable* state at
  all -- not even a data directory. Every read or write that isn't a cache hit
  goes out over HTTP: to its own node's storage service, or to a peer
  gateway's `/internal/*` for another shard. That means it can be killed,
  redeployed, or restarted without losing any data -- the cache is ephemeral
  and simply repopulates from misses, see "Read cache" below -- and could in
  principle be scaled to several replicas per shard.
- **Storage service (stateful)**: an in-memory map plus an append-only log on
  local disk. It owns one shard of the keyspace and replicas of others, knows
  nothing about peers, rings, or HTTP routing to other nodes, and is not
  reachable from outside its own VM (no published port, no firewall rule) --
  only its paired gateway can call it.

Configuration (peer list, replication factor, storage address) is passed in
through environment variables at boot. A client can hit any node's gateway.
That gateway rate-limits and admission-checks the request, hashes the key onto
the ring to find its replica set `[leader, follower, ...]`, sends writes to
the leader (which replicates to followers), and serves reads locally when it
holds a replica -- "locally" now meaning a call to its own storage service,
not an in-process function call. The benchmark uses a partition-aware client
that sends each request straight to the key's owner.

### Stateless vs stateful split

| Tier | Process/container | Modules | Durable state |
|---|---|---|---|
| Stateless | gateway (`app/main.py`) | `core/ring.py`, `core/ratelimit.py`, `core/bulkhead.py`, `core/peer.py`, `core/breaker.py`, `core/replication.py`, `core/storage_client.py` | none -- no data directory, only the ring config and counters |
| Stateful | storage service (`storage_service/main.py`) | `core/storage.py` | in-memory map + append-only log on disk |

This is enforced structurally, not just by convention: the gateway process
never imports `core/storage.py` and never opens a data directory. Killing and
replacing the gateway container for a node loses nothing and needs no replay,
because the data never lived there -- it lived in the paired storage
container the whole time. The two tiers can also be redeployed on different
schedules (e.g. ship a gateway bugfix without touching storage) and, since
they're separate processes, scaled independently of each other in principle
(more gateway replicas fronting one shard, or vice versa), even though this
repo's Terraform keeps them 1:1 per node for simplicity.

## How each requirement is met

| Req | Implementation | Code |
|---|---|---|
| 1. state + separation | storage service (own process/container) vs stateless gateway; gateway has zero durable state, proven by killing/replacing it without data loss or replay | `storage_service/`, `core/storage.py`, `app/`, `core/storage_client.py` |
| 2. horizontal + vertical scaling | `node_count` (1/3/5) and `machine_type` Terraform variables; sharding (`core/ring.py`) spreads load -- this is requirement 2's own mechanism, see the note below the table | `infra/`, `core/ring.py` |
| 2d. bonus, faster machines | rerun on `e2-standard-2` | `infra/variables.tf` |
| 3. overload mitigation | token bucket **+** partition-aware bulkheads (edge, internal, peer-outbound, storage) **+** circuit breakers, all hand-rolled | `core/ratelimit.py`, `core/bulkhead.py`, `core/peer.py`, `core/breaker.py`, `core/storage_client.py`, `app/main.py`, `storage_service/main.py` |
| 4a. read cache | TTL + bounded, read-through, per-gateway; hits bypass the edge bulkhead entirely (see "Read cache" below) | `core/cache.py`, `app/main.py` |
| 4b. replication | leader/follower, read-scaling, failover, last-writer-wins | `core/replication.py`, `core/storage.py` |

**Why sharding isn't listed as one of the two additional strategies:** it used to be, but on inspection it's requirement 2's own mechanism here, not something additional to it -- this README's own "Scale out/in" note (below) explains the node-count scaling numbers entirely in terms of consistent-hash remapping, and there's no other partitioning story in this codebase that requirement 2's evidence could instead rest on. Counting it again under requirement 4 would be the "same mechanism, counted twice" failure mode the assignment warns against. The read cache replaces it as the second strategy: it's genuinely independent of sharding, replication, and the bulkheads (it's what lets some requests skip all of them), and it's explicitly named in the lecture material ("Use caching.", "Use caching where possible (including CDNs!)").

### Overload mitigation: dependency isolation

Requirement 3 says scaling up/out must not make it possible to overload
another component. Rate limiting the arrival rate is necessary but not
sufficient for that: by **Little's Law**, `L = λ · W`, the number of requests
actually in flight (`L`, the thing that consumes memory, sockets, and CPU) is
arrival rate (`λ`) *times* how long each request takes to finish (`W`) -- and
`W` is not the same for every request. A request served from a healthy local
shard finishes in low single-digit milliseconds; one stuck waiting on a
struggling peer, or a write competing for the storage engine's lock and an AOF
flush, does not. Capping only `λ` (the token bucket) says nothing about how
many slow-`W` requests can pile up concurrently. That's what the admission
layer is for -- but a single flat concurrency counter has exactly the same
blind spot at the *pool* level: if one dependency goes slow, its requests sit
in the shared pool for a long time each, and a pool that doesn't distinguish
dependencies starts shedding requests to every *other*, perfectly healthy
dependency too. That defeats the point of sharding in the first place: the
protection mechanism has to know the same boundaries as the thing it
protects, or it winds up protecting nothing in particular.

**The fix is a bulkhead per dependency, not one pool for everything**
(`core/bulkhead.py`). Every place ScaleKV was doing (or needed) concurrency
limiting is partitioned along the boundary that actually matters for *that*
call:

| Where | Partitioned by | Why that boundary |
|---|---|---|
| Edge (`/kv/*`, `app/main.py`) | the key's shard owner (`ring.primary(key)`) | Matches the ring's own sharding boundary exactly: a client hammering one shard sheds only requests for *that* shard, not for others. |
| Internal (`/internal/*`, `app/main.py`) | the calling peer (`X-Scalekv-From` header, set by `PeerClient`) | Protects this node's capacity to serve *all* peers fairly; one peer forwarding too much (or an unidentified caller hitting the route directly, since the firewall opens the whole port) can't starve the others. Callers outside the known peer set get no reserved floor -- shared-pool-only, see below. |
| Peer-outbound (`core/peer.py`) | the destination peer | One slow/dead peer's calls can't consume the outbound capacity this node needs to keep talking to its *other* peers -- and this traffic can outlive the request that triggered it (`WRITE_CONCERN=one` replicates to followers in the background), so it isn't bounded by the edge bulkhead's own admission count the way local storage calls are. |
| Storage service (`storage_service/main.py`) | operation type (`read` / `write`) | A write holds its slot for longer (lock + AOF flush) than a read (in-memory lookup); by Little's Law a burst of slow writes would otherwise starve reads the engine could easily keep serving. |

Local storage calls from the gateway (`core/storage_client.py`) get a circuit
breaker but deliberately **no** bulkhead of their own: every such call is
awaited inside the lifetime of a request the edge/internal bulkheads already
admitted, so the number of concurrent calls to local storage is already
transitively bounded by those two. A fourth, redundant cap there would add
complexity without adding safety.

**Circuit breakers** (`core/breaker.py`) exist per dependency for the same
reason: one per peer (pre-existing) and now one for the local storage
dependency too, so a struggling instance fails fast instead of every caller
individually waiting out the full timeout. A dependency's own legitimate
backpressure (a `503` because *its* bulkhead is correctly shedding) does not
count as a breaker failure -- only actual errors (timeouts, connection
refused, 5xx bugs) do, since tripping the breaker on healthy backpressure
would turn one overloaded-but-fine dependency into a needlessly unreachable
one for the whole cooldown window.

#### Budget allocation: why soft, not hard or dynamic

Each bulkhead splits its total budget into a **guaranteed floor per
partition** plus a **shared overflow pool** any partition can borrow from
(soft allocation), rather than:

- **Hard allocation** (a fixed, non-borrowable slice per partition): gives the
  strongest isolation guarantee, but this cluster's load is not evenly
  spread -- the ring's own distribution across 3 nodes measures roughly
  346/311/343 out of 1000 sample keys, and the README's own "hot keys"
  limitation says a single key can concentrate arbitrarily more load on one
  shard. A hard split wastes the idle partitions' capacity precisely when an
  uneven, hot-key-skewed load is the normal case here, not the edge case.
- **Dynamic allocation** (continuously resizing each partition's floor based
  on live load/latency/error signals): the more capable option on paper, but
  it needs its own control loop, and it introduces exactly the kind of
  self-tuning, load-responsive behavior the assignment is wary of for the
  *actual* scalability strategies (rate limiting, sharding, replication) --
  building an auto-tuning resource allocator for the mechanism that's
  supposed to *guard against* overload risks quietly reintroducing the thing
  requirement 3 exists to prevent, and adds real correctness risk (races
  between a live resize and in-flight acquire/release) for a fixed,
  known-at-boot cluster that doesn't need it: node membership (`cfg.peers`)
  is static per deployment, set once at boot from Terraform's `node_count`,
  not something that changes while the process runs.
- **Soft allocation** sits in between: a guaranteed floor bounds the worst
  case (a struggling partition can be squeezed back to just its own floor, no
  further), while the shared pool means an idle partition's spare capacity
  isn't wasted when load is uneven -- which, given the point above, is the
  normal case for this system, not an exception. It needs no live tuning and
  no control loop, just a fixed split computed once at boot from the known
  partition count (`core/bulkhead.py`'s `_split` in `app/main.py`).

**Verified live** (see `scalekv/tests/test_bulkhead.py` and
`scalekv/tests/test_admission.py` for the deterministic versions of these
same properties):

- 3000 concurrent requests fired directly at `/internal/apply` are capped at
  exactly the configured budget in flight, with the rest shed as `503`s
  (`scalekv_internal_shed`) -- this closes what was, before this change, a
  real bypass: `/internal/*` had no cap of its own, and the GCP firewall opens
  the whole app port, not just the public routes.
- On a live 3-node Docker Compose cluster, firing 800 concurrent writes at a
  single key owned by node1 alongside 200 concurrent writes to a different
  key owned by node2 rejected 458/800 of the node1-shard requests at the edge
  bulkhead, versus only 44/200 for node2's own, separately-budgeted shard
  (`scalekv_edge_bulkhead_rejected{shard=...}` in `/metrics`) -- node2's
  guaranteed floor was essentially untouched by node1's shard being hammered.

**A disclosed limitation, found while verifying the above**: the internal
bulkhead partitions by *caller*, not by *(caller, shard)*. With replication
factor 2 on a 3-node cluster, any two keys' replica sets necessarily share at
least one node (there are only 3 possible 2-of-3 subsets), so a caller
forwarding heavy traffic for one shard *and* background replication for
another shard to the same peer still shares that peer's one caller-bucket on
the receiving side. Splitting the internal bulkhead by `(caller, shard)`
instead of `caller` alone would close this, at the cost of a partition space
that grows with cluster size squared instead of linearly -- not done here, to
keep the reserved-floor-per-partition math meaningful at the node counts this
assignment targets (1/3/5/7).

### Read cache

The gateway keeps a small, bounded, per-process cache (`core/cache.py`) in
front of the backend: `GET` checks it first, and only a miss goes on to hash
the key, acquire an edge-bulkhead slot, and call the storage service (locally
or through a peer). A hit is a dict lookup that never touches the ring, a
peer, or the storage service -- so it is not subject to, and must not be
gated by, the bulkheads that protect those:

- **`GET`**: rate limit still applies (it's a blanket admission check, not
  "dependency isolation" for a specific backend); the cache is then checked;
  only a miss acquires an edge-bulkhead token and reaches the backend.
- **`PUT`**: always reaches the backend -- there's no such thing as a cached
  write here, every write has to be durably applied and versioned to stay
  correct -- and on success it also *writes through* to this gateway's own
  cache entry, so a read immediately after a write on the same gateway is a
  hit with the fresh value (read-your-writes, locally).
- **`DELETE`**: always reaches the backend, and on success invalidates this
  gateway's cache entry (there's no positive value left to cache).

**Verified live** (`scalekv/tests/test_cache.py` for the cache itself,
`scalekv/tests/test_cache_gateway.py` for the gateway wiring): with one
shard's edge bulkhead genuinely saturated by an 900-request concurrent write
storm (546/900 shed), a `GET` for a key cached from *that same shard* still
returned `200` with `"cached": true`, immediately, the whole time. A
freshly-restarted gateway's cache is empty (`scalekv_cache_size` reset to 0)
but reads are still correct -- a miss just falls through to the backend,
proving the cache holds nothing that correctness depends on.

**Why this doesn't break requirement 1's stateless/stateful split**: what
makes the gateway "stateless" for this assignment's purposes isn't that it
holds *no* in-memory data at all, it's that nothing it holds is authoritative
or needs to survive a restart for correctness. The cache fails that test on
neither count: an entry is never the only copy of anything (the storage
service always has the durable, correct one), and losing every entry --
process restart, TTL expiry, eviction -- never loses data, only forces a
fallback to the backend that was already the correct path for the first
request anyway.

**Consistency cost, stated plainly**: this adds a second, independent
staleness bound on top of the one `WRITE_CONCERN=one` already has (async
replication lag to followers). A read can be up to `CACHE_TTL_SECONDS`
(default 2s) stale, in addition to that. Only the coordinating gateway's own
cache is updated by a write; every *other* gateway's cached copy of that key
is unaffected and simply ages out on its own TTL. This is a deliberate,
bounded trade-off in an already-eventually-consistent system, not a new kind
of inconsistency the system didn't already have -- but it is a real, wider
staleness window than before, and is sized by `CACHE_TTL_SECONDS`
(`app/config.py`), which can be set to `0` to disable caching entirely if a
demo needs to show the uncached path.

**Bounded, not just TTL'd**: `CACHE_MAX_ENTRIES` caps the number of distinct
keys held at once (FIFO eviction past that), so a workload that touches
unboundedly many distinct keys can't grow this without limit -- the
assignment's own overload-mitigation checklist calls out unbounded buffers as
a failure mode, and this is a buffer, so it's bounded like the others.

### Compliance with the assignment rule

All logic for requirements 1 to 4 is written by hand in the modules above.
Libraries are used only at the infrastructure level the assignment allows:
FastAPI/uvicorn (web server), httpx (HTTP client), and the standard library
(hashing, file I/O). Nothing off the shelf implements rate limiting, sharding, or
replication, and no auto-scaling cloud service is used. Clusters are fixed-size
and provisioned by Terraform.

## Results

Measured on Compute Engine (`europe-west1-b`), load driven from a separate
8-vCPU VM. Full detail in [`bench/RESULTS.md`](bench/RESULTS.md).

| Nodes | e2-small (req/s) | e2-standard-2 (req/s) |
|------:|-----------------:|----------------------:|
| 1 | 1608 | 2048 |
| 3 | 3907 | 4676 |
| 5 | 5393 | 5260 |

![Throughput](bench/results/throughput_vs_nodes.png)

These numbers predate splitting each node into a gateway + storage-service
process pair (see Architecture above). The sharding, replication, and
rate-limiting/admission logic that produced them is unchanged; the split adds
one intra-VM HTTP hop (gateway to its own storage service) in place of an
in-process call. That hop is local-loopback, sub-millisecond, and not the
bottleneck at any of the measured node counts (the write path already pays a
cross-VM hop to the leader; the read path already goes local-or-remote by
design) -- see `bench/FINDINGS.md` for the same reasoning applied to why local,
unconstrained-host benchmarking doesn't reflect real scaling either. The
numbers were not re-measured on GCP after the split; re-running them is the
natural next step if more grant budget/time is available.

## Run locally

Docker Compose, 3-node cluster (each node is a gateway + a storage-service
container):

```bash
docker compose up --build
# entry points: http://localhost:8000  :8001  :8002  (any node works)
curl -X PUT http://localhost:8000/kv/foo -d 'hello'
curl        http://localhost:8001/kv/foo      # routed + replicated
curl        http://localhost:8002/ring        # key distribution
curl        http://localhost:8000/metrics
```

Single node without Docker (needs both processes; gateway defaults to
`STORAGE_ADDR=127.0.0.1:9000`):

```bash
python -m venv .venv && .venv/Scripts/activate    # Windows
pip install -r scalekv/requirements.txt
cd scalekv
DATA_DIR=./data uvicorn storage_service.main:app --port 9000 &
uvicorn app.main:app --port 8000
```

Tests and end-to-end smoke test:

```bash
pip install pytest
python -m pytest scalekv/tests          # ring, storage, bulkhead, cache, and admission-guard unit tests
python scalekv/tests/smoke_test.py      # 3-node cluster: routing, replication, failover,
                                         # gateway/storage independence, overload counters
```

## Deploy to GCP

Prerequisites: a GCP project with billing, `gcloud auth application-default
login`, Terraform >= 1.5, and this repo pushed (the VMs clone and build it).

```bash
cd infra
cp example.tfvars terraform.tfvars     # set project_id
terraform init

# The three assignment configs (same machine type within each):
terraform apply -var node_count=1      # config a
terraform apply -var node_count=3      # config b
terraform apply -var node_count=5      # config c

terraform output entry_urls            # where to send traffic
terraform destroy                      # tear down to protect the budget
```

Each config is a fresh deploy so every node boots knowing the full membership.
Bonus (req 2d): rerun the three configs with `-var machine_type=e2-standard-2`.

`infra/startup.sh` runs both containers per VM (`scalekv-storage` then
`scalekv-gateway`, on a private docker network with only the gateway's port
published) -- no separate step needed.

### Scaling process

- Scale out/in: change `node_count`. The ring is rebuilt from the new peer set,
  so consistent hashing remaps only about `1/N` of keys. Throughput rises because
  keys and their load spread across more nodes.
- Scale up/down: change `machine_type`. More CPU and network per node raises the
  single-node ceiling with no code change.

## Benchmark

Drive load from a separate VM in the same zone so the generator is not the
bottleneck. Install Locust in a venv there, then for each deployed config:

```bash
# on the load-generator VM
SCALEKV_RING=<internal ip:port,...> KEYSPACE=5000 python bench/populate.py
SCALEKV_RING=<internal ip:port,...> KEYSPACE=5000 READ_RATIO=0.9 \
  python -m locust -f bench/locustfile_smart.py --headless -u 800 -r 200 -t 40s \
  --processes 8 --csv /tmp/run --only-summary --exit-code-on-error 0
```

Then aggregate and plot on your machine:

```bash
python bench/aggregate.py --stats run_stats.csv --nodes 3 --machine e2-small
python bench/plot.py       # writes bench/results/throughput_vs_nodes.png
```

`bench/gcp_bench.ps1` automates the per-config run (fetch internal IPs, populate,
run Locust on the load-gen VM, copy results back, aggregate). A CPU-limited local
version, `bench/run_local_docker.py`, reproduces the pipeline without GCP.

## Known limitations

- Hot keys: a single very hot key lands on one leader, and sharding cannot split
  one key. Only replication helps, and only for reads.
- Write amplification: replication factor R multiplies write work.
- Coordinator hop: a request not owned locally costs one extra internal hop;
  the gateway-to-storage split adds a second, local-loopback hop even for
  locally-owned keys (see Results).
- Consistency: `WRITE_CONCERN=one` is eventually consistent; `quorum` trades
  throughput for stronger reads (CAP/PACELC). A follower whose own storage
  service errors or hasn't caught up yet no longer answers as if that were
  authoritative -- it falls through to another replica instead.
- Durability: the append-only log is flushed (survives a process kill) but not
  fsynced on every write (would survive power loss), a deliberate throughput
  trade-off.
- The 5-node numbers are limited by a single load generator, not the cluster
  (see `bench/RESULTS.md`).
- The gateway and storage service are deployed 1:1 per node (simplicity); the
  code doesn't prevent running more gateway replicas per shard, but Terraform
  doesn't set that up.
- The internal bulkhead partitions by calling peer, not by `(caller, shard)`;
  see "Overload mitigation: dependency isolation" above for what that misses
  and why it's a deliberate scope decision, not an oversight.
- The read cache adds its own staleness window (`CACHE_TTL_SECONDS`, default
  2s) on top of `WRITE_CONCERN=one`'s replication lag, and only the writing
  gateway's own cache entry is updated by a write -- other gateways' cached
  copies of that key age out on their own TTL. See "Read cache" above.

## Repo layout

```
scalekv/   app/ (stateless gateway), storage_service/ (stateful, own process),
           core/ (ring, storage, storage_client, ratelimit, bulkhead, cache, breaker, peer, replication), tests/
infra/     Terraform (main.tf, variables.tf, outputs.tf, startup.sh)
bench/     locustfile.py, locustfile_smart.py, populate.py, aggregate.py, plot.py, gcp_bench.ps1
docs/      architecture figure
```
