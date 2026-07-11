# Local benchmarking: why the real curve needs separate VMs

Before spending GCP credit we tried to reproduce the horizontal-scaling curve
locally. Two client strategies were tested against CPU-isolated Docker nodes
(`--cpus=1` each) on a single Windows / Docker Desktop host:

| Nodes | Random-entry client (req/s) | Smart client (req/s) |
|------:|----------------------------:|---------------------:|
| 1 | 932 | 1486 |
| 3 | 718 | 894 |
| 5 | 667 | 779 |

Throughput went down as nodes were added in both cases. This is a single-host
artifact, not an application limit:

1. The 1-node case touches no virtualized networking (every request is served
   in-process), so it is an unfairly fast baseline.
2. Every added node routes inter-node and published-port traffic through the same
   shared virtual network (Docker Desktop's WSL2 vSwitch and userspace
   port-proxy). That shared component saturates and gets worse with more
   containers, seen as p99 climbing from 660 ms to 6200 ms while CPU stayed low.
3. The smart client plus server-side prefer-local reads removed the coordinator
   hop for reads and raised the 1-node number to 1486 req/s, but could not beat
   the shared host network.

Conclusion: the application is correct and stable under load (0 to 0.1%
controlled errors, no crashes), but horizontal throughput scaling can only be
measured on separate machines, where each node has its own CPU and its own
network path. That is the configuration the assignment requires, and it is what
`bench/run_local_docker.py` becomes once pointed at real hosts.

The same Docker image and Locust harness run unchanged on GCP. The smart client
and prefer-local read are real optimizations that pay off on separate VMs. These
single-host numbers are diagnostic only; the results slide uses the GCP runs in
`RESULTS.md`.
