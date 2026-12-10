"""AWS Lambda event-driven photo processor (triggered by S3 ObjectCreated on uploads/).

Flow:
  1. S3 emits ObjectCreated event for uploads/{user_id}/{photo_id}/{filename}
  2. Lambda downloads original image from private S3 bucket
  3. Pillow extracts dimensions, EXIF camera model, dominant color, SHA-256 & generates 480px thumbnail
  4. Lambda uploads thumbnail to private S3 bucket under thumbnails/{user_id}/{photo_id}.jpg
  5. Lambda fetches HMAC secret from AWS Secrets Manager (cached across warm invocations)
  6. Lambda sends HMAC-SHA256 signed callback to GCP Cloud Run API -> updates Firestore to READY
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import logging
import os
import time
from typing import Any
from urllib.parse import unquote_plus
import urllib.request

import boto3
from PIL import ExifTags, Image, ImageOps

logger = logging.getLogger()
logger.setLevel(logging.INFO)

THUMBNAIL_MAX_SIZE = (480, 480)
_CACHED_HMAC_SECRET: str | None = None
_S3_CLIENT = None
_SECRETS_CLIENT = None


def _get_s3_client():
    global _S3_CLIENT
    if _S3_CLIENT is None:
        _S3_CLIENT = boto3.client("s3")
    return _S3_CLIENT


def _get_secrets_client():
    global _SECRETS_CLIENT
    if _SECRETS_CLIENT is None:
        _SECRETS_CLIENT = boto3.client("secretsmanager")
    return _SECRETS_CLIENT


def get_webhook_hmac_secret() -> str:
    """Fetch shared cross-cloud HMAC secret from AWS Secrets Manager (cached in memory)."""
    global _CACHED_HMAC_SECRET
    if _CACHED_HMAC_SECRET:
        return _CACHED_HMAC_SECRET

    secret_arn = os.environ["WEBHOOK_SECRET_ARN"]
    response = _get_secrets_client().get_secret_value(SecretId=secret_arn)
    raw_secret = response.get("SecretString", "").strip()
    if not raw_secret:
        raise RuntimeError("AWS Secrets Manager returned an empty webhook secret.")

    # Support either plain string secret or JSON {"webhook_hmac_secret": "..."}
    if raw_secret.startswith("{"):
        parsed = json.loads(raw_secret)
        raw_secret = str(parsed.get("webhook_hmac_secret") or parsed.get("secret") or "").strip()

    if not raw_secret:
        raise RuntimeError("Parsed webhook secret from AWS Secrets Manager is empty.")

    _CACHED_HMAC_SECRET = raw_secret
    return _CACHED_HMAC_SECRET


def compute_signature(secret: str, timestamp: str, body: bytes) -> str:
    payload = f"{timestamp}.".encode("utf-8") + body
    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def parse_upload_key(key: str) -> tuple[str, str] | None:
    """Extract (user_id, photo_id) from uploads/{user_id}/{photo_id}/{filename}."""
    parts = key.split("/")
    if len(parts) < 4 or parts[0] != "uploads":
        return None
    return parts[1], parts[2]


def process_image_bytes(raw_bytes: bytes) -> tuple[bytes, dict[str, Any]]:
    """Extract image metadata and generate a compressed JPEG thumbnail."""
    sha256 = hashlib.sha256(raw_bytes).hexdigest()

    with Image.open(io.BytesIO(raw_bytes)) as img:
        img_format = (img.format or "JPEG").upper()

        # Extract EXIF camera model if present
        camera_model: str | None = None
        try:
            exif = img.getexif()
            if exif:
                tag_map = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
                model_val = tag_map.get("Model")
                if model_val:
                    camera_model = str(model_val).strip()[:120]
        except Exception:
            camera_model = None

        # Respect EXIF orientation before reading dimensions and generating thumbnail
        transposed = ImageOps.exif_transpose(img)
        width, height = transposed.size

        rgb_img = transposed.convert("RGB")

        # Compute dominant color via 1x1 Lanczos downsample
        pixel = rgb_img.resize((1, 1), Image.Resampling.LANCZOS).getpixel((0, 0))
        dominant_color = "#{:02x}{:02x}{:02x}".format(pixel[0], pixel[1], pixel[2])

        # Generate thumbnail
        thumb = rgb_img.copy()
        thumb.thumbnail(THUMBNAIL_MAX_SIZE, Image.Resampling.LANCZOS)
        thumb_buf = io.BytesIO()
        thumb.save(thumb_buf, format="JPEG", quality=82, optimize=True)
        thumb_bytes = thumb_buf.getvalue()

    metadata = {
        "width": width,
        "height": height,
        "format": img_format,
        "file_size_bytes": len(raw_bytes),
        "dominant_color": dominant_color,
        "sha256": sha256,
        "camera_model": camera_model,
    }
    return thumb_bytes, metadata


def notify_cloud_run(photo_id: str, payload: dict[str, Any]) -> None:
    """Send HMAC-SHA256 signed webhook callback to Google Cloud Run API."""
    api_base = os.environ["CLOUD_RUN_API_URL"].rstrip("/")
    url = f"{api_base}/api/internal/photos/{photo_id}/processed"

    body = json.dumps(payload).encode("utf-8")
    timestamp = str(int(time.time()))
    secret = get_webhook_hmac_secret()
    signature = compute_signature(secret, timestamp, body)

    req = urllib.request.Request(
        url=url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": signature,
            "User-Agent": "PhotoVault-AWS-Lambda/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        logger.info("GCP Cloud Run callback succeeded for photo_id=%s (status=%s)", photo_id, resp.status)


def lambda_handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    """AWS Lambda entrypoint for S3 ObjectCreated notifications."""
    processed = 0
    s3 = _get_s3_client()

    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        object_key = unquote_plus(record["s3"]["object"]["key"])

        parsed = parse_upload_key(object_key)
        if not parsed:
            logger.info("Skipping non-upload object key: %s", object_key)
            continue

        user_id, photo_id = parsed
        started = time.perf_counter()
        logger.info("Processing s3://%s/%s (photo_id=%s)", bucket, object_key, photo_id)

        obj = s3.get_object(Bucket=bucket, Key=object_key)
        raw_bytes = obj["Body"].read()

        thumb_bytes, metadata = process_image_bytes(raw_bytes)
        thumbnail_key = f"thumbnails/{user_id}/{photo_id}.jpg"

        s3.put_object(
            Bucket=bucket,
            Key=thumbnail_key,
            Body=thumb_bytes,
            ContentType="image/jpeg",
            ServerSideEncryption="AES256",
        )

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        callback_payload = {
            **metadata,
            "thumbnail_key": thumbnail_key,
            "processing_ms": elapsed_ms,
        }
        notify_cloud_run(photo_id=photo_id, payload=callback_payload)
        processed += 1

    return {"status": "ok", "processed_records": processed}
