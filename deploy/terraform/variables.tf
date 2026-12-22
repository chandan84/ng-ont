variable "project" { type = string }
variable "region" {
  type    = string
  default = "us-central1"
}
variable "image_tag" { type = string }
variable "google_client_id" { type = string }
variable "admin_emails" {
  type        = string
  description = "Comma-separated. First admins of the control plane, and the people who may open n8n and Fuseki."
}
variable "db_tier" {
  type        = string
  default     = "db-g1-small"
  description = "Shared-core: cheap, and outside Google's SLA. Production: db-custom-2-7680."
}
variable "db_high_availability" {
  type    = bool
  default = false
}

output "control_plane" { value = local.url.app }
output "widget_demo" { value = "${local.url.app}/demo" }
output "n8n" { value = local.url.n8n }
output "fuseki" { value = local.url.fuseki }
output "store" { value = local.store }
