import { ChangeEvent, DragEvent, FormEvent, useRef, useState } from "react";
import { ImagePlus, Loader2, UploadCloud } from "lucide-react";

interface UploadPanelProps {
  onUpload: (file: File, caption: string, album: string) => Promise<void>;
  disabled: boolean;
}

const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp"];
const MAX_BYTES = 15 * 1024 * 1024;

export function UploadPanel({ onUpload, disabled }: UploadPanelProps) {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [caption, setCaption] = useState("");
  const [album, setAlbum] = useState("General");
  const [dragActive, setDragActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const pickFile = (file: File | undefined) => {
    setError(null);
    if (!file) return;
    if (!ACCEPTED_TYPES.includes(file.type)) {
      setError("Please select a JPEG, PNG, or WebP image.");
      return;
    }
    if (file.size > MAX_BYTES) {
      setError("Maximum file size is 15 MB.");
      return;
    }
    setSelectedFile(file);
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragActive(false);
    pickFile(e.dataTransfer.files?.[0]);
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    pickFile(e.target.files?.[0]);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedFile) return;

    setUploading(true);
    setError(null);
    try {
      await onUpload(selectedFile, caption, album.trim() || "General");
      setSelectedFile(null);
      setCaption("");
      if (inputRef.current) inputRef.current.value = "";
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploading(false);
    }
  };

  return (
    <form className="card upload-card" onSubmit={handleSubmit}>
      <div className="card-header">
        <div>
          <h2>Upload to Private AWS S3 Vault</h2>
          <p className="muted">
            GCP Cloud Run issues a presigned PUT URL &rarr; Private AWS S3 receives the file &rarr;
            S3 Event triggers AWS Lambda to generate a thumbnail &amp; update GCP Firestore.
          </p>
        </div>
      </div>

      <div
        className={`dropzone ${dragActive ? "dropzone-active" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragActive(true);
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={handleDrop}
        onClick={() => inputRef.current?.click()}
      >
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPTED_TYPES.join(",")}
          onChange={handleFileChange}
          hidden
        />
        <ImagePlus size={28} className="dropzone-icon" />
        {selectedFile ? (
          <div>
            <strong>{selectedFile.name}</strong>
            <span className="muted"> ({(selectedFile.size / 1024).toFixed(1)} KB)</span>
          </div>
        ) : (
          <div>
            <strong>Click to choose a photo</strong> or drag &amp; drop here
            <div className="muted small">JPEG, PNG, WebP &bull; up to 15 MB</div>
          </div>
        )}
      </div>

      <div className="upload-fields">
        <label className="field">
          <span>Album</span>
          <input
            type="text"
            value={album}
            onChange={(e) => setAlbum(e.target.value)}
            placeholder="General, Travel, Campus..."
            maxLength={60}
            disabled={uploading || disabled}
          />
        </label>

        <label className="field field-wide">
          <span>Caption</span>
          <input
            type="text"
            value={caption}
            onChange={(e) => setCaption(e.target.value)}
            placeholder="Optional description saved in Google Cloud Firestore"
            maxLength={300}
            disabled={uploading || disabled}
          />
        </label>

        <button
          type="submit"
          className="btn btn-primary upload-btn"
          disabled={!selectedFile || uploading || disabled}
        >
          {uploading ? (
            <>
              <Loader2 size={16} className="spin" />
              Uploading...
            </>
          ) : (
            <>
              <UploadCloud size={16} />
              Upload Photo
            </>
          )}
        </button>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
    </form>
  );
}
