# Chapter 18: the card store's instance as infrastructure. One cluster, one to two nodes by autoscaling, SSD,
# an app profile for the payments service, labels. What is inside the instance (tables, families, views) belongs
# to the schema workflow of Part 4, not to this file.
terraform {
  required_providers {
    google = { source = "hashicorp/google", version = "~> 8.12" }
  }
}

variable "project" { type = string }

variable "cpu_target" {
  type        = number
  default     = 60
  description = "Autoscaling CPU target, percent"
}

variable "protect" {
  type        = bool
  default     = true
  description = "Terraform's own guard: while true, terraform refuses to destroy the instance"
}

provider "google" { project = var.project }

resource "google_bigtable_instance" "cards" {
  name                = "rowkey-tf"
  display_name        = "Fernhollow card store (ch18)"
  edition             = "ENTERPRISE"
  deletion_protection = var.protect

  cluster {
    cluster_id   = "rowkey-tf-c1"
    zone         = "europe-west2-b"
    storage_type = "SSD"
    autoscaling_config {
      min_nodes  = 1
      max_nodes  = 2
      cpu_target = var.cpu_target
    }
  }

  labels = {
    team        = "payments"
    environment = "lab"
    book        = "the-row-key"
  }
}

resource "google_bigtable_app_profile" "payments" {
  instance       = google_bigtable_instance.cards.name
  app_profile_id = "payments-api"
  description    = "The payments service: one cluster, single-row transactions allowed"

  single_cluster_routing {
    cluster_id                 = "rowkey-tf-c1"
    allow_transactional_writes = true
  }
  ignore_warnings = true
}

output "instance" { value = google_bigtable_instance.cards.name }
output "cluster" { value = google_bigtable_instance.cards.cluster[0].cluster_id }
