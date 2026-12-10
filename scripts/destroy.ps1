<#
.SYNOPSIS
  Tears down both AWS and Google Cloud Terraform stacks to keep cloud costs at $0.

.EXAMPLE
  .\scripts\destroy.ps1 -GcpProjectId "my-gcp-project-123" -AwsRegion "eu-central-1"
#>

param(
    [Parameter(Mandatory = $true)][string]$GcpProjectId,
    [string]$GcpRegion = "europe-west3",
    [string]$AwsRegion = "eu-central-1",
    [string]$ProjectName = "photovault"
)

$ErrorActionPreference = "Stop"

$AwsAccountId = (aws sts get-caller-identity --query Account --output text).Trim()
$AwsStateBucket = "$ProjectName-tfstate-$AwsAccountId-$AwsRegion"
$GcpStateBucket = "$ProjectName-tfstate-$GcpProjectId"

Write-Host "=== Destroying AWS Terraform Stack ===" -ForegroundColor Yellow
Push-Location "infra/aws"
try {
    terraform init -backend-config="bucket=$AwsStateBucket" -backend-config="region=$AwsRegion"
    terraform destroy -auto-approve `
        -var="aws_region=$AwsRegion" `
        -var="gcp_service_account_unique_id=placeholder" `
        -var="cloud_run_api_url=https://placeholder.run.app"
} finally {
    Pop-Location
}

Write-Host "`n=== Destroying Google Cloud Terraform Stack ===" -ForegroundColor Yellow
Push-Location "infra/gcp"
try {
    terraform init -backend-config="bucket=$GcpStateBucket"
    terraform destroy -auto-approve `
        -var="project_id=$GcpProjectId" `
        -var="region=$GcpRegion" `
        -var="entra_tenant_id=placeholder" `
        -var="entra_client_id=placeholder" `
        -var="aws_account_id=$AwsAccountId" `
        -var="aws_region=$AwsRegion"
} finally {
    Pop-Location
}

Write-Host "`nBoth stacks destroyed! Remember: bootstrap state buckets & Secret Manager secrets remain unless manually deleted." -ForegroundColor Green
