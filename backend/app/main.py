"""PhotoVault Multi-Cloud Backend API (runs on Google Cloud Run)."""

from datetime import datetime, timezone
import logging
import re
import uuid

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware

from app.auth import get_current_user
from app.config import Settings, get_settings
from app.db import FirestorePhotoRepository, InMemoryPhotoRepository, PhotoRepositoryProtocol
from app.models import (
    PhotoListResponse,
    PhotoMetadataUpdate,
    PhotoRecord,
    UploadUrlRequest,
    UploadUrlResponse,
    UserProfile,
)
from app.storage import CrossCloudS3Storage, StorageProtocol
from app.webhook import verify_webhook_signature

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

FILENAME_SAFE_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def _sanitize_filename(filename: str) -> str:
    cleaned = FILENAME_SAFE_RE.sub("_", filename.strip())
    return cleaned[:100] or "photo.jpg"


def create_app(
    repo_override: PhotoRepositoryProtocol | None = None,
    storage_override: StorageProtocol | None = None,
    settings_override: Settings | None = None,
) -> FastAPI:
    settings = settings_override or get_settings()

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="Multi-cloud PhotoVault backend (GCP Cloud Run + Firestore <-> AWS S3 + Lambda)",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Dev-User-Id", "X-Dev-User-Name", "X-Dev-User-Email"],
    )

    if repo_override is not None:
        repo: PhotoRepositoryProtocol = repo_override
    elif settings.use_in_memory_db:
        repo = InMemoryPhotoRepository()
    else:
        repo = FirestorePhotoRepository(
            project_id=settings.gcp_project_id,
            collection_name=settings.firestore_collection,
        )

    storage: StorageProtocol = storage_override or CrossCloudS3Storage(settings)

    def get_repo() -> PhotoRepositoryProtocol:
        return repo

    def get_storage() -> StorageProtocol:
        return storage

    def get_app_settings() -> Settings:
        return settings

    app.dependency_overrides[get_settings] = get_app_settings

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {
            "status": "ok",
            "api_cloud": "gcp-cloud-run",
            "database": "gcp-firestore",
            "storage_cloud": "aws-s3-private",
            "event_processor": "aws-lambda",
            "auth": "microsoft-entra-id",
        }

    @app.get("/api/me", response_model=UserProfile)
    async def get_me(user: UserProfile = Depends(get_current_user)) -> UserProfile:
        return user

    @app.post("/api/photos/upload-url", response_model=UploadUrlResponse, status_code=status.HTTP_201_CREATED)
    async def create_upload_url(
        payload: UploadUrlRequest,
        user: UserProfile = Depends(get_current_user),
        photo_repo: PhotoRepositoryProtocol = Depends(get_repo),
        s3: StorageProtocol = Depends(get_storage),
    ) -> UploadUrlResponse:
        photo_id = uuid.uuid4().hex
        safe_name = _sanitize_filename(payload.filename)
        object_key = f"uploads/{user.user_id}/{photo_id}/{safe_name}"

        record = {
            "photo_id": photo_id,
            "user_id": user.user_id,
            "filename": safe_name,
            "content_type": payload.content_type,
            "caption": payload.caption.strip(),
            "album": payload.album.strip() or "General",
            "status": "PENDING_UPLOAD",
            "object_key": object_key,
            "thumbnail_key": None,
            "file_size_bytes": payload.file_size_bytes,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "processed_at": None,
        }
        photo_repo.create_photo(record)

        upload_url = s3.generate_upload_url(object_key=object_key, content_type=payload.content_type)
        logger.info("Issued cross-cloud AWS S3 presigned upload URL for photo_id=%s", photo_id)

        return UploadUrlResponse(
            photo_id=photo_id,
            upload_url=upload_url,
            object_key=object_key,
            expires_in_seconds=settings.presigned_put_ttl_seconds,
        )

    @app.get("/api/photos", response_model=PhotoListResponse)
    async def list_photos(
        album: str | None = Query(default=None),
        user: UserProfile = Depends(get_current_user),
        photo_repo: PhotoRepositoryProtocol = Depends(get_repo),
        s3: StorageProtocol = Depends(get_storage),
    ) -> PhotoListResponse:
        all_user_docs = photo_repo.list_user_photos(user.user_id)
        albums = sorted({d.get("album", "General") for d in all_user_docs})

        filtered = (
            [d for d in all_user_docs if d.get("album") == album]
            if album and album != "All"
            else all_user_docs
        )

        enriched: list[PhotoRecord] = []
        for doc in filtered:
            original_url = s3.generate_download_url(doc["object_key"]) if doc.get("object_key") else None
            thumbnail_url = (
                s3.generate_download_url(doc["thumbnail_key"]) if doc.get("thumbnail_key") else None
            )
            enriched.append(
                PhotoRecord(
                    **doc,
                    original_url=original_url,
                    thumbnail_url=thumbnail_url,
                )
            )

        ready_count = sum(1 for d in all_user_docs if d.get("status") == "READY")
        total_bytes = sum(int(d.get("file_size_bytes", 0)) for d in all_user_docs)

        return PhotoListResponse(
            photos=enriched,
            total_count=len(all_user_docs),
            ready_count=ready_count,
            total_bytes=total_bytes,
            albums=albums,
        )

    @app.delete("/api/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_photo(
        photo_id: str,
        user: UserProfile = Depends(get_current_user),
        photo_repo: PhotoRepositoryProtocol = Depends(get_repo),
        s3: StorageProtocol = Depends(get_storage),
    ) -> None:
        doc = photo_repo.get_photo(photo_id)
        if not doc or doc.get("user_id") != user.user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo not found.")

        keys_to_delete = [doc.get("object_key", ""), doc.get("thumbnail_key") or ""]
        s3.delete_objects(keys_to_delete)
        photo_repo.delete_photo(photo_id)
        logger.info("Deleted photo_id=%s from AWS S3 and GCP Firestore", photo_id)

    @app.post("/api/internal/photos/{photo_id}/processed", response_model=PhotoRecord)
    async def photo_processed_webhook(
        photo_id: str,
        request: Request,
        photo_repo: PhotoRepositoryProtocol = Depends(get_repo),
    ) -> PhotoRecord:
        raw_body = await request.body()
        verify_webhook_signature(
            secret=settings.webhook_hmac_secret,
            timestamp_header=request.headers.get("X-Webhook-Timestamp"),
            signature_header=request.headers.get("X-Webhook-Signature"),
            body=raw_body,
            max_age_seconds=settings.webhook_max_age_seconds,
        )

        metadata = PhotoMetadataUpdate.model_validate_json(raw_body)
        updated = photo_repo.mark_processed(photo_id, metadata.model_dump())
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo record not found.")

        logger.info(
            "Received AWS Lambda callback for photo_id=%s (%dx%d %s)",
            photo_id,
            metadata.width,
            metadata.height,
            metadata.format,
        )
        return PhotoRecord(**updated)

    return app


app = create_app()
