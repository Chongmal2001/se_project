variable "project_id" {
  type        = string
  description = "GCP project ID (from your $50 grant)."
}

variable "region" {
  type    = string
  default = "europe-west1"
}

variable "zone" {
  type    = string
  default = "europe-west1-b"
}

variable "node_count" {
  type        = number
  default     = 3
  description = "Cluster size. Assignment configs: 1, 3, 5."
  validation {
    condition     = contains([1, 3, 5, 7], var.node_count)
    error_message = "Use 1, 3, or 5 (7 allowed for extra experiments)."
  }
}

variable "machine_type" {
  type        = string
  default     = "e2-small"
  description = "Same type for every node in a config. Base: e2-small. Bonus (req 2d): e2-standard-2."
}

variable "app_port" {
  type    = number
  default = 8000
}

variable "replication_factor" {
  type    = number
  default = 2
}

variable "write_concern" {
  type    = string
  default = "one" # "one" | "quorum"
}

variable "rate_limit" {
  type    = number
  default = 8000
}

variable "max_inflight" {
  type    = number
  default = 512
}

variable "max_internal_inflight" {
  type        = number
  default     = 1024
  description = "Admission cap on the gateway's node-to-node routes (/internal/*) and on the paired storage service, so neither can be overloaded by fan-in from the rest of the cluster."
}

variable "repo_url" {
  type        = string
  description = "Public git URL the VMs clone to build the image."
  default     = "https://github.com/Bes04/se_project.git"
}

variable "git_ref" {
  type    = string
  default = "master"
}
