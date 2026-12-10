# PhotoVault — Multi-Cloud Serverless Photo Gallery (AWS + Google Cloud + Microsoft Entra ID)

PhotoVault is a small, complete, scale-to-zero **multi-cloud** web application built to demonstrate clean cross-cloud architecture, Infrastructure as Code (Terraform with remote state), keyless OIDC CI/CD, event-driven serverless processing, enterprise identity (Microsoft Entra ID), secret vaults on both clouds, and Google Analytics 4 custom event tracking.

> **Live Application (AWS CloudFront):** https://d2ojy43grmhcdl.cloudfront.net
> **Live API Health (GCP Cloud Run):** https://photovault-api-t6hbtapa3a-ey.a.run.app/health
> **Demo Video (≤ 10 min):** [Watch PhotoVault Multi-Cloud Demo (Google Drive)](https://drive.google.com/file/d/1IsP_nOE2XZvbYz3f1BSzEDH8b5olxY5h/view?usp=sharing)

---

## 1. Architecture Diagram

```mermaid
flowchart LR
    User["Browser User"]

    subgraph Identity["Microsoft Entra ID"]
        Entra["App Registration<br/>OAuth2 PKCE + JWKS"]
    end

    subgraph Analytics["Google Analytics 4"]
        GA4["GA4 Property<br/>Custom event: upload_photo"]
    end

    subgraph AWS["Amazon Web Services (eu-north-1)"]
        CF["CloudFront CDN<br/>+ Origin Access Control"]
        S3Web["Private S3 Bucket<br/>(React + Vite SPA)"]
        S3Photos["Private S3 Bucket<br/>(uploads/ & thumbnails/)"]
        Lambda["AWS Lambda (Python 3.12)<br/>Pillow Thumbnail & EXIF"]
        AWSSM["AWS Secrets Manager<br/>(Webhook HMAC Secret)"]
        AWSIAM["AWS IAM Role<br/>(Trusts accounts.google.com OIDC)"]
    end

    subgraph GCP["Google Cloud Platform (europe-west3)"]
        CloudRun["Google Cloud Run<br/>FastAPI Backend (Scale-to-Zero)"]
        Firestore["Cloud Firestore<br/>(Native Mode DB)"]
        GCPSM["Google Secret Manager<br/>(Webhook HMAC Secret)"]
        AR["Artifact Registry<br/>(Docker Images)"]
    end

    User -->|"1. Sign in (PKCE)"| Entra
    User -->|"2. Load SPA (HTTPS)"| CF --> S3Web
    User -->|"3. Track gtag('event', 'upload_photo')"| GA4
    User -->|"4. API calls + Entra Bearer JWT"| CloudRun
    CloudRun -.->|"Validate JWT via JWKS"| Entra
    CloudRun -->|"5. Read/Write Metadata"| Firestore
    CloudRun -->|"6. Keyless OIDC STS AssumeRole"| AWSIAM
    CloudRun -->|"7. Sign Presigned PUT/GET URLs"| S3Photos
    User -->|"8. Direct PUT image"| S3Photos
    S3Photos -->|"9. S3 ObjectCreated Event"| Lambda
    Lambda -->|"10. Write 480px Thumbnail"| S3Photos
    Lambda -->|"11. Fetch HMAC Secret"| AWSSM
    Lambda -->|"12. HMAC-Signed Webhook Callback"| CloudRun
    CloudRun -->|"Verify HMAC via Secret Ref"| GCPSM
    AR -.->|"Container Image"| CloudRun
```

---

## 2. Cloud Placement & Design Rationale

| Mandatory Component | Service Used | Cloud Provider | Why This Cloud & Service? |
| :--- | :--- | :--- | :--- |
| **Web Interface** | **S3 (private) + CloudFront (OAC)** | **AWS** | Global HTTPS CDN with an Always Free tier (1 TB transfer, 10M requests/mo) and zero always-on compute cost. |
| **Backend API** | **Cloud Run v2 (Python FastAPI)** | **Google Cloud** | True scale-to-zero containers (`min_instance_count = 0`), generous Always Free tier (2M requests/mo), native Google Secret Manager injection, and built-in OIDC identity tokens for keyless AWS federation. |
| **Database** | **Cloud Firestore (Native Mode)** | **Google Cloud** | Serverless NoSQL document DB ideal for photo metadata/albums with a permanent free tier (1 GiB storage, 50k reads/day, 20k writes/day) and zero idle cost. |
| **Object Storage** | **Private Amazon S3 Bucket** | **AWS** | Industry-standard durable object storage with all 4 Public Access Block settings enabled, AES-256 encryption, CORS, and short-lived presigned URLs. |
| **Event-Driven Serverless Function** | **AWS Lambda (Python 3.12 + Pillow)** | **AWS** | Triggered natively by `s3:ObjectCreated:*` on `uploads/` (not HTTP). Keeps image download/thumbnail upload local to S3 with zero cross-cloud egress for image bytes. |
| **Secrets Management** | **Google Secret Manager + AWS Secrets Manager** | **GCP + AWS** | Neither cloud stores secrets in code, git, Terraform state, or plain env vars. Both vaults hold the shared HMAC-SHA256 webhook secret; Cloud Run accesses S3 keylessly via Google-to-AWS OIDC (`AssumeRoleWithWebIdentity`). |
| **Authentication** | **Microsoft Entra ID** | **Microsoft** | Frontend signs in via MSAL (`@azure/msal-react`) using Authorization Code + PKCE; FastAPI cryptographically validates the RS256 JWT against Microsoft's OpenID JWKS endpoint. |
| **Analytics** | **Google Analytics 4 (GA4)** | **Google** | Tracks page views plus custom events (`upload_photo`, `photo_processed`, `delete_photo`, `sign_in_entra`, `view_photo`). |
| **Infrastructure as Code** | **Terraform (`infra/gcp` & `infra/aws`)** | **GCP + AWS** | Separate Terraform stack per cloud with encrypted, versioned remote state (GCS for GCP, S3 with native `use_lockfile = true` for AWS). |
| **CI/CD** | **GitHub Actions + OIDC** | **GitHub → AWS & GCP** | `pr-checks.yml` runs tests + `terraform plan` on PRs; `deploy.yml` builds, pushes, applies Terraform, and deploys on merge to `main`. Zero static cloud access keys in GitHub. |

### Cross-Cloud Communication (Bidirectional)
1. **GCP → AWS (Keyless OIDC):** Google Cloud Run fetches a Google-signed OIDC identity token from the Cloud Run metadata server (`audience=sts.amazonaws.com`) and exchanges it via AWS STS `AssumeRoleWithWebIdentity` for temporary S3 credentials to mint presigned PUT/GET URLs and delete objects in the private AWS S3 bucket.
2. **AWS → GCP (HMAC-Signed Webhook):** When a photo lands in private AWS S3 (`uploads/`), S3 triggers AWS Lambda, which generates a thumbnail with Pillow, reads the shared secret from **AWS Secrets Manager**, and POSTs an HMAC-SHA256 signed callback (`X-Webhook-Timestamp`, `X-Webhook-Signature`) to Google Cloud Run. Cloud Run verifies the signature using the secret mounted from **Google Secret Manager** and updates **Google Cloud Firestore** to `READY`.

---

## 3. Resources Created Out-of-Band (Bootstrap) & Justification

All application infrastructure lives in Terraform (`infra/gcp/` and `infra/aws/`). The following one-time prerequisites are created outside the main stacks (automated by `scripts/bootstrap.ps1` / `scripts/bootstrap.sh` except for the Entra ID & GA4 web console registrations):

| Resource | How Created | Why Not Inside `infra/gcp` or `infra/aws`? |
| :--- | :--- | :--- |
| **Terraform Remote State Buckets** (S3 + GCS) | `scripts/bootstrap.ps1` | Chicken-and-egg problem: Terraform cannot create the backend bucket that stores its own state before `terraform init`. |
| **GitHub Actions OIDC Providers & Deployer Roles** (AWS IAM OIDC + GCP WIF) | `scripts/bootstrap.ps1` | Must exist before GitHub Actions can authenticate to run `terraform plan` or `terraform apply`. |
| **Secret Manager Secret Values** (`photovault/webhook-hmac-secret` & `photovault-webhook-hmac-secret`) | `scripts/bootstrap.ps1` | Generating and populating secret plaintext directly in AWS & GCP Secret Managers avoids ever writing secret values into git, CI logs, or Terraform state files. Terraform still manages all IAM access bindings and Cloud Run secret references. |
| **Microsoft Entra ID App Registration** | Azure / Entra Portal | Hosted in a separate Microsoft Entra tenant (not AWS or GCP); requires interactive SPA redirect URI & API scope setup once. |
| **Google Analytics 4 Property & Data Stream** | Google Analytics Console | GA4 Measurement IDs (`G-...`) are provisioned in Google Analytics, which is outside GCP IAM/Terraform resource scope. |

---

## 4. How to Deploy

### Prerequisites
- Accounts on **AWS**, **Google Cloud**, **Microsoft Entra ID** (Azure free/student tenant), **Google Analytics 4**, and **GitHub**.
- Local CLIs (for the one-time bootstrap): `aws`, `gcloud`, `gh`, `terraform >= 1.10`, `python 3.12`, `node 20`.
- **Budget alerts first:** Set a \$5 billing alert in both AWS Billing & GCP Billing before deploying (our Terraform stacks also provision `aws_budgets_budget` and optional `google_billing_budget`).

### Step 1: Register App in Microsoft Entra ID
1. Open [Microsoft Entra Admin Center](https://entra.microsoft.com) → **App registrations** → **New registration**.
   - Name: `PhotoVault`
   - Supported account types: *Accounts in this organizational directory only* (or *Multitenant and personal Microsoft accounts*).
   - Redirect URI: Platform **Single-page application (SPA)** → `http://localhost:5173`.
2. Copy the **Application (client) ID** (`ENTRA_CLIENT_ID`) and **Directory (tenant) ID** (`ENTRA_TENANT_ID`).
3. Go to **Expose an API** → **Add** Application ID URI (`api://<ENTRA_CLIENT_ID>`) → **Add a scope**:
   - Scope name: `access_as_user`
   - Who can consent: *Admins and users*
4. Go to **Manifest** and ensure `"requestedAccessTokenVersion": 2` (or `"accessTokenAcceptedVersion": 2`).
5. *(After Step 4 deploys CloudFront)* Add `https://<your-cloudfront-domain>` as a second SPA Redirect URI in **Authentication**.

### Step 2: Create a Google Analytics 4 Property
1. Open [Google Analytics](https://analytics.google.com) → **Admin** → **Create Property** → Web stream.
2. Copy the **Measurement ID** (`G-XXXXXXXXXX`).

### Step 3: Run the One-Time Bootstrap Script
Authenticate `aws` and `gcloud` locally, then run:

```powershell
# Windows PowerShell
.\scripts\bootstrap.ps1 `
  -GithubRepo "your-username/photovault-multicloud" `
  -GcpProjectId "your-gcp-project-id" `
  -GcpRegion "europe-west3" `
  -AwsRegion "eu-central-1"
```

```bash
# macOS / Linux / Git Bash
./scripts/bootstrap.sh your-username/photovault-multicloud your-gcp-project-id europe-west3 eu-central-1
```

### Step 4: Configure GitHub Repository Variables & Deploy
The bootstrap script prints the exact `gh variable set` commands. Notice that **zero static cloud secrets** are stored in GitHub — only non-secret identifiers and OIDC provider paths:

| GitHub Repository Variable | Example Value |
| :--- | :--- |
| `AWS_ACCOUNT_ID` | `123456789012` |
| `AWS_REGION` | `eu-central-1` |
| `AWS_TFSTATE_BUCKET` | `photovault-tfstate-123456789012-eu-central-1` |
| `AWS_DEPLOY_ROLE_ARN` | `arn:aws:iam::123456789012:role/photovault-github-actions-deploy` |
| `GCP_PROJECT_ID` | `my-gcp-project-123` |
| `GCP_REGION` | `europe-west3` |
| `GCP_TFSTATE_BUCKET` | `photovault-tfstate-my-gcp-project-123` |
| `GCP_WIF_PROVIDER` | `projects/123.../locations/global/workloadIdentityPools/photovault-github-pool/providers/github-oidc` |
| `GCP_DEPLOYER_SA` | `photovault-github-deployer@my-gcp-project-123.iam.gserviceaccount.com` |
| `ENTRA_TENANT_ID` | `xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx` |
| `ENTRA_CLIENT_ID` | `yyyyyyyy-yyyy-yyyy-yyyy-yyyyyyyyyyyy` |
| `GA4_MEASUREMENT_ID` | `G-XXXXXXXXXX` |
| `BUDGET_ALERT_EMAIL` | `you@university.edu` |
| `GCP_BILLING_ACCOUNT_ID` | *(optional)* `012345-6789AB-CDEF01` |

Push to a feature branch and open a **Pull Request** to watch `PR Checks & Terraform Plan` execute tests and `terraform plan` on both clouds. Merge to `main` to trigger `Deploy Multi-Cloud (GCP + AWS)`. Finally, add the output CloudFront URL to your Entra ID App Registration's SPA Redirect URIs!

### Step 5: Tear Down When Done (Keep Cost at \$0)
```powershell
.\scripts\destroy.ps1 -GcpProjectId "your-gcp-project-id" -AwsRegion "eu-central-1"
```

---

## 5. Local Development & Testing

```powershell
# Backend unit tests (Entra RS256 JWT validation, Firestore lifecycle, HMAC webhook)
cd backend
pip install -r requirements-dev.txt
pytest -v

# Lambda unit tests (Pillow thumbnail & EXIF extraction, S3 event handler)
cd ../lambda
pip install -r requirements.txt pytest
pytest -v

# Frontend typecheck & dev server
cd ../frontend
npm install
npm run typecheck
npm run dev
```

---

## 6. Cost Estimate & Actual Cost

All services scale to zero and rely exclusively on Always Free tiers / low pay-per-use pricing:

| Service | Provider | Expected Demo Usage | Free Tier Allowance | Estimated Monthly Cost |
| :--- | :--- | :--- | :--- | :--- |
| CloudFront | AWS | < 100 MB, < 2,000 reqs | 1 TB transfer, 10M reqs/mo (Always Free) | \$0.00 |
| S3 (Web + Photos + State) | AWS | < 100 MB, < 1,000 PUT/GET | 5 GB / 20k GET / 2k PUT (12-mo) or ~\$0.01 | \$0.00 – \$0.02 |
| AWS Lambda | AWS | < 500 invocations | 1M requests + 400k GB-sec/mo (Always Free) | \$0.00 |
| AWS Secrets Manager | AWS | 1 secret | \$0.40/secret/mo (prorated ~\$0.01/day) | \$0.05 – \$0.40 |
| Cloud Run | GCP | < 2,000 requests (scales to 0) | 2M reqs + 180k vCPU-sec/mo (Always Free) | \$0.00 |
| Cloud Firestore | GCP | < 1 MB, < 2,000 ops | 1 GiB + 50k reads + 20k writes/day (Always Free) | \$0.00 |
| Google Secret Manager | GCP | 1 secret version | 6 active secret versions/mo (Always Free) | \$0.00 |
| Artifact Registry | GCP | 1–3 slim Docker images (~250 MB) | 500 MB/mo (Always Free) | \$0.00 |
| Microsoft Entra ID & GA4 | Microsoft / Google | Free tier | Included | \$0.00 |
| **Total** | | | **Budget alert: \$5/account** | **< \$0.50 / month** |

### Actual Cost Screenshots

#### AWS Billing & Monthly Budget (USD 0.00 / USD 5.00)
![AWS Cost and Budget Alert](docs/cost-aws.png)

#### Google Cloud Billing & Monthly Budget (₺0.00 / ₺100.00)
![GCP Cost and Budget Alert](docs/cost-gcp.jpg)

---

## 7. Team Member Contributions

| Team Member | Responsibilities & Contributions |
| :--- | :--- |
| **Alperen İnaç** | Full multi-cloud architecture design, AWS Terraform stack (S3, CloudFront OAC, Lambda, Secrets Manager, Budgets), GCP Terraform stack (Cloud Run, Firestore, Artifact Registry, Secret Manager, Budgets), FastAPI backend with Entra ID JWT validation & keyless GCP→AWS OIDC, Pillow S3-triggered Lambda, React + Vite frontend with MSAL & GA4, GitHub Actions OIDC CI/CD, and demo video. |

---

## 8. Suggested 10-Minute Demo Video Outline

1. **0:00 – 1:00 — Idea & Architecture:** Walk through the Mermaid diagram above, explaining why AWS hosts S3 + CloudFront + event-triggered Lambda while GCP hosts Cloud Run + Firestore, and how they communicate bidirectionally.
2. **1:00 – 5:00 — Live Application Walkthrough:**
   - Sign in with **Microsoft Entra ID** (show JWT / profile header).
   - Upload a photo with album & caption → show `LAMBDA PROCESSING` state → auto-refresh into `READY` with thumbnail, extracted resolution, dominant color, SHA-256, and processing time (proving Firestore + private S3 + S3-triggered Lambda + cross-cloud callback).
   - Open **Google Analytics 4 Real-Time** view side-by-side and show the custom `upload_photo` event arriving live.
   - Delete a photo to show cleanup across both S3 and Firestore.
3. **5:00 – 9:00 — IaC, CI/CD & Secrets:**
   - Show `infra/gcp/` and `infra/aws/` Terraform stacks + remote state buckets in S3 & GCS.
   - Show a GitHub Pull Request running `PR Checks & Terraform Plan` via OIDC, then merge to `main` triggering `Deploy Multi-Cloud (GCP + AWS)`.
   - Open **AWS Secrets Manager** and **Google Secret Manager** consoles to verify zero secrets exist in git or plain app settings.
4. **9:00 – 10:00 — Costs & Future Improvements:** Show AWS + GCP billing dashboards (under \$1), budget alerts, `destroy.ps1`, and improvements (custom domain with ACM, Cloud Armor/WAF, multi-size thumbnails, Dead-Letter Queue for failed Lambda callbacks).
