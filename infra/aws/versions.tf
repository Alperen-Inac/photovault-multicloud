terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
  }

  # Remote state in a private, versioned S3 bucket using Terraform 1.10+ native S3 locking.
  # Pass bucket & region via `-backend-config=backend.hcl` or CLI flags in CI/CD.
  backend "s3" {
    key          = "photovault/aws/terraform.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project   = var.project_name
      ManagedBy = "Terraform"
      Stack     = "multicloud-aws"
    }
  }
}
