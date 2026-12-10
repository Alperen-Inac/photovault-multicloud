<#
.SYNOPSIS
  One-time multi-cloud bootstrap for PhotoVault (AWS + Google Cloud).

.DESCRIPTION
  Creates the minimal out-of-band prerequisites required BEFORE Terraform & GitHub Actions run:
    1. Versioned, encrypted remote state buckets (AWS S3 + GCP GCS)
    2. GitHub Actions OIDC Identity Federation on both AWS and GCP (zero static CI keys)
    3. Shared cryptographically random HMAC secret stored directly in AWS Secrets Manager
       and Google Secret Manager (secret plaintext never touches git or Terraform state)

.EXAMPLE
  .\scripts\bootstrap.ps1 `
    -GithubRepo "your-username/photovault-multicloud" `
    -GcpProjectId "my-gcp-project-123" `
    -GcpRegion "europe-west3" `
    -AwsRegion "eu-central-1"
#>

param(
    [Parameter(Mandatory = $true)][string]$GithubRepo,
    [Parameter(Mandatory = $true)][string]$GcpProjectId,
    [string]$GcpRegion = "europe-west3",
    [string]$AwsRegion = "eu-central-1",
    [string]$ProjectName = "photovault"
)

$ErrorActionPreference = "Continue"

function Test-CommandOk {
    param([scriptblock]$Script)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Script *> $null
        return ($LASTEXITCODE -eq 0)
    } finally {
        $ErrorActionPreference = $prev
    }
}

Write-Host "=== PhotoVault Multi-Cloud Bootstrap ===" -ForegroundColor Cyan

$GcloudBin = if (Get-Command "gcloud.cmd" -ErrorAction SilentlyContinue) { "gcloud.cmd" } else { "gcloud" }

# Verify required CLIs
foreach ($tool in @("aws", $GcloudBin)) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        throw "Required CLI '$tool' is not installed or not on PATH."
    }
}

$AwsAccountId = (aws sts get-caller-identity --query Account --output text).Trim()
$GcpProjectNumber = (& $GcloudBin projects describe $GcpProjectId --format="value(projectNumber)").Trim()
$AwsStateBucket = "$ProjectName-tfstate-$AwsAccountId-$AwsRegion"
$GcpStateBucket = "$ProjectName-tfstate-$GcpProjectId"

Write-Host "AWS Account: $AwsAccountId | Region: $AwsRegion"
Write-Host "GCP Project: $GcpProjectId ($GcpProjectNumber) | Region: $GcpRegion"

# ------------------------------------------------------------------------------
# 1. Remote Terraform State Buckets (AWS S3 + GCP GCS)
# ------------------------------------------------------------------------------
Write-Host "`n[1/4] Creating remote Terraform state buckets..." -ForegroundColor Yellow

