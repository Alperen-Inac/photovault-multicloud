import { ExternalLink, X } from "lucide-react";
import { PhotoRecord } from "../services/api";

interface PhotoModalProps {
  photo: PhotoRecord | null;
  onClose: () => void;
}

export function PhotoModal({ photo, onClose }: PhotoModalProps) {
  if (!photo) return null;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-content" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <h3>{photo.filename}</h3>
            <p className="muted small">{photo.caption || "No caption provided"}</p>
          </div>
          <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close modal">
            <X size={18} />
          </button>
        </div>

        <div className="modal-image-wrap">
          {photo.original_url && (
            <img src={photo.original_url} alt={photo.caption || photo.filename} />
          )}
        </div>

        <div className="modal-grid">
          <div>
            <span className="meta-label">Status</span>
            <strong>{photo.status}</strong>
          </div>
          <div>
            <span className="meta-label">Album</span>
            <strong>{photo.album}</strong>
          </div>
          <div>
            <span className="meta-label">Dimensions</span>
            <strong>
              {photo.width && photo.height ? `${photo.width} x ${photo.height} (${photo.format})` : "Pending"}
            </strong>
          </div>
          <div>
            <span className="meta-label">Dominant Color</span>
            <strong className="color-cell">
              {photo.dominant_color && (
                <span className="swatch" style={{ background: photo.dominant_color }} />
              )}
              {photo.dominant_color || "Pending"}
            </strong>
          </div>
          <div>
            <span className="meta-label">Camera (EXIF)</span>
            <strong>{photo.camera_model || "Not present"}</strong>
          </div>
          <div>
            <span className="meta-label">Lambda Processing</span>
            <strong>{photo.processing_ms !== null ? `${photo.processing_ms} ms` : "Pending"}</strong>
          </div>
        </div>

        {photo.sha256 && (
          <div className="sha-box">
            <span className="meta-label">SHA-256 (computed by AWS Lambda)</span>
            <code>{photo.sha256}</code>
          </div>
        )}

        {photo.original_url && (
          <div className="modal-footer">
            <a
              href={photo.original_url}
              target="_blank"
              rel="noreferrer"
              className="btn btn-primary btn-sm"
            >
              <ExternalLink size={14} />
              Open Presigned S3 Original
            </a>
          </div>
        )}
      </div>
    </div>
  );
}
