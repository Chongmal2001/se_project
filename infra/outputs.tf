output "node_external_ips" {
  value       = [for inst in google_compute_instance.node : inst.network_interface[0].access_config[0].nat_ip]
  description = "External IPs — point the load generator at these (any node is an entry point)."
}

output "node_internal_peers" {
  value       = local.peers
  description = "The PEERS string injected into every node."
}

output "entry_urls" {
  value = [for inst in google_compute_instance.node : "http://${inst.network_interface[0].access_config[0].nat_ip}:${var.app_port}"]
}

output "scalekv_nodes_env" {
  value       = join(",", [for inst in google_compute_instance.node : "${inst.network_interface[0].access_config[0].nat_ip}:${var.app_port}"])
  description = "Copy into SCALEKV_NODES for the Locust benchmark."
}
