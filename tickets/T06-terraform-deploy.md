# T06 — Terraform deployment (1 / 3 / 5 nodes, parametric machine type)

**Epic:** E5 Infrastructure · **Milestone:** M3 · **Depends on:** T03 (T04, T05 to deploy full feature set)
**Requirements:** #2 (deploy 1/3/5-node configs), #2d bonus (machine type sweep), "Terraform or scripts", reproducibility

## Goal
Provision the cluster on GCP Compute Engine with a single `node_count` knob (1/3/5) and a
`machine_type` knob (base vs performant for the bonus). No managed autoscaler / managed LB
doing the work — fixed-size fleet, our own routing.

## Tasks
- [ ] `infra/variables.tf`: `node_count` (1/3/5), `machine_type` (`e2-small` base, `e2-standard-2` bonus), `region`/`zone`, `replication_factor`, `rate_limit`.
- [ ] `infra/main.tf`: `count = var.node_count` GCE instances, single zone, firewall rule for the app port + intra-cluster traffic, static internal IPs (so peer list is known).
- [ ] `infra/startup.sh`: install Docker, pull image, compute `PEERS` from instance metadata / internal IPs, run container with env (node id, peers, R, rate limits).
- [ ] All nodes use the **same instance type** within a config (assignment requirement 2a–c).
- [ ] `terraform apply -var node_count=3` → working 3-node cluster reachable from the load generator.
- [ ] Document exact commands in README so graders reproduce the deployment verbatim.

## Acceptance criteria
- `node_count ∈ {1,3,5}` each yield a healthy cluster serving GET/PUT/DELETE end-to-end.
- Switching `machine_type` re-deploys the same app on beefier VMs (enables T08 bonus).
- `terraform destroy` cleanly removes everything (budget hygiene).
- Deployment is reproducible purely from README + `infra/`.
