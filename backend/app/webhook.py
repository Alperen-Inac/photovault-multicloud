"""HMAC-SHA256 verification for cross-cloud callbacks from AWS Lambda to GCP Cloud Run."""

import hashlib
import hmac
import time

from fastapi import HTTPException, status


def compute_webhook_signature(secret: str, timestamp: str, body: bytes) -> str:
    clean_secret = secret.strip()
    payload = f"{timestamp}.".encode("utf-8") + body
    digest = hmac.new(clean_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_webhook_signature(
    secret: str,
    timestamp_header: str | None,
    signature_header: str | None,
    body: bytes,
    max_age_seconds: int = 300,
) -> None:
    clean_secret = secret.strip()
    if not clean_secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="WEBHOOK_HMAC_SECRET is not configured from Google Secret Manager.",
        )

    if not timestamp_header or not signature_header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing cross-cloud webhook signature headers.",
        )

    try:
        ts = int(timestamp_header)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook timestamp header.",
        ) from exc

    if abs(int(time.time()) - ts) > max_age_seconds:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Webhook timestamp outside replay protection window.",
        )

    expected = compute_webhook_signature(secret, timestamp_header, body)
    if not hmac.compare_digest(expected, signature_header):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid cross-cloud webhook HMAC signature.",
        )
