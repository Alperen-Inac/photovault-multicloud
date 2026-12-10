#!/usr/bin/env bash
set -euo pipefail

# One-time multi-cloud bootstrap for PhotoVault (AWS + Google Cloud)
# Usage:
#   ./scripts/bootstrap.sh <owner/repo> <gcp-project-id> [gcp-region] [aws-region]

GITHUB_REPO="${1:?Usage: bootstrap.sh <owner/repo> <gcp-project-id> [gcp-region] [aws-region]}"
GCP_PROJECT_ID="${2:?Usage: bootstrap.sh <owner/repo> <gcp-project-id> [gcp-region] [aws-region]}"
GCP_REGION="${3:-europe-west3}"
AWS_REGION="${4:-eu-central-1}"
PROJECT_NAME="photovault"

AWS_ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
GCP_PROJECT_NUMBER="$(gcloud projects describe "$GCP_PROJECT_ID" --format='value(projectNumber)')"
AWS_STATE_BUCKET="${PROJECT_NAME}-tfstate-${AWS_ACCOUNT_ID}-${AWS_REGION}"
GCP_STATE_BUCKET="${PROJECT_NAME}-tfstate-${GCP_PROJECT_ID}"

echo "=== [1/4] Remote Terraform State Buckets ==="
if ! aws s3api head-bucket --bucket "$AWS_STATE_BUCKET" 2>/dev/null; then
  if [ "$AWS_REGION" = "us-east-1" ]; then
    aws s3api create-bucket --bucket "$AWS_STATE_BUCKET" --region "$AWS_REGION"
  else
    aws s3api create-bucket --bucket "$AWS_STATE_BUCKET" --region "$AWS_REGION" \
      --create-bucket-configuration "LocationConstraint=${AWS_REGION}"
  fi
fi
aws s3api put-bucket-versioning --bucket "$AWS_STATE_BUCKET" --versioning-configuration Status=Enabled
aws s3api put-public-access-block --bucket "$AWS_STATE_BUCKET" \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

gcloud config set project "$GCP_PROJECT_ID" >/dev/null
gcloud services enable iam.googleapis.com iamcredentials.googleapis.com secretmanager.googleapis.com storage.googleapis.com >/dev/null
gcloud storage buckets describe "gs://${GCP_STATE_BUCKET}" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://${GCP_STATE_BUCKET}" --location="$GCP_REGION" --uniform-bucket-level-access
gcloud storage buckets update "gs://${GCP_STATE_BUCKET}" --versioning

echo "=== [2/4] GitHub Actions OIDC on AWS ==="
OIDC_ARN="arn:aws:iam::${AWS_ACCOUNT_ID}:oidc-provider/token.actions.githubusercontent.com"
aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$OIDC_ARN" >/dev/null 2>&1 || \
  aws iam create-open-id-connect-provider --url "https://token.actions.githubusercontent.com" --client-id-list "sts.amazonaws.com" >/dev/null

AWS_DEPLOY_ROLE_NAME="${PROJECT_NAME}-github-actions-deploy"
TRUST_JSON=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "Federated": "${OIDC_ARN}" },
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": { "token.actions.githubusercontent.com:aud": "sts.amazonaws.com" },
      "StringLike": { "token.actions.githubusercontent.com:sub": "repo:${GITHUB_REPO}:*" }
    }
  }]
}
EOF
)
if ! aws iam get-role --role-name "$AWS_DEPLOY_ROLE_NAME" >/dev/null 2>&1; then
  aws iam create-role --role-name "$AWS_DEPLOY_ROLE_NAME" --assume-role-policy-document "$TRUST_JSON" >/dev/null
else
  aws iam update-assume-role-policy --role-name "$AWS_DEPLOY_ROLE_NAME" --policy-document "$TRUST_JSON" >/dev/null
fi
for POLICY in AmazonS3FullAccess CloudFrontFullAccess AWSLambda_FullAccess IAMFullAccess CloudWatchLogsFullAccess SecretsManagerReadWrite AWSBudgetsActionsWithAWSResourceControlAccess; do
  aws iam attach-role-policy --role-name "$AWS_DEPLOY_ROLE_NAME" --policy-arn "arn:aws:iam::aws:policy/${POLICY}" >/dev/null
