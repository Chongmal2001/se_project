terraform {
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
  zone    = var.zone
}

# Reserve static internal IPs up front so every node can be given the full peer
# list at boot, without a discovery service.
resource "google_compute_address" "node_internal" {
  count        = var.node_count
  name         = "scalekv-int-${count.index}"
  address_type = "INTERNAL"
  region       = var.region
  subnetwork   = "default"
}

locals {
  # PEERS string shared by all nodes: "ip0:port,ip1:port,..."
  peers = join(",", [for a in google_compute_address.node_internal : "${a.address}:${var.app_port}"])
}

resource "google_compute_firewall" "scalekv" {
  name    = "scalekv-allow"
  network = "default"

  allow {
    protocol = "tcp"
    ports    = [tostring(var.app_port), "22"]
  }

  source_ranges = ["0.0.0.0/0"] # app port open for the load generator + demo
  target_tags   = ["scalekv"]
}

resource "google_compute_instance" "node" {
  count        = var.node_count
  name         = "scalekv-node-${count.index}"
  machine_type = var.machine_type
  zone         = var.zone
  tags         = ["scalekv"]

  boot_disk {
    initialize_params {
      image = "debian-cloud/debian-12"
      size  = 20
    }
  }

  network_interface {
    network    = "default"
    subnetwork = "default"
    network_ip = google_compute_address.node_internal[count.index].address
    access_config {} # ephemeral external IP for the load generator / demo
  }

  metadata_startup_script = templatefile("${path.module}/startup.sh", {
    node_id               = "node${count.index}"
    node_addr             = "${google_compute_address.node_internal[count.index].address}:${var.app_port}"
    peers                 = local.peers
    app_port              = var.app_port
    replication_factor    = var.replication_factor
    write_concern         = var.write_concern
    rate_limit            = var.rate_limit
    max_inflight          = var.max_inflight
    max_internal_inflight = var.max_internal_inflight
    repo_url              = var.repo_url
    git_ref               = var.git_ref
  })
}
