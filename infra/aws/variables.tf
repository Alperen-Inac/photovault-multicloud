variable "aws_region" {
  description = "AWS region for S3, Lambda, and Secrets Manager"
  type        = string
  default     = "eu-central-1"
}

variable "project_name" {
  description = "Short lowercase prefix for resource names (must match infra/gcp)"
  type        = string
  default     = "photovault"
}

variable "gcp_service_account_unique_id" {
  description = "Numeric unique_id output from infra/gcp Cloud Run Service Account (trusted via Google OIDC)"
  type        = string
}

variable "cloud_run_api_url" {
  description = "HTTPS URL of the Google Cloud Run API (output from infra/gcp)"
  type        = string
}

variable "webhook_secret_name" {
  description = "Name of the AWS Secrets Manager secret storing the shared HMAC secret (populated during bootstrap)"
  type        = string
  default     = "photovault/webhook-hmac-secret"
}

variable "lambda_zip_path" {
  description = "Path to the packaged AWS Lambda deployment zip"
  type        = string
  default     = "../../lambda/deployment.zip"
}

variable "budget_alert_email" {
  description = "Email address for the AWS $5 monthly cost budget alert (leave empty to skip)"
  type        = string
  default     = ""
}

variable "budget_alert_amount_usd" {
  description = "Monthly AWS budget alert threshold in USD"
  type        = number
  default     = 5
}
