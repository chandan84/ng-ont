terraform {
  required_version = ">= 1.9"
  required_providers {
    google = { source = "hashicorp/google", version = "~> 8.11" }
  }
  backend "gcs" { prefix = "ng-ont" }
}

provider "google" {
  project = var.project
  region  = var.region
}

data "google_project" "this" {}

locals {
  url    = { for s in ["app", "n8n", "fuseki"] : s => "https://ngont-${s}-${data.google_project.this.number}.${var.region}.run.app" }
  images = "${var.region}-docker.pkg.dev/${var.project}/ngont"
  store  = "gs://${google_storage_bucket.store.name}/ng-ont"
}

# ---- identities: one per service, each with only what it needs ----
resource "google_service_account" "svc" {
  for_each     = toset(["app", "n8n", "fuseki", "invoker"])
  account_id   = "ngont-${each.key}"
  display_name = "ng-ont ${each.key}"
}

# ---- buckets ----
resource "google_storage_bucket" "store" {
  name                        = "${var.project}-ngont-store"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  versioning { enabled = true }
  soft_delete_policy { retention_duration_seconds = 604800 }
  lifecycle_rule { # uploads wait here only until they are read
    condition {
      age            = 7
      matches_prefix = ["ng-ont/inbox/"]
    }
    action { type = "Delete" }
  }
  lifecycle_rule {
    condition {
      days_since_noncurrent_time = 1
      matches_prefix             = ["ng-ont/inbox/"]
    }
    action { type = "Delete" }
  }
  lifecycle_rule {
    condition {
      days_since_noncurrent_time = 90
      num_newer_versions         = 5
    }
    action { type = "Delete" }
  }
  lifecycle { prevent_destroy = true }
}

resource "google_storage_bucket_iam_member" "app" {
  bucket = google_storage_bucket.store.name
  role   = "roles/storage.objectUser"
  member = google_service_account.svc["app"].member
}

resource "google_storage_bucket_iam_member" "fuseki" {
  bucket = google_storage_bucket.store.name
  role   = "roles/storage.objectViewer"
  member = google_service_account.svc["fuseki"].member
}

# ---- private network: the database has no public address, which is safer, and a stopped one costs no address fee ----
resource "google_compute_network" "main" {
  name                    = "ngont"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "run" {
  name                     = "ngont-run"
  network                  = google_compute_network.main.id
  region                   = var.region
  ip_cidr_range            = "10.20.0.0/24"
  private_ip_google_access = true
}

resource "google_compute_global_address" "sql" {
  name          = "ngont-sql"
  network       = google_compute_network.main.id
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  address       = "10.21.0.0"
  prefix_length = 20
}

resource "google_service_networking_connection" "sql" {
  network                 = google_compute_network.main.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.sql.name]
  deletion_policy         = "ABANDON"
}

# ---- database: one small Postgres, two databases ----
resource "google_sql_database_instance" "main" {
  name                = "ngont"
  database_version    = "POSTGRES_17"
  region              = var.region
  deletion_protection = true
  settings {
    edition               = "ENTERPRISE"
    tier                  = var.db_tier
    availability_type     = var.db_high_availability ? "REGIONAL" : "ZONAL"
    disk_type             = "PD_SSD"
    disk_size             = 10
    disk_autoresize       = true
    disk_autoresize_limit = 50
    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
      start_time                     = "08:00"
      transaction_log_retention_days = 7
      backup_retention_settings { retained_backups = 14 }
    }
    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.main.id
      ssl_mode        = "ENCRYPTED_ONLY"
    }
  }
  depends_on = [google_service_networking_connection.sql]
  lifecycle { ignore_changes = [settings[0].activation_policy, settings[0].disk_size] } # power.sh owns on and off
}

resource "google_sql_database" "db" {
  for_each        = toset(["ngont", "n8n"])
  name            = each.key
  instance        = google_sql_database_instance.main.name
  deletion_policy = "ABANDON"
}

data "google_secret_manager_secret_version" "db" {
  for_each = { ngont = "ngont-db-app", n8n = "ngont-db-n8n" }
  secret   = each.value
}

resource "google_sql_user" "db" {
  for_each        = data.google_secret_manager_secret_version.db
  name            = each.key
  instance        = google_sql_database_instance.main.name
  password        = each.value.secret_data
  deletion_policy = "ABANDON"
}

