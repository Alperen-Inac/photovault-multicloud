terraform {
  required_version = ">= 1.10.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.12"
    }
  }

  # Remote state stored in a versioned Google Cloud Storage bucket.
  # Pass bucket name via `-backend-config=backend.hcl` or CLI flags in CI/CD.
  backend "gcs" {
    prefix = "photovault/gcp"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
