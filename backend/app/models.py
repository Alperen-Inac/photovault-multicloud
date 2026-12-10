from typing import Literal
from pydantic import BaseModel, Field, field_validator

ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_UPLOAD_SIZE_BYTES = 15 * 1024 * 1024  # 15 MB


class UserProfile(BaseModel):
    user_id: str
    name: str
    email: str
    tenant_id: str


class UploadUrlRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=160)
    content_type: str
    file_size_bytes: int = Field(..., gt=0, le=MAX_UPLOAD_SIZE_BYTES)
    caption: str = Field(default="", max_length=300)
    album: str = Field(default="General", min_length=1, max_length=60)

    @field_validator("content_type")
    @classmethod
    def validate_content_type(cls, v: str) -> str:
        normalized = v.strip().lower()
        if normalized not in ALLOWED_CONTENT_TYPES:
            raise ValueError(
                f"Unsupported content type '{v}'. Allowed: {', '.join(sorted(ALLOWED_CONTENT_TYPES))}"
            )
        return normalized


class UploadUrlResponse(BaseModel):
    photo_id: str
    upload_url: str
    object_key: str
    expires_in_seconds: int


class PhotoMetadataUpdate(BaseModel):
    width: int = Field(..., ge=1)
    height: int = Field(..., ge=1)
    format: str = Field(..., min_length=1, max_length=20)
    file_size_bytes: int = Field(..., ge=1)
    dominant_color: str = Field(default="#6366f1", max_length=16)
    sha256: str = Field(default="", max_length=64)
    camera_model: str | None = Field(default=None, max_length=120)
    thumbnail_key: str = Field(..., min_length=1, max_length=512)
    processing_ms: int = Field(default=0, ge=0)


class PhotoRecord(BaseModel):
    photo_id: str
    user_id: str
    filename: str
    content_type: str
    caption: str = ""
    album: str = "General"
    status: Literal["PENDING_UPLOAD", "READY", "FAILED"] = "PENDING_UPLOAD"
    object_key: str
    thumbnail_key: str | None = None
    original_url: str | None = None
    thumbnail_url: str | None = None
    file_size_bytes: int = 0
    width: int | None = None
    height: int | None = None
    format: str | None = None
    dominant_color: str | None = None
    sha256: str | None = None
    camera_model: str | None = None
    processing_ms: int | None = None
    created_at: str
    processed_at: str | None = None


class PhotoListResponse(BaseModel):
    photos: list[PhotoRecord]
    total_count: int
    ready_count: int
    total_bytes: int
    albums: list[str]