# ---- secrets: made by bootstrap.sh, opened to one service each ----
locals {
  secret_readers = {
    "app/ngont-anthropic-key"           = "app"
    "app/ngont-session-key"             = "app"
    "app/ngont-n8n-webhook"             = "app"
    "app/ngont-db-app"                  = "app"
    "n8n/ngont-db-n8n"                  = "n8n"
    "n8n/ngont-n8n-key"                 = "n8n"
    "n8n/ngont-google-client-secret"    = "n8n"
    "n8n/ngont-proxy-cookie"            = "n8n"
    "fuseki/ngont-google-client-secret" = "fuseki"
    "fuseki/ngont-proxy-cookie"         = "fuseki"
  }
}

resource "google_secret_manager_secret_iam_member" "read" {
  for_each  = local.secret_readers
  secret_id = split("/", each.key)[1]
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.svc[each.value].member
}

resource "google_project_iam_member" "source_secrets" { # logins for wiki, code and databases: names start with ngont-src-
  project = var.project
  role    = "roles/secretmanager.secretAccessor"
  member  = google_service_account.svc["app"].member
  condition {
    title      = "only source logins"
    expression = "resource.name.startsWith(\"projects/${data.google_project.this.number}/secrets/ngont-src-\")"
  }
}

resource "google_secret_manager_secret" "allow" { # who may open n8n and Fuseki in the browser
  secret_id = "ngont-tool-users"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_version" "allow" {
  secret      = google_secret_manager_secret.allow.id
  secret_data = join("\n", [for e in split(",", var.admin_emails) : trimspace(e)])
}

resource "google_secret_manager_secret_iam_member" "allow" {
  for_each  = toset(["n8n", "fuseki"])
  secret_id = google_secret_manager_secret.allow.id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.svc[each.key].member
}

# ---- jobs ----
resource "google_cloud_tasks_queue" "jobs" {
  name     = "ngont-jobs"
  location = var.region
  rate_limits {
    max_concurrent_dispatches = 2
    max_dispatches_per_second = 1
  }
  retry_config {
    max_attempts = 8 # together more than 31 minutes: only then does the app take over a job whose server died
    min_backoff  = "60s"
    max_backoff  = "600s"
  }
}

resource "google_cloud_tasks_queue_iam_member" "app" {
  name     = google_cloud_tasks_queue.jobs.name
  location = var.region
  role     = "roles/cloudtasks.enqueuer"
  member   = google_service_account.svc["app"].member
}

resource "google_service_account_iam_member" "app_signs_as_invoker" {
  service_account_id = google_service_account.svc["invoker"].name
  role               = "roles/iam.serviceAccountUser"
  member             = google_service_account.svc["app"].member
}

resource "google_cloud_scheduler_job" "nightly" {
  name             = "ngont-nightly"
  region           = var.region
  schedule         = "17 7 * * *"
  time_zone        = "Etc/UTC"
  attempt_deadline = "600s"
  retry_config { retry_count = 2 }
  http_target {
    uri         = "${local.url.app}/internal/nightly"
    http_method = "POST"
    oidc_token {
      service_account_email = google_service_account.svc["invoker"].email
      audience              = local.url.app
    }
  }
  lifecycle { ignore_changes = [paused] }
}

# ---- alarms ----
resource "google_monitoring_notification_channel" "mail" {
  for_each     = toset([for e in split(",", var.admin_emails) : trimspace(e)])
  display_name = "ng-ont ${each.key}"
  type         = "email"
  labels       = { email_address = each.key }
}

resource "google_monitoring_alert_policy" "errors" {
  display_name          = "ng-ont: server errors"
  combiner              = "OR"
  notification_channels = [for c in google_monitoring_notification_channel.mail : c.name]
  conditions {
    display_name = "more than 5 errors in 5 minutes"
    condition_threshold {
      filter          = "resource.type = \"cloud_run_revision\" AND resource.labels.service_name = starts_with(\"ngont-\") AND metric.type = \"run.googleapis.com/request_count\" AND metric.labels.response_code_class = \"5xx\""
      comparison      = "COMPARISON_GT"
      threshold_value = 5
      duration        = "0s"
      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }
}
