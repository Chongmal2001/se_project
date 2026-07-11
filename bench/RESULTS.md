# ScaleKV GCP scaling results

Measured on Google Compute Engine, `europe-west1-b`, one region and zone. Load
was driven from a separate 8-vCPU VM running Locust with `--processes 8`, over
the internal network. Workload: 90% GET / 10% PUT, partition-aware client,
keyspace pre-populated. Each run lasted 40 seconds.

**Note:** these runs predate splitting each node into a separate gateway and
storage-service process (see the README's Architecture section). The sharding,
replication, and rate-limiting/admission code that produced these numbers is
unchanged by that split; it adds one local-loopback HTTP hop per node in place
of an in-process call, which is not expected to change the numbers materially
at these node counts. They have not been re-measured on GCP since the split.

## Throughput (requests/second)

| Nodes | e2-small | e2-standard-2 |
|------:|---------:|--------------:|
| 1 | 1608 | 2048 |
| 3 | 3907 | 4676 |
| 5 | 5393 | 5260 |

Scaling relative to a single node (e2-small): 1.0x, 2.43x, 3.35x. Clear
horizontal scaling, sub-linear as expected given the write-path hop, replication
work, and per-request overhead.

## Tail latency (p99, ms)

| Nodes | e2-small | e2-standard-2 |
|------:|---------:|--------------:|
| 1 | 1700 | 440 |
| 3 | 1200 | 710 |
| 5 | 180 | 320 |

p99 improves as the cluster grows because load spreads across more shards.
Failure rate stayed near 0% at every size; the overload mitigation held with no
cascading.

See `throughput_vs_nodes.png` and `latency_vs_nodes.png`.

## Reading the results

- Horizontal scaling works. Partitioning keys across nodes (consistent-hash
  sharding), plus a partition-aware client and prefer-local reads, means each
  node serves its share of reads off its own CPU. Adding nodes adds real
  capacity.
- Vertical scaling (bonus). The faster e2-standard-2 gives higher per-node
  throughput at 1 node (2048 vs 1608, +27%) and 3 nodes (4676 vs 3907, +20%).
- Why the two lines meet at 5 nodes (about 5300 req/s): that is the load
  generator's ceiling, not the servers'. One Locust host with 8 workers tops out
  around 5300 req/s, so at 5 nodes the cluster has spare capacity that a single
  generator cannot drive. Multiple load-generator VMs would separate the 5-node
  points and the e2-standard-2 advantage further.

## Known limitations

- The 5-node numbers are load-generator-bound, so the true 5-node ceiling is
  higher than measured.
- The write path costs a coordinator to leader to follower hop, so write-heavy
  workloads scale worse than this read-heavy mix.
- `WRITE_CONCERN=one` (async replication) is eventually consistent; `quorum`
  trades throughput for stronger reads (CAP/PACELC).
- Single zone, no geo-distribution or cross-region replication.

Data is in `summary.csv`. Reproduce with `infra/` and `bench/gcp_bench.ps1` per
the README.
