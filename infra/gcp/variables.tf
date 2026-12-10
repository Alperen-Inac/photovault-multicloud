variable "project_id" {
  description = "Google Cloud Project ID"
  type        = string
}

variable "region" {
  description = "GCP region for Cloud Run and Artifact Registry"
  type        = string
  default     = "europe-west3"
}

variable "firestore_location" {
  description = "Firestore multi-region or regional location (eur3, nam5, europe-west3, etc.)"
  type        = string
  default     = "eur3"
}

variable "project_name" {
  description = "Short lowercase prefix for resource names"
  type        = string
  default     = "photovault"
}

variable "container_image" {
  description = "Full Artifact Registry image URI for the FastAPI Cloud Run backend"
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "entra_tenant_id" {
  description = "Microsoft Entra ID Tenant ID (or 'common')"
  type        = string
}

variable "entra_client_id" {
  description = "Microsoft Entra ID Application (Client) ID"
  type        = string
}

variable "aws_account_id" {
  description = "AWS Account ID (used to derive deterministic S3 bucket & OIDC Role ARN)"
  type        = string
}

variable "aws_region" {
  description = "AWS region hosting the private S3 photo bucket"
  type        = string
  default     = "eu-central-1"
}

variable "cors_allowed_origins" {
  description = "Comma-separated allowed browser origins (CloudFront URL + localhost)"
  type        = string
  default     = "http://localhost:5173"
}

variable "webhook_secret_name" {
  description = "Name of the Google Secret Manager secret storing the shared HMAC secret (populated during bootstrap)"
  type        = string
  default     = "photovault-webhook-hmac-secret"
}

variable "billing_account_id" {
  description = "Optional GCP Billing Account ID (format: 012345-6789AB-CDEF01) to create a monthly cost budget alert"
  type        = string
  default     = ""
}

variable "budget_alert_amount" {
  description = "Monthly budget alert threshold in the billing account currency"
  type        = number
  default     = 5
}

variable "budget_currency_code" {
  description = "Currency code matching the GCP Billing Account (e.g. USD, EUR, TRY)"
  type        = string
  default     = "USD"
}
