"""Persistence layer backed by Google Cloud Firestore (with in-memory test double)."""

from datetime import datetime, timezone
from typing import Any, Protocol

from google.cloud import firestore


class PhotoRepositoryProtocol(Protocol):
    def create_photo(self, record: dict[str, Any]) -> dict[str, Any]: ...
    def get_photo(self, photo_id: str) -> dict[str, Any] | None: ...
    def list_user_photos(self, user_id: str, album: str | None = None) -> list[dict[str, Any]]: ...
    def mark_processed(self, photo_id: str, metadata: dict[str, Any]) -> dict[str, Any] | None: ...
    def delete_photo(self, photo_id: str) -> bool: ...


class FirestorePhotoRepository:
    def __init__(self, project_id: str, collection_name: str = "photos") -> None:
        self._project_id = project_id
        self._collection_name = collection_name
        self._client: firestore.Client | None = None

    @property
    def _collection(self):
        if self._client is None:
            self._client = firestore.Client(project=self._project_id or None)
        return self._client.collection(self._collection_name)

    def create_photo(self, record: dict[str, Any]) -> dict[str, Any]:
        doc_ref = self._collection.document(record["photo_id"])
        doc_ref.set(record)
        return record

    def get_photo(self, photo_id: str) -> dict[str, Any] | None:
        doc = self._collection.document(photo_id).get()
        if not doc.exists:
            return None
        return doc.to_dict()

    def list_user_photos(self, user_id: str, album: str | None = None) -> list[dict[str, Any]]:
        query = self._collection.where(filter=firestore.FieldFilter("user_id", "==", user_id))
        docs = [doc.to_dict() for doc in query.stream() if doc.exists]
        if album and album != "All":
            docs = [d for d in docs if d.get("album") == album]
        docs.sort(key=lambda d: d.get("created_at", ""), reverse=True)
        return docs

    def mark_processed(self, photo_id: str, metadata: dict[str, Any]) -> dict[str, Any] | None:
        doc_ref = self._collection.document(photo_id)
        doc = doc_ref.get()
        if not doc.exists:
            return None
        update_payload = {
            **metadata,
            "status": "READY",
            "processed_at": datetime.now(timezone.utc).isoformat(),
        }
        doc_ref.update(update_payload)
        updated = doc.to_dict() or {}
        updated.update(update_payload)
        return updated

    def delete_photo(self, photo_id: str) -> bool:
        doc_ref = self._collection.document(photo_id)
        if not doc_ref.get().exists:
            return False
        doc_ref.delete()
        return True


class InMemoryPhotoRepository:
    """In-memory repository used only for automated unit tests and offline dev."""

    def __init__(self) -> None:
        self._items: dict[str, dict[str, Any]] = {}

    def create_photo(self, record: dict[str, Any]) -> dict[str, Any]:
        self._items[record["photo_id"]] = dict(record)
        return dict(record)

    def get_photo(self, photo_id: str) -> dict[str, Any] | None:
        item = self._items.get(photo_id)
        return dict(item) if item else None

    def list_user_photos(self, user_id: str, album: str | None = None) -> list[dict[str, Any]]:
        docs = [dict(v) for v in self._items.values() if v.get("user_id") == user_id]
        if album and album != "All":
            docs = [d for d in docs if d.get("album") == album]
        docs.sort(key=lambda d: d.get("created_at", ""), reverse=True)
        return docs

    def mark_processed(self, photo_id: str, metadata: dict[str, Any]) -> dict[str, Any] | None:
        item = self._items.get(photo_id)
        if not item:
            return None
        item.update(metadata)
        item["status"] = "READY"
        item["processed_at"] = datetime.now(timezone.utc).isoformat()
        return dict(item)

    def delete_photo(self, photo_id: str) -> bool:
        return self._items.pop(photo_id, None) is not None
