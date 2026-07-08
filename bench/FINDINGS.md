# Local benchmarking findings (why the real curve needs separate VMs)

We attempted to reproduce the horizontal-scaling curve locally before spending
GCP credit. Two client strategies were tested against CPU-isolated Docker nodes
(`--cpus=1` each) on a single Windows/Docker-Desktop host:

| Nodes | Random-entry client (req/s) | Smart (partition-aware) client (req/s) |
|------:|----------------------------:|---------------------------------------:|
| 1 | 932 | 1486 |
| 3 | 718 | 894 |
| 5 | 667 | 779 |

**Throughput went *down* as nodes were added, in both cases.** This is a
single-host artifact, not an application limitation:

1. **The 1-node case touches zero virtualized networking** — every request is
   served in-process. It is an unfairly fast baseline.
2. **Every added node funnels inter-node + published-port traffic through the
   same shared virtual network** (Docker Desktop's WSL2 vSwitch + userspace
   port-proxy). That shared component saturates and *degrades* with more
   containers — visible as exploding p99 (660 ms → 6200 ms) while CPU stayed low.
3. The smart client (routing straight to the key owner) + server-side
   prefer-local reads removed the coordinator hop for reads and raised the
   1-node number to 1486 req/s, but could not overcome the shared host network.

**Conclusion:** the application is correct and stable under load (0–0.1%
controlled errors, no crashes), but **horizontal throughput scaling can only be
measured on genuinely separate machines**, where each node has its own CPU *and*
its own network path. This is exactly the configuration required by the
assignment (1/3/5-node clusters of separate Compute Engine VMs) and is what
`bench/run_local_docker.py` becomes once pointed at real hosts.

### Reusable takeaways for the deployment
- The same Docker image + Locust harness run unchanged on GCP.
- The **smart client** and **prefer-local read** are real optimizations that will
  show their benefit on VMs (each node serves its shard off its own CPU + NIC).
- Good limitations-slide material: coordinator-hop cost, shared-network
  contention, and the fairness caveat of the single-node baseline.

*(Numbers above are illustrative single-host runs; do not put them on the results
slide — use the GCP runs from ticket T08.)*