if (-not (Test-CommandOk { aws s3api head-bucket --bucket $AwsStateBucket })) {
    if ($AwsRegion -eq "us-east-1") {
        aws s3api create-bucket --bucket $AwsStateBucket --region $AwsRegion
    } else {
        aws s3api create-bucket --bucket $AwsStateBucket --region $AwsRegion `
            --create-bucket-configuration LocationConstraint=$AwsRegion
    }
}
aws s3api put-bucket-versioning --bucket $AwsStateBucket --versioning-configuration Status=Enabled
aws s3api put-public-access-block --bucket $AwsStateBucket `
    --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

& $GcloudBin config set project $GcpProjectId | Out-Null
& $GcloudBin services enable iam.googleapis.com iamcredentials.googleapis.com secretmanager.googleapis.com storage.googleapis.com | Out-Null

if (-not (Test-CommandOk { & $GcloudBin storage buckets describe "gs://$GcpStateBucket" })) {
    & $GcloudBin storage buckets create "gs://$GcpStateBucket" --location=$GcpRegion --uniform-bucket-level-access
}
& $GcloudBin storage buckets update "gs://$GcpStateBucket" --versioning

# ------------------------------------------------------------------------------
# 2. GitHub Actions OIDC on AWS
# ------------------------------------------------------------------------------
Write-Host "`n[2/4] Configuring GitHub Actions OIDC on AWS..." -ForegroundColor Yellow

$OidcProviderArn = "arn:aws:iam::$($AwsAccountId):oidc-provider/token.actions.githubusercontent.com"
if (-not (Test-CommandOk { aws iam get-open-id-connect-provider --open-id-connect-provider-arn $OidcProviderArn })) {
    aws iam create-open-id-connect-provider `
        --url "https://token.actions.githubusercontent.com" `
        --client-id-list "sts.amazonaws.com" | Out-Null
}

$AwsDeployRoleName = "$ProjectName-github-actions-deploy"
$TrustPolicy = @{
    Version   = "2012-10-17"
    Statement = @(
        @{
            Effect    = "Allow"
            Principal = @{ Federated = $OidcProviderArn }
            Action    = "sts:AssumeRoleWithWebIdentity"
            Condition = @{
                StringEquals = @{ "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com" }
                StringLike   = @{ "token.actions.githubusercontent.com:sub" = "repo:$($GithubRepo):*" }
            }
        }
    )
} | ConvertTo-Json -Depth 6

$TrustFile = [System.IO.Path]::GetTempFileName()
[System.IO.File]::WriteAllText($TrustFile, $TrustPolicy, [System.Text.UTF8Encoding]::new($false))

if (-not (Test-CommandOk { aws iam get-role --role-name $AwsDeployRoleName })) {
    aws iam create-role --role-name $AwsDeployRoleName --assume-role-policy-document "file://$TrustFile" | Out-Null
} else {
    aws iam update-assume-role-policy --role-name $AwsDeployRoleName --policy-document "file://$TrustFile" | Out-Null
}
Remove-Item $TrustFile -Force

# Attach policies needed for Terraform to manage S3, CloudFront, Lambda, IAM, SecretsManager, Budgets
foreach ($policyArn in @(
    "arn:aws:iam::aws:policy/AmazonS3FullAccess",
    "arn:aws:iam::aws:policy/CloudFrontFullAccess",
    "arn:aws:iam::aws:policy/AWSLambda_FullAccess",
    "arn:aws:iam::aws:policy/IAMFullAccess",
    "arn:aws:iam::aws:policy/CloudWatchLogsFullAccess",
    "arn:aws:iam::aws:policy/SecretsManagerReadWrite"
)) {
    aws iam attach-role-policy --role-name $AwsDeployRoleName --policy-arn $policyArn | Out-Null
}

# Inline policy for AWS Budgets creation/management by Terraform
$BudgetPolicy = @{
    Version   = "2012-10-17"
    Statement = @(
        @{
            Effect   = "Allow"
            Action   = @("budgets:*")
            Resource = "*"
        }
    )
} | ConvertTo-Json -Depth 4
$BudgetPolicyFile = [System.IO.Path]::GetTempFileName()
[System.IO.File]::WriteAllText($BudgetPolicyFile, $BudgetPolicy, [System.Text.UTF8Encoding]::new($false))
aws iam put-role-policy --role-name $AwsDeployRoleName --policy-name "PhotoVaultBudgetsAccess" --policy-document "file://$BudgetPolicyFile" | Out-Null
Remove-Item $BudgetPolicyFile -Force

$AwsDeployRoleArn = "arn:aws:iam::$($AwsAccountId):role/$AwsDeployRoleName"

# ------------------------------------------------------------------------------
# 3. GitHub Actions Workload Identity Federation (OIDC) on Google Cloud
# ------------------------------------------------------------------------------
Write-Host "`n[3/4] Configuring GitHub Actions Workload Identity Federation on GCP..." -ForegroundColor Yellow

$PoolId = "$ProjectName-github-pool"
$ProviderId = "github-oidc"
$DeployerSaName = "$ProjectName-github-deployer"
$DeployerSaEmail = "$DeployerSaName@$GcpProjectId.iam.gserviceaccount.com"

if (-not (Test-CommandOk { & $GcloudBin iam workload-identity-pools describe $PoolId --location="global" })) {
    & $GcloudBin iam workload-identity-pools create $PoolId --location="global" --display-name="PhotoVault GitHub Actions Pool"
}

if (-not (Test-CommandOk { & $GcloudBin iam workload-identity-pools providers describe $ProviderId --workload-identity-pool=$PoolId --location="global" })) {
    & $GcloudBin iam workload-identity-pools providers create-oidc $ProviderId `
        --workload-identity-pool=$PoolId `
        --location="global" `
        --issuer-uri="https://token.actions.githubusercontent.com" `
        --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" `
        --attribute-condition="assertion.repository == '$GithubRepo'"
}

if (-not (Test-CommandOk { & $GcloudBin iam service-accounts describe $DeployerSaEmail })) {
    & $GcloudBin iam service-accounts create $DeployerSaName --display-name="PhotoVault GitHub Actions Deployer"
}

foreach ($role in @(
    "roles/run.admin",
    "roles/artifactregistry.admin",
    "roles/datastore.owner",
    "roles/secretmanager.admin",
    "roles/iam.serviceAccountAdmin",
    "roles/iam.serviceAccountUser",
    "roles/resourcemanager.projectIamAdmin",
    "roles/serviceusage.serviceUsageAdmin",
    "roles/storage.objectAdmin"
)) {
    & $GcloudBin projects add-iam-policy-binding $GcpProjectId `
        --member="serviceAccount:$DeployerSaEmail" `
        --role="$role" --quiet | Out-Null
}

& $GcloudBin iam service-accounts add-iam-policy-binding $DeployerSaEmail `
    --role="roles/iam.workloadIdentityUser" `
    --member="principalSet://iam.googleapis.com/projects/$GcpProjectNumber/locations/global/workloadIdentityPools/$PoolId/attribute.repository/$GithubRepo" `
    --quiet | Out-Null

$GcpWifProvider = "projects/$GcpProjectNumber/locations/global/workloadIdentityPools/$PoolId/providers/$ProviderId"

# ------------------------------------------------------------------------------
# 4. Generate & Store Shared Cross-Cloud Webhook HMAC Secret in BOTH Secret Managers
# ------------------------------------------------------------------------------
Write-Host "`n[4/4] Generating shared HMAC secret in AWS Secrets Manager & Google Secret Manager..." -ForegroundColor Yellow

$Bytes = New-Object byte[] 32
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($Bytes)
$HmacSecret = -join ($Bytes | ForEach-Object { $_.ToString("x2") })

$AwsSecretName = "$ProjectName/webhook-hmac-secret"
if (-not (Test-CommandOk { aws secretsmanager describe-secret --secret-id $AwsSecretName --region $AwsRegion })) {
    aws secretsmanager create-secret --name $AwsSecretName --secret-string $HmacSecret --region $AwsRegion | Out-Null
} else {
    aws secretsmanager put-secret-value --secret-id $AwsSecretName --secret-string $HmacSecret --region $AwsRegion | Out-Null
}

$GcpSecretName = "$ProjectName-webhook-hmac-secret"
if (-not (Test-CommandOk { & $GcloudBin secrets describe $GcpSecretName })) {
    & $GcloudBin secrets create $GcpSecretName --replication-policy="automatic" | Out-Null
}
$SecretTempFile = [System.IO.Path]::GetTempFileName()
try {
    [System.IO.File]::WriteAllText($SecretTempFile, $HmacSecret, [System.Text.UTF8Encoding]::new($false))
    & $GcloudBin secrets versions add $GcpSecretName --data-file="$SecretTempFile" | Out-Null
} finally {
    Remove-Item $SecretTempFile -Force -ErrorAction SilentlyContinue
}

# Clear secret from shell memory
$HmacSecret = $null

Write-Host "`n=== Bootstrap Complete! Configure these GitHub Repository Variables ===" -ForegroundColor Green
Write-Host "Run these commands (or add them under GitHub Repo -> Settings -> Secrets and variables -> Actions -> Variables):"
Write-Host ""
Write-Host "gh variable set AWS_ACCOUNT_ID          --body `"$AwsAccountId`""
Write-Host "gh variable set AWS_REGION              --body `"$AwsRegion`""
Write-Host "gh variable set AWS_TFSTATE_BUCKET      --body `"$AwsStateBucket`""
Write-Host "gh variable set AWS_DEPLOY_ROLE_ARN     --body `"$AwsDeployRoleArn`""
Write-Host "gh variable set GCP_PROJECT_ID          --body `"$GcpProjectId`""
Write-Host "gh variable set GCP_REGION              --body `"$GcpRegion`""
Write-Host "gh variable set GCP_TFSTATE_BUCKET      --body `"$GcpStateBucket`""
Write-Host "gh variable set GCP_WIF_PROVIDER        --body `"$GcpWifProvider`""
Write-Host "gh variable set GCP_DEPLOYER_SA         --body `"$DeployerSaEmail`""
Write-Host "gh variable set ENTRA_TENANT_ID         --body `"<your-entra-tenant-id>`""
Write-Host "gh variable set ENTRA_CLIENT_ID         --body `"<your-entra-app-client-id>`""
Write-Host "gh variable set GA4_MEASUREMENT_ID      --body `"<G-XXXXXXXXXX>`""
Write-Host "gh variable set BUDGET_ALERT_EMAIL      --body `"<your-email@university.edu>`""
Write-Host "gh variable set GCP_BILLING_ACCOUNT_ID  --body `"`"  # optional: 012345-6789AB-CDEF01"
