"""Unit tests for AWS Lambda S3 photo processor."""

import io
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

from PIL import Image

# Ensure lambda/ directory is importable
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import handler  # noqa: E402


def _make_sample_png(width: int = 1200, height: int = 800, color=(40, 120, 220)) -> bytes:
    img = Image.new("RGB", (width, height), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_parse_upload_key() -> None:
    assert handler.parse_upload_key("uploads/user-1/photo-abc/beach.jpg") == ("user-1", "photo-abc")
    assert handler.parse_upload_key("thumbnails/user-1/photo-abc.jpg") is None
    assert handler.parse_upload_key("other/file.txt") is None


def test_process_image_bytes_generates_thumbnail_and_metadata() -> None:
    raw = _make_sample_png(1200, 800, color=(34, 139, 34))
    thumb_bytes, meta = handler.process_image_bytes(raw)

    assert meta["width"] == 1200
    assert meta["height"] == 800
    assert meta["format"] == "PNG"
    assert meta["file_size_bytes"] == len(raw)
    assert meta["dominant_color"] == "#228b22"
    assert len(meta["sha256"]) == 64

    with Image.open(io.BytesIO(thumb_bytes)) as thumb:
        assert thumb.format == "JPEG"
        assert max(thumb.size) <= 480


def test_lambda_handler_end_to_end_with_mocks(monkeypatch) -> None:
    raw_png = _make_sample_png(800, 600)
    mock_s3 = MagicMock()
    mock_s3.get_object.return_value = {"Body": io.BytesIO(raw_png)}

    monkeypatch.setenv("CLOUD_RUN_API_URL", "https://api.example.run.app")
    monkeypatch.setenv("WEBHOOK_SECRET_ARN", "arn:aws:secretsmanager:eu-central-1:123:secret:test")
    monkeypatch.setattr(handler, "_CACHED_HMAC_SECRET", "test-secret-value")

    captured_calls: list[tuple[str, dict]] = []

    def fake_notify(photo_id: str, payload: dict) -> None:
        captured_calls.append((photo_id, payload))

    event = {
        "Records": [
            {
                "s3": {
                    "bucket": {"name": "photovault-photos-test"},
                    "object": {"key": "uploads/user-7/photo-99/my+photo.png"},
                }
            }
        ]
    }

    with patch.object(handler, "_get_s3_client", return_value=mock_s3), patch.object(
        handler, "notify_cloud_run", side_effect=fake_notify
    ):
        result = handler.lambda_handler(event, None)

    assert result == {"status": "ok", "processed_records": 1}
    mock_s3.put_object.assert_called_once()
    put_kwargs = mock_s3.put_object.call_args.kwargs
    assert put_kwargs["Key"] == "thumbnails/user-7/photo-99.jpg"
    assert put_kwargs["ServerSideEncryption"] == "AES256"

    assert len(captured_calls) == 1
    photo_id, payload = captured_calls[0]
    assert photo_id == "photo-99"
    assert payload["width"] == 800
    assert payload["height"] == 600
    assert payload["thumbnail_key"] == "thumbnails/user-7/photo-99.jpg"
