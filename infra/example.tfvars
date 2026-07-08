# Copy to terraform.tfvars and edit. Then:
#   terraform apply -var-file=terraform.tfvars -var node_count=3
project_id   = "your-gcp-project-id"
region       = "europe-west1"
zone         = "europe-west1-b"
machine_type = "e2-small"      # bonus run: "e2-standard-2"
repo_url     = "https://github.com/Bes04/se_project.git"
git_ref      = "master"
