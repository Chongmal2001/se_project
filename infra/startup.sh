#!/bin/bash
# ScaleKV node bootstrap. Self-contained: clones the public repo, builds the
# image on the VM, and runs the container with the cluster's peer list injected.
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

docker rm -f scalekv >/dev/null 2>&1 || true
docker run -d --name scalekv --restart always \
  -p ${app_port}:8000 \
  -e NODE_ID=${node_id} \
  -e NODE_ADDR=${node_addr} \
  -e PEERS=${peers} \
  -e REPLICATION_FACTOR=${replication_factor} \
  -e WRITE_CONCERN=${write_concern} \
  -e RATE_LIMIT=${rate_limit} \
  -e MAX_INFLIGHT=${max_inflight} \
  -e DATA_DIR=/data \
  -v /var/lib/scalekv:/data \
  scalekv:local
