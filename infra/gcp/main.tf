locals {
  # Deterministic AWS resource names break the cross-cloud circular dependency
  aws_s3_bucket_name = "${var.project_name}-photos-${var.aws_account_id}-${var.aws_region}"
  aws_oidc_role_arn  = "arn:aws:iam::${var.aws_account_id}:role/${var.project_name}-cloudrun-s3-role"

  required_apis = toset([
    "run.googleapis.com",
    "firestore.googleapis.com",
    "secretmanager.googleapis.com",
    "artifactregistry.googleapis.com",
    "iam.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "billingbudgets.googleapis.com",
  ])
}

resource "google_project_service" "apis" {
  for_each           = local.required_apis
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# ------------------------------------------------------------------------------
# Container Registry (Artifact Registry) for the FastAPI Cloud Run image
# ------------------------------------------------------------------------------
resource "google_artifact_registry_repository" "api" {
  location      = var.region
  repository_id = "${var.project_name}-api"
  description   = "Container images for PhotoVault FastAPI backend"
  format        = "DOCKER"

  cleanup_policies {
    id     = "keep-recent-images"
    action = "KEEP"
    most_recent_versions {
      keep_count = 1
    }
  }

  depends_on = [google_project_service.apis]
}

# ------------------------------------------------------------------------------
# Database: Google Cloud Firestore (Native Mode, Always Free Tier eligible)
# ------------------------------------------------------------------------------
resource "google_firestore_database" "default" {
  project                 = var.project_id
  name                    = "(default)"
  location_id             = var.firestore_location
  type                    = "FIRESTORE_NATIVE"
  delete_protection_state = "DELETE_PROTECTION_DISABLED"
  deletion_policy         = "DELETE"

  depends_on = [google_project_service.apis]
}

# ------------------------------------------------------------------------------
# Secrets: Reference Google Secret Manager secret populated out-of-band by bootstrap
# (Keeping secret plaintext out of Terraform state and git)
# ------------------------------------------------------------------------------
data "google_secret_manager_secret" "webhook_hmac" {
  project   = var.project_id
  secret_id = var.webhook_secret_name

  depends_on = [google_project_service.apis]
}

# ------------------------------------------------------------------------------
# Dedicated Least-Privilege Service Account for Cloud Run
# (Its numeric unique_id is trusted by AWS IAM for keyless GCP -> AWS S3 OIDC)
# ------------------------------------------------------------------------------
resource "google_service_account" "cloud_run_api" {
  account_id   = "${var.project_name}-api-sa"
  display_name = "PhotoVault Cloud Run API Runtime SA"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "firestore_user" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.cloud_run_api.email}"
}

resource "google_secret_manager_secret_iam_member" "webhook_secret_accessor" {
  project   = var.project_id
  secret_id = data.google_secret_manager_secret.webhook_hmac.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.cloud_run_api.email}"
}

# ------------------------------------------------------------------------------
# Backend API: Google Cloud Run v2 (Scales to zero for near-zero cost)
# ------------------------------------------------------------------------------
resource "google_cloud_run_v2_service" "api" {
  name                = "${var.project_name}-api"
  location            = var.region
  deletion_protection = false

  template {
    service_account = google_service_account.cloud_run_api.email

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    containers {
      image = var.container_image

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        cpu_idle = true
      }

      env {
        name  = "GCP_PROJECT_ID"
        value = var.project_id
      }
      env {
        name  = "FIRESTORE_COLLECTION"
        value = "photos"
      }
      env {
        name  = "ENTRA_TENANT_ID"
        value = var.entra_tenant_id
      }
      env {
        name  = "ENTRA_CLIENT_ID"
        value = var.entra_client_id
      }
      env {
        name  = "AWS_REGION"
        value = var.aws_region
      }
      env {
        name  = "AWS_S3_BUCKET"
        value = local.aws_s3_bucket_name
      }
      env {
        name  = "AWS_ROLE_ARN"
        value = local.aws_oidc_role_arn
      }
      env {
        name  = "CORS_ALLOWED_ORIGINS"
        value = var.cors_allowed_origins
      }
      env {
        name  = "ALLOW_DEV_AUTH_BYPASS"
        value = "false"
      }

      # Secret injected securely from Google Secret Manager (NEVER plain env var)
      env {
        name = "WEBHOOK_HMAC_SECRET"
        value_source {
          secret_key_ref {
            secret  = data.google_secret_manager_secret.webhook_hmac.secret_id
            version = "latest"
          }
        }
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_firestore_database.default,
    google_secret_manager_secret_iam_member.webhook_secret_accessor,
  ]
}

# Allow browser + AWS Lambda to reach Cloud Run; auth is enforced via Entra ID JWT & HMAC
resource "google_cloud_run_v2_service_iam_member" "public_invoker" {
  project  = var.project_id
  location = google_cloud_run_v2_service.api.location
  name     = google_cloud_run_v2_service.api.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# ------------------------------------------------------------------------------
# Cost Protection: Optional $5 Monthly GCP Billing Budget Alert
# ------------------------------------------------------------------------------
data "google_project" "current" {
  project_id = var.project_id
}

resource "google_billing_budget" "monthly_limit" {
  count           = var.billing_account_id != "" ? 1 : 0
  billing_account = var.billing_account_id
  display_name    = "${var.project_name}-monthly-budget-${var.budget_alert_amount}-${lower(var.budget_currency_code)}"

  budget_filter {
    projects = ["projects/${data.google_project.current.number}"]
  }

  amount {
    specified_amount {
      currency_code = var.budget_currency_code
      units         = tostring(var.budget_alert_amount)
    }
  }

  threshold_rules {
    threshold_percent = 0.5
    spend_basis       = "CURRENT_SPEND"
  }
  threshold_rules {
    threshold_percent = 0.8
    spend_basis       = "CURRENT_SPEND"
  }
  threshold_rules {
    threshold_percent = 1.0
    spend_basis       = "FORECASTED_SPEND"
  }

  depends_on = [google_project_service.apis]
}
