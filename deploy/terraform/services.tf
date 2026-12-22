# power.sh owns the scaling of these services, so a deploy never turns on what you turned off.

resource "google_cloud_run_v2_service" "app" {
  name                 = "ngont-app"
  location             = var.region
  deletion_protection  = false
  ingress              = "INGRESS_TRAFFIC_ALL"
  invoker_iam_disabled = true # the app checks every caller itself
  scaling { min_instance_count = 0 }
  template {
    service_account                  = google_service_account.svc["app"].email
    timeout                          = "1800s"
    max_instance_request_concurrency = 20
    scaling { max_instance_count = 4 }
    vpc_access {
      network_interfaces { subnetwork = google_compute_subnetwork.run.id }
      egress = "PRIVATE_RANGES_ONLY"
    }
    containers {
      image = "${local.images}/app:${var.image_tag}"
      resources {
        limits            = { cpu = "1", memory = "1Gi" }
        cpu_idle          = true
        startup_cpu_boost = true
      }
      startup_probe {
        http_get { path = "/api/config" }
        period_seconds    = 5
        failure_threshold = 40
      }
      dynamic "env" {
        for_each = {
          PUBLIC_URL           = local.url.app
          GOOGLE_CLOUD_PROJECT = var.project
          GOOGLE_CLIENT_ID     = var.google_client_id
          NGONT_ADMIN_EMAILS   = var.admin_emails
          NGONT_STORE          = local.store
          TASKS_QUEUE          = google_cloud_tasks_queue.jobs.id
          INVOKER_SA           = google_service_account.svc["invoker"].email
          N8N_URL              = local.url.n8n
          N8N_WEBHOOK_URL      = "${local.url.n8n}/webhook/ngont"
          FUSEKI_UI_URL        = local.url.fuseki
          PGHOST               = google_sql_database_instance.main.private_ip_address
          PGSSLMODE            = "require"
          PGUSER               = "ngont"
          PGDATABASE           = "ngont"
          DATABASE_URL         = "postgresql+psycopg://"
        }
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = {
          ANTHROPIC_API_KEY  = "ngont-anthropic-key"
          NGONT_SESSION_KEY  = "ngont-session-key"
          N8N_WEBHOOK_SECRET = "ngont-n8n-webhook"
          PGPASSWORD         = "ngont-db-app"
        }
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = env.value
              version = "latest"
            }
          }
        }
      }
    }
  }
  depends_on = [google_secret_manager_secret_iam_member.read, google_sql_user.db, google_sql_database.db]
  lifecycle { ignore_changes = [scaling, client, client_version] }
}

locals {
  tools = {
    n8n    = { port = 5678, open = "^/webhook/,^/healthz$", health = "/healthz", memory = "2Gi" }
    fuseki = { port = 3030, open = "^/\\$/ping$", health = "/$/ping", memory = "1Gi" }
  }
  tool_env = {
    n8n = {
      DB_TYPE                               = "postgresdb"
      DB_POSTGRESDB_HOST                    = google_sql_database_instance.main.private_ip_address
      DB_POSTGRESDB_CONNECTION_TIMEOUT      = "120000"
      DB_POSTGRESDB_SSL_ENABLED             = "true"
      DB_POSTGRESDB_SSL_REJECT_UNAUTHORIZED = "false" # encrypted, inside our own private network
      DB_POSTGRESDB_DATABASE                = "n8n"
      DB_POSTGRESDB_USER                    = "n8n"
      N8N_LISTEN_ADDRESS                    = "127.0.0.1"
      N8N_PORT                              = "5678"
      N8N_EDITOR_BASE_URL                   = local.url.n8n
      WEBHOOK_URL                           = local.url.n8n
      N8N_PROXY_HOPS                        = "2"
      N8N_BLOCK_ENV_ACCESS_IN_NODE          = "true"
      N8N_DIAGNOSTICS_ENABLED               = "false"
      N8N_RESTRICT_FILE_ACCESS_TO           = "/tmp"
      EXECUTIONS_DATA_PRUNE                 = "true"
      EXECUTIONS_DATA_MAX_AGE               = "336"
      GENERIC_TIMEZONE                      = "Etc/UTC"
    }
    fuseki = {
      FUSEKI_URL      = "http://localhost:3030/sop"
      FUSEKI_PASSWORD = "not-used"
      NGONT_STORE     = local.store
    }
  }
  tool_secrets = {
    n8n    = { DB_POSTGRESDB_PASSWORD = "ngont-db-n8n", N8N_ENCRYPTION_KEY = "ngont-n8n-key" }
    fuseki = {}
  }
}

