"""Cross-cloud AWS S3 client called from Google Cloud Run via keyless OIDC federation."""

from datetime import datetime, timedelta, timezone
import logging
import threading
from typing import Protocol

import boto3
from botocore.config import Config
import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

GCP_METADATA_IDENTITY_URL = (
    "http://metadata.google.internal/computeMetadata/v1/instance/"
    "service-accounts/default/identity"
)


class StorageProtocol(Protocol):
    def generate_upload_url(self, object_key: str, content_type: str) -> str: ...
    def generate_download_url(self, object_key: str) -> str: ...
    def delete_objects(self, keys: list[str]) -> None: ...


class CrossCloudS3Storage:
    """Signs S3 presigned URLs & deletes objects in a private AWS S3 bucket from GCP Cloud Run.

    In production on Cloud Run, uses keyless OIDC Workload Identity Federation:
      GCP Metadata Server (Google OIDC ID token) -> AWS STS AssumeRoleWithWebIdentity -> S3.
    Locally, falls back to standard boto3 credentials if AWS_ROLE_ARN is unset.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._cached_s3_client = None
        self._credentials_expiry: datetime | None = None

    def _fetch_gcp_oidc_token(self) -> str:
        response = httpx.get(
            GCP_METADATA_IDENTITY_URL,
            params={"audience": "sts.amazonaws.com", "format": "full"},
            headers={"Metadata-Flavor": "Google"},
            timeout=5.0,
        )
        response.raise_for_status()
        return response.text.strip()

    def _s3_endpoint_url(self) -> str:
        return f"https://s3.{self._settings.aws_region}.amazonaws.com"

    def _s3_config(self) -> Config:
        return Config(signature_version="s3v4", s3={"addressing_style": "virtual"})

    def _get_s3_client(self):
        if not self._settings.aws_role_arn:
            # Local development fallback (uses default AWS credential chain)
            if self._cached_s3_client is None:
                self._cached_s3_client = boto3.client(
                    "s3",
                    region_name=self._settings.aws_region,
                    endpoint_url=self._s3_endpoint_url(),
                    config=self._s3_config(),
                )
            return self._cached_s3_client

        with self._lock:
            now = datetime.now(timezone.utc)
            if (
                self._cached_s3_client is not None
                and self._credentials_expiry is not None
                and now < (self._credentials_expiry - timedelta(minutes=5))
            ):
                return self._cached_s3_client

            logger.info("Refreshing cross-cloud AWS STS credentials via GCP OIDC federation")
            oidc_token = self._fetch_gcp_oidc_token()
            sts_client = boto3.client(
                "sts",
                region_name=self._settings.aws_region,
                endpoint_url=f"https://sts.{self._settings.aws_region}.amazonaws.com",
            )
            assumed = sts_client.assume_role_with_web_identity(
                RoleArn=self._settings.aws_role_arn,
                RoleSessionName="gcp-cloudrun-photovault",
                WebIdentityToken=oidc_token,
                DurationSeconds=3600,
            )
            creds = assumed["Credentials"]
            self._credentials_expiry = creds["Expiration"].astimezone(timezone.utc)
            self._cached_s3_client = boto3.client(
                "s3",
                region_name=self._settings.aws_region,
                endpoint_url=self._s3_endpoint_url(),
                aws_access_key_id=creds["AccessKeyId"],
                aws_secret_access_key=creds["SecretAccessKey"],
                aws_session_token=creds["SessionToken"],
                config=self._s3_config(),
            )
            return self._cached_s3_client

    def generate_upload_url(self, object_key: str, content_type: str) -> str:
        client = self._get_s3_client()
        return client.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": self._settings.aws_s3_bucket,
                "Key": object_key,
                "ContentType": content_type,
            },
            ExpiresIn=self._settings.presigned_put_ttl_seconds,
        )

    def generate_download_url(self, object_key: str) -> str:
        client = self._get_s3_client()
        return client.generate_presigned_url(
            ClientMethod="get_object",
            Params={
                "Bucket": self._settings.aws_s3_bucket,
                "Key": object_key,
            },
            ExpiresIn=self._settings.presigned_get_ttl_seconds,
        )

    def delete_objects(self, keys: list[str]) -> None:
        valid_keys = [k for k in keys if k]
        if not valid_keys:
            return
        client = self._get_s3_client()
        client.delete_objects(
            Bucket=self._settings.aws_s3_bucket,
            Delete={"Objects": [{"Key": k} for k in valid_keys], "Quiet": True},
        )