done
AWS_DEPLOY_ROLE_ARN="arn:aws:iam::${AWS_ACCOUNT_ID}:role/${AWS_DEPLOY_ROLE_NAME}"

echo "=== [3/4] GitHub Actions WIF (OIDC) on GCP ==="
POOL_ID="${PROJECT_NAME}-github-pool"
PROVIDER_ID="github-oidc"
SA_NAME="${PROJECT_NAME}-github-deployer"
SA_EMAIL="${SA_NAME}@${GCP_PROJECT_ID}.iam.gserviceaccount.com"

gcloud iam workload-identity-pools describe "$POOL_ID" --location="global" >/dev/null 2>&1 || \
  gcloud iam workload-identity-pools create "$POOL_ID" --location="global" --display-name="PhotoVault GitHub Actions Pool"
gcloud iam workload-identity-pools providers describe "$PROVIDER_ID" --workload-identity-pool="$POOL_ID" --location="global" >/dev/null 2>&1 || \
  gcloud iam workload-identity-pools providers create-oidc "$PROVIDER_ID" \
    --workload-identity-pool="$POOL_ID" --location="global" \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
    --attribute-condition="assertion.repository == '${GITHUB_REPO}'"
gcloud iam service-accounts describe "$SA_EMAIL" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "$SA_NAME" --display-name="PhotoVault GitHub Actions Deployer"

for ROLE in roles/run.admin roles/artifactregistry.admin roles/datastore.owner roles/secretmanager.admin roles/iam.serviceAccountAdmin roles/iam.serviceAccountUser roles/resourcemanager.projectIamAdmin roles/serviceusage.serviceUsageAdmin roles/storage.objectAdmin; do
  gcloud projects add-iam-policy-binding "$GCP_PROJECT_ID" --member="serviceAccount:${SA_EMAIL}" --role="$ROLE" --quiet >/dev/null
done
gcloud iam service-accounts add-iam-policy-binding "$SA_EMAIL" \
  --role="roles/iam.workloadIdentityUser" \
  --member="principalSet://iam.googleapis.com/projects/${GCP_PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL_ID}/attribute.repository/${GITHUB_REPO}" \
  --quiet >/dev/null
GCP_WIF_PROVIDER="projects/${GCP_PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL_ID}/providers/${PROVIDER_ID}"

echo "=== [4/4] Shared Webhook HMAC Secret in BOTH Secret Managers ==="
HMAC_SECRET="$(openssl rand -hex 32)"
AWS_SECRET_NAME="${PROJECT_NAME}/webhook-hmac-secret"
if ! aws secretsmanager describe-secret --secret-id "$AWS_SECRET_NAME" --region "$AWS_REGION" >/dev/null 2>&1; then
  aws secretsmanager create-secret --name "$AWS_SECRET_NAME" --secret-string "$HMAC_SECRET" --region "$AWS_REGION" >/dev/null
else
  aws secretsmanager put-secret-value --secret-id "$AWS_SECRET_NAME" --secret-string "$HMAC_SECRET" --region "$AWS_REGION" >/dev/null
fi

GCP_SECRET_NAME="${PROJECT_NAME}-webhook-hmac-secret"
gcloud secrets describe "$GCP_SECRET_NAME" >/dev/null 2>&1 || \
  gcloud secrets create "$GCP_SECRET_NAME" --replication-policy="automatic" >/dev/null
printf '%s' "$HMAC_SECRET" | gcloud secrets versions add "$GCP_SECRET_NAME" --data-file=- >/dev/null
unset HMAC_SECRET

echo ""
echo "Bootstrap complete! Set these GitHub Repository Variables:"
echo "  AWS_ACCOUNT_ID=${AWS_ACCOUNT_ID}"
echo "  AWS_REGION=${AWS_REGION}"
echo "  AWS_TFSTATE_BUCKET=${AWS_STATE_BUCKET}"
echo "  AWS_DEPLOY_ROLE_ARN=${AWS_DEPLOY_ROLE_ARN}"
echo "  GCP_PROJECT_ID=${GCP_PROJECT_ID}"
echo "  GCP_REGION=${GCP_REGION}"
echo "  GCP_TFSTATE_BUCKET=${GCP_STATE_BUCKET}"
echo "  GCP_WIF_PROVIDER=${GCP_WIF_PROVIDER}"
echo "  GCP_DEPLOYER_SA=${SA_EMAIL}"
