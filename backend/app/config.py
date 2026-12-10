from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Application
    app_name: str = "PhotoVault Multi-Cloud API"
    cors_allowed_origins: str = "http://localhost:5173"

    # Microsoft Entra ID Authentication
    entra_tenant_id: str = "common"
    entra_client_id: str = ""

    # Google Cloud Firestore
    gcp_project_id: str = ""
    firestore_collection: str = "photos"
    use_in_memory_db: bool = False

    # Cross-cloud AWS S3 (via GCP->AWS OIDC Workload Identity Federation)
    aws_region: str = "eu-central-1"
    aws_s3_bucket: str = ""
    aws_role_arn: str = ""
    presigned_put_ttl_seconds: int = 300
    presigned_get_ttl_seconds: int = 900

    # Cross-cloud Webhook HMAC Secret (injected from Google Secret Manager on Cloud Run)
    webhook_hmac_secret: str = ""
    webhook_max_age_seconds: int = 300

    # Local development / testing only (NEVER enable in production)
    allow_dev_auth_bypass: bool = False

    @property
    def cors_origins_list(self) -> list[str]:
        return [
            origin.strip().rstrip("/")
            for origin in self.cors_allowed_origins.split(",")
            if origin.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