# n8n and Fuseki: one instance each, always on while the system is up. Cloud Run restarts it if it fails.
# Each runs behind a Google sign-in proxy in the same container, so the tool itself is never exposed.
resource "google_cloud_run_v2_service" "tool" {
  for_each             = local.tools
  name                 = "ngont-${each.key}"
  location             = var.region
  deletion_protection  = false
  ingress              = "INGRESS_TRAFFIC_ALL"
  invoker_iam_disabled = true
  scaling {
    scaling_mode          = "MANUAL"
    manual_instance_count = 1
  }
  template {
    service_account = google_service_account.svc[each.key].email
    timeout         = "3600s"
    dynamic "vpc_access" {
      for_each = each.key == "n8n" ? [1] : []
      content {
        network_interfaces { subnetwork = google_compute_subnetwork.run.id }
        egress = "PRIVATE_RANGES_ONLY"
      }
    }
    volumes {
      name = "users"
      secret {
        secret = google_secret_manager_secret.allow.secret_id
        items {
          version = google_secret_manager_secret_version.allow.version
          path    = "emails"
        }
      }
    }
    containers {
      image = "${local.images}/${each.key}:${var.image_tag}"
      ports { container_port = 8080 }
      resources {
        limits   = { cpu = "1", memory = each.value.memory }
        cpu_idle = false
      }
      volume_mounts {
        name       = "users"
        mount_path = "/etc/users"
      }
      startup_probe {
        http_get { path = each.value.health }
        period_seconds    = 10
        timeout_seconds   = 5
        failure_threshold = 24
      }
      liveness_probe {
        http_get { path = each.value.health }
        period_seconds    = 30
        timeout_seconds   = 10
        failure_threshold = 4
      }
      dynamic "env" {
        for_each = merge(local.tool_env[each.key], {
          OAUTH2_PROXY_PROVIDER                  = "google"
          OAUTH2_PROXY_CLIENT_ID                 = var.google_client_id
          OAUTH2_PROXY_AUTHENTICATED_EMAILS_FILE = "/etc/users/emails"
          OAUTH2_PROXY_HTTP_ADDRESS              = "0.0.0.0:8080"
          OAUTH2_PROXY_REDIRECT_URL              = "${local.url[each.key]}/oauth2/callback"
          OAUTH2_PROXY_UPSTREAMS                 = "http://127.0.0.1:${each.value.port}"
          OAUTH2_PROXY_REVERSE_PROXY             = "false" # "true" lets a forged X-Forwarded-Uri header skip the sign-in
          OAUTH2_PROXY_COOKIE_SECURE             = "true"
          OAUTH2_PROXY_COOKIE_EXPIRE             = "10h"
          OAUTH2_PROXY_SKIP_PROVIDER_BUTTON      = "true"
          OAUTH2_PROXY_SKIP_AUTH_ROUTES          = each.value.open
        })
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = merge(local.tool_secrets[each.key], { OAUTH2_PROXY_CLIENT_SECRET = "ngont-google-client-secret", OAUTH2_PROXY_COOKIE_SECRET = "ngont-proxy-cookie" })
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = env.value
              version = "latest"
            }
          }
        }
      }
    }
  }
  depends_on = [google_secret_manager_secret_iam_member.read, google_secret_manager_secret_iam_member.allow, google_sql_user.db, google_sql_database.db]
  lifecycle { ignore_changes = [scaling, client, client_version] }
}
