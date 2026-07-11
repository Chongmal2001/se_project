#!/bin/bash
# ScaleKV node bootstrap. Self-contained: clones the public repo, builds the
# image on the VM, and runs two containers from it -- a stateless gateway and
# its own stateful storage service -- so the two tiers can be restarted or
# redeployed independently even though they share a VM. Idempotent: safe to
# rerun (e.g. on VM restart, since this is a GCP startup-script that fires on
# every boot), always ends at the same state.
set -euxo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y docker.io git
systemctl enable --now docker

cd /opt
rm -rf scalekv-src
git clone --depth 1 --branch ${git_ref} ${repo_url} scalekv-src
cd scalekv-src/scalekv

docker build -t scalekv:local .

docker network create scalekv-net >/dev/null 2>&1 || true

# Storage: not published to the VM's external interface at all -- only the
# gateway container (on the same docker network) can reach it. The GCP
# firewall also only opens the gateway's app_port, so this is unreachable
# from outside the VM by either layer.
docker rm -f scalekv-storage >/dev/null 2>&1 || true
docker run -d --name scalekv-storage --restart always \
  --network scalekv-net \
  -e NODE_ID=${node_id} \
  -e STORAGE_MAX_INFLIGHT=${max_internal_inflight} \
  -e DATA_DIR=/data \
  -v /var/lib/scalekv:/data \
  scalekv:local uvicorn storage_service.main:app --host 0.0.0.0 --port 9000

docker rm -f scalekv-gateway >/dev/null 2>&1 || true
docker run -d --name scalekv-gateway --restart always \
  --network scalekv-net \
  -p ${app_port}:8000 \
  -e NODE_ID=${node_id} \
  -e NODE_ADDR=${node_addr} \
  -e PEERS=${peers} \
  -e STORAGE_ADDR=scalekv-storage:9000 \
  -e REPLICATION_FACTOR=${replication_factor} \
  -e WRITE_CONCERN=${write_concern} \
  -e RATE_LIMIT=${rate_limit} \
  -e MAX_INFLIGHT=${max_inflight} \
  -e MAX_INTERNAL_INFLIGHT=${max_internal_inflight} \
  scalekv:local
