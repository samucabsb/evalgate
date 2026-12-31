locals {
  secret_names = toset([
    "evalgate-database-url",
    "evalgate-redis-url",
    "evalgate-metrics-token",
    "evalgate-github-webhook-secret",
  ])
}

resource "google_artifact_registry_repository" "evalgate" {
  location      = var.region
  repository_id = "evalgate"
  format        = "DOCKER"
  description   = "EvalGate immutable container images"
}

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "evalgate-github-pool"
  display_name              = "EvalGate GitHub Actions Pool"
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-oidc"
  display_name                       = "GitHub Actions OIDC"
  attribute_condition                = "assertion.repository == '${var.github_repository}'"

  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
  }

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account" "deploy" {
  account_id   = "evalgate-deployer"
  display_name = "EvalGate CI/CD Deployer (WIF)"
}

resource "google_service_account" "runtime" {
  account_id   = "evalgate-runtime"
  display_name = "EvalGate Cloud Run Runtime"
}

resource "google_service_account_iam_member" "wif_binding" {
  service_account_id = google_service_account.deploy.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.github_repository}"
}

resource "google_project_iam_member" "deploy_run" {
  project = var.project_id
  role    = "roles/run.developer"
  member  = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_project_iam_member" "deploy_ar" {
  project = var.project_id
  role    = "roles/artifactregistry.writer"
  member  = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_service_account_iam_member" "deploy_act_as_runtime" {
  service_account_id = google_service_account.runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_secret_manager_secret" "secrets" {
  for_each  = local.secret_names
  secret_id = each.value

  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_iam_member" "runtime_secret_access" {
  for_each  = google_secret_manager_secret.secrets
  secret_id = each.value.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.runtime.email}"
}

resource "google_cloud_run_v2_service" "api" {
  name     = "evalgate-api"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.runtime.email

    containers {
      image = var.bootstrap_image

      env {
        name  = "APP_ENV"
        value = var.environment
      }

      env {
        name  = "EVALGATE_TRUSTED_PROXY_HOPS"
        value = "1"
      }

      env {
        name = "EVALGATE_DATABASE_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.secrets["evalgate-database-url"].secret_id
            version = "latest"
          }
        }
      }

      env {
        name = "EVALGATE_REDIS_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.secrets["evalgate-redis-url"].secret_id
            version = "latest"
          }
        }
      }

      env {
        name = "EVALGATE_METRICS_TOKEN"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.secrets["evalgate-metrics-token"].secret_id
            version = "latest"
          }
        }
      }

      env {
        name = "GITHUB_WEBHOOK_SECRET"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.secrets["evalgate-github-webhook-secret"].secret_id
            version = "latest"
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      template[0].containers[0].image,
    ]
  }
}

resource "google_cloud_run_v2_job" "migrate" {
  name     = "evalgate-migrate"
  location = var.region

  template {
    template {
      service_account = google_service_account.runtime.email

      containers {
        image   = var.bootstrap_image
        command = ["alembic"]
        args    = ["upgrade", "head"]

        env {
          name = "EVALGATE_DATABASE_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.secrets["evalgate-database-url"].secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      template[0].template[0].containers[0].image,
    ]
  }
}

resource "google_cloud_run_v2_job" "worker" {
  name     = "evalgate-worker"
  location = var.region

  template {
    template {
      service_account = google_service_account.runtime.email

      containers {
        image   = var.bootstrap_image
        command = ["arq"]
        args    = ["evalgate.worker.WorkerSettings", "--burst"]

        env {
          name = "EVALGATE_DATABASE_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.secrets["evalgate-database-url"].secret_id
              version = "latest"
            }
          }
        }

        env {
          name = "EVALGATE_REDIS_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.secrets["evalgate-redis-url"].secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      template[0].template[0].containers[0].image,
    ]
  }
}
