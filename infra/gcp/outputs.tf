output "cloud_run_url" {
  description = "Public HTTPS URL of the Google Cloud Run backend API"
  value       = google_cloud_run_v2_service.api.uri
}

output "service_account_email" {
  description = "Email of the Cloud Run runtime service account"
  value       = google_service_account.cloud_run_api.email
}

output "service_account_unique_id" {
  description = "Numeric unique ID of the Cloud Run SA (passed to AWS IAM OIDC trust policy)"
  value       = google_service_account.cloud_run_api.unique_id
}

output "artifact_registry_repo_url" {
  description = "Docker image repository URL in Google Artifact Registry"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.api.repository_id}"
}

output "expected_aws_s3_bucket" {
  description = "Deterministic private AWS S3 bucket name configured on Cloud Run"
  value       = local.aws_s3_bucket_name
}

output "expected_aws_oidc_role_arn" {
  description = "Deterministic AWS IAM Role ARN assumed by Cloud Run via Google OIDC"
  value       = local.aws_oidc_role_arn
}
