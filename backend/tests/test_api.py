"""Unit tests for PhotoVault FastAPI backend (Entra ID JWT, Firestore, AWS S3, HMAC webhook)."""

import json
import time
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt

from app.config import Settings
from app.db import InMemoryPhotoRepository
from app.main import create_app
from app.webhook import compute_webhook_signature

TEST_HMAC_SECRET = "unit-test-shared-hmac-secret-at-least-32-bytes"
TEST_TENANT_ID = "11111111-2222-3333-4444-555555555555"
TEST_CLIENT_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


class FakeS3Storage:
    def __init__(self) -> None:
        self.deleted_keys: list[str] = []

    def generate_upload_url(self, object_key: str, content_type: str) -> str:
        return f"https://fake-s3.amazonaws.com/{object_key}?upload=1&ct={content_type}"

    def generate_download_url(self, object_key: str) -> str:
        return f"https://fake-s3.amazonaws.com/{object_key}?download=1"

    def delete_objects(self, keys: list[str]) -> None:
        self.deleted_keys.extend([k for k in keys if k])


def _make_test_client(allow_dev_bypass: bool = True) -> tuple[TestClient, InMemoryPhotoRepository, FakeS3Storage]:
    settings = Settings(
        entra_tenant_id=TEST_TENANT_ID,
        entra_client_id=TEST_CLIENT_ID,
        aws_s3_bucket="test-bucket",
        webhook_hmac_secret=TEST_HMAC_SECRET,
        allow_dev_auth_bypass=allow_dev_bypass,
        use_in_memory_db=True,
    )
    repo = InMemoryPhotoRepository()
    storage = FakeS3Storage()
    app = create_app(repo_override=repo, storage_override=storage, settings_override=settings)
    return TestClient(app), repo, storage


def test_health_endpoint() -> None:
    client, _, _ = _make_test_client()
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["api_cloud"] == "gcp-cloud-run"
    assert body["storage_cloud"] == "aws-s3-private"


def test_requires_auth_for_api_routes() -> None:
    client, _, _ = _make_test_client(allow_dev_bypass=False)
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/photos").status_code == 401


def test_entra_id_rs256_jwt_validation() -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    token = jwt.encode(
        {
            "oid": "entra-user-oid-123",
            "sub": "entra-user-sub-123",
            "name": "Ada Lovelace",
            "preferred_username": "ada@university.edu",
            "tid": TEST_TENANT_ID,
            "aud": f"api://{TEST_CLIENT_ID}",
            "iss": f"https://login.microsoftonline.com/{TEST_TENANT_ID}/v2.0",
            "exp": int(time.time()) + 600,
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key-1"},
    )

    fake_jwk_client = SimpleNamespace(
        get_signing_key_from_jwt=lambda _tok: SimpleNamespace(key=public_key)
    )

    client, _, _ = _make_test_client(allow_dev_bypass=False)
    with patch("app.auth._get_jwk_client", return_value=fake_jwk_client):
        resp = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})

    assert resp.status_code == 200
    data = resp.json()
    assert data["user_id"] == "entra-user-oid-123"
    assert data["name"] == "Ada Lovelace"
    assert data["email"] == "ada@university.edu"


def test_full_multicloud_photo_lifecycle() -> None:
    client, _, storage = _make_test_client(allow_dev_bypass=True)
    auth_headers = {
        "X-Dev-User-Id": "user-42",
        "X-Dev-User-Name": "Test Student",
        "X-Dev-User-Email": "student@example.edu",
    }

    # 1. Request presigned S3 upload URL
    upload_resp = client.post(
        "/api/photos/upload-url",
        headers=auth_headers,
        json={
            "filename": "sunset trip.jpg",
            "content_type": "image/jpeg",
            "file_size_bytes": 245000,
            "caption": "Golden hour in Istanbul",
            "album": "Travel",
        },
    )
    assert upload_resp.status_code == 201
    upload_data = upload_resp.json()
    photo_id = upload_data["photo_id"]
    assert upload_data["object_key"].startswith(f"uploads/user-42/{photo_id}/")
    assert "fake-s3.amazonaws.com" in upload_data["upload_url"]

    # 2. Simulate cross-cloud HMAC webhook from AWS Lambda
    webhook_payload = {
        "width": 1920,
        "height": 1080,
        "format": "JPEG",
        "file_size_bytes": 245000,
        "dominant_color": "#e07a5f",
        "sha256": "abc123",
        "camera_model": "Pixel 9",
        "thumbnail_key": f"thumbnails/user-42/{photo_id}.jpg",
        "processing_ms": 142,
    }
    raw_body = json.dumps(webhook_payload).encode("utf-8")
    ts = str(int(time.time()))
    sig = compute_webhook_signature(TEST_HMAC_SECRET, ts, raw_body)

    cb_resp = client.post(
        f"/api/internal/photos/{photo_id}/processed",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Timestamp": ts,
            "X-Webhook-Signature": sig,
        },
    )
    assert cb_resp.status_code == 200
    assert cb_resp.json()["status"] == "READY"
    assert cb_resp.json()["width"] == 1920

    # 3. Verify photo appears in gallery with presigned thumbnail & original URLs
    list_resp = client.get("/api/photos", headers=auth_headers)
    assert list_resp.status_code == 200
    gallery = list_resp.json()
    assert gallery["total_count"] == 1
    assert gallery["ready_count"] == 1
    assert gallery["albums"] == ["Travel"]
    assert gallery["photos"][0]["thumbnail_url"].startswith("https://fake-s3.amazonaws.com/thumbnails/")

    # 4. Delete photo and confirm both original & thumbnail keys are removed from S3
    del_resp = client.delete(f"/api/photos/{photo_id}", headers=auth_headers)
    assert del_resp.status_code == 204
    assert len(storage.deleted_keys) == 2


def test_webhook_rejects_bad_signature_and_stale_timestamp() -> None:
    client, _, _ = _make_test_client()
    raw_body = b'{"width": 100, "height": 100, "format": "PNG", "file_size_bytes": 10, "thumbnail_key": "t.jpg"}'

    # Bad signature
    resp = client.post(
        "/api/internal/photos/missing/processed",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Timestamp": str(int(time.time())),
            "X-Webhook-Signature": "sha256=deadbeef",
        },
    )
    assert resp.status_code == 401

    # Stale timestamp (replay attack)
    old_ts = str(int(time.time()) - 1000)
    old_sig = compute_webhook_signature(TEST_HMAC_SECRET, old_ts, raw_body)
    resp_old = client.post(
        "/api/internal/photos/missing/processed",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Timestamp": old_ts,
            "X-Webhook-Signature": old_sig,
        },
    )
    assert resp_old.status_code == 401
