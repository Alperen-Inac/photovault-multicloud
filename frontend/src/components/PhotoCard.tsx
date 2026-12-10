import { Clock, Cpu, Expand, Trash2 } from "lucide-react";
import { PhotoRecord } from "../services/api";

interface PhotoCardProps {
  photo: PhotoRecord;
  onSelect: (photo: PhotoRecord) => void;
  onDelete: (photo: PhotoRecord) => void;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function PhotoCard({ photo, onSelect, onDelete }: PhotoCardProps) {
  const isReady = photo.status === "READY";
  const previewSrc = photo.thumbnail_url || photo.original_url;

  return (
    <article className="photo-card">
      <div
        className="photo-thumb-wrap"
        style={{ backgroundColor: photo.dominant_color || "#1e293b" }}
        onClick={() => onSelect(photo)}
      >
        {previewSrc && isReady ? (
          <img src={previewSrc} alt={photo.caption || photo.filename} loading="lazy" />
        ) : (
          <div className="processing-placeholder">
            <Cpu size={24} className="pulse" />
            <span>Processing on AWS Lambda...</span>
          </div>
        )}

        <span className={`status-badge ${isReady ? "status-ready" : "status-pending"}`}>
          {isReady ? "READY" : "LAMBDA PROCESSING"}
        </span>
      </div>

      <div className="photo-body">
        <div className="photo-title-row">
          <h3 title={photo.filename}>{photo.filename}</h3>
          <span className="album-tag">{photo.album}</span>
        </div>

        {photo.caption && <p className="photo-caption">{photo.caption}</p>}

        <div className="photo-meta">
          <span>{formatBytes(photo.file_size_bytes)}</span>
          {photo.width && photo.height && (
            <span>
              {photo.width}&times;{photo.height} {photo.format}
            </span>
          )}
          {photo.processing_ms !== null && (
            <span title="AWS Lambda processing duration">
              <Clock size={12} /> {photo.processing_ms}ms
            </span>
          )}
        </div>

        <div className="photo-actions">
          <button className="btn btn-ghost btn-sm" onClick={() => onSelect(photo)}>
            <Expand size={14} />
            Inspect
          </button>
          <button
            className="btn btn-danger-ghost btn-sm"
            onClick={() => onDelete(photo)}
            title="Delete from AWS S3 and GCP Firestore"
          >
            <Trash2 size={14} />
            Delete
          </button>
        </div>
      </div>
    </article>
  );
}
