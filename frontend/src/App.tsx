import { useCallback, useEffect, useRef, useState } from "react";
import { InteractionRequiredAuthError } from "@azure/msal-browser";
import { useIsAuthenticated, useMsal } from "@azure/msal-react";
import { Images, RefreshCw, ShieldAlert } from "lucide-react";

import { ArchitectureFooter } from "./components/ArchitectureFooter";
import { Header } from "./components/Header";
import { PhotoCard } from "./components/PhotoCard";
import { PhotoModal } from "./components/PhotoModal";
import { UploadPanel } from "./components/UploadPanel";
import { apiTokenRequest, isEntraConfigured, loginRequest } from "./config/authConfig";
import { AnalyticsEventLogEntry, onAnalyticsEvent, trackEvent } from "./services/analytics";
import { HealthInfo, photoApi, PhotoListResponse, PhotoRecord, UserProfile } from "./services/api";

export function App() {
  const { instance, accounts } = useMsal();
  const isAuthenticated = useIsAuthenticated();

  const [user, setUser] = useState<UserProfile | null>(null);
  const [gallery, setGallery] = useState<PhotoListResponse | null>(null);
  const [selectedAlbum, setSelectedAlbum] = useState<string>("All");
  const [selectedPhoto, setSelectedPhoto] = useState<PhotoRecord | null>(null);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [events, setEvents] = useState<AnalyticsEventLogEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [authBusy, setAuthBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const prevReadyIdsRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    return onAnalyticsEvent((entry) => {
      setEvents((prev) => [entry, ...prev].slice(0, 12));
    });
  }, []);

  useEffect(() => {
    photoApi
      .health()
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  const acquireAccessToken = useCallback(async (): Promise<string> => {
    const account = accounts[0];
    if (!account) {
      throw new Error("No Microsoft Entra ID account signed in.");
    }
    try {
      const res = await instance.acquireTokenSilent({ ...apiTokenRequest, account });
      return res.accessToken;
    } catch (err) {
      if (err instanceof InteractionRequiredAuthError) {
        const res = await instance.acquireTokenPopup({ ...apiTokenRequest, account });
        return res.accessToken;
      }
      throw err;
    }
  }, [accounts, instance]);

  const loadPhotos = useCallback(
    async (albumFilter = selectedAlbum) => {
      if (!isAuthenticated) return;
      setLoading(true);
      setError(null);
      try {
        const token = await acquireAccessToken();
        const [profile, data] = await Promise.all([
          photoApi.getMe(token),
          photoApi.listPhotos(token, albumFilter),
        ]);
        setUser(profile);
        setGallery(data);

        // Emit GA4 event when a previously pending photo finishes processing on AWS Lambda
        for (const p of data.photos) {
          if (p.status === "READY" && !prevReadyIdsRef.current.has(p.photo_id)) {
            if (prevReadyIdsRef.current.size > 0) {
              trackEvent("photo_processed", {
                format: p.format || "JPEG",
                width: p.width || 0,
                height: p.height || 0,
              });
            }
            prevReadyIdsRef.current.add(p.photo_id);
          }
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load gallery from GCP Cloud Run.");
      } finally {
        setLoading(false);
      }
    },
    [acquireAccessToken, isAuthenticated, selectedAlbum]
  );

  useEffect(() => {
    if (isAuthenticated) {
      loadPhotos(selectedAlbum);
    } else {
      setUser(null);
      setGallery(null);
      prevReadyIdsRef.current.clear();
    }
  }, [isAuthenticated, selectedAlbum, loadPhotos]);

  // Auto-poll every 3 seconds while any photo is being processed by AWS Lambda
  useEffect(() => {
    const hasPending = gallery?.photos.some((p) => p.status === "PENDING_UPLOAD");
    if (!isAuthenticated || !hasPending) return;

    const timer = window.setInterval(() => {
      loadPhotos(selectedAlbum);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [gallery, isAuthenticated, selectedAlbum, loadPhotos]);

  const handleLogin = async () => {
    setAuthBusy(true);
    setError(null);
    try {
      await instance.loginPopup(loginRequest);
      trackEvent("sign_in_entra", { method: "microsoft_entra_id" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Microsoft Entra ID sign-in failed.");
    } finally {
      setAuthBusy(false);
    }
  };

  const handleLogout = async () => {
    setAuthBusy(true);
    try {
      await instance.logoutPopup();
    } finally {
      setAuthBusy(false);
    }
  };

  const handleUpload = async (file: File, caption: string, album: string) => {
    const token = await acquireAccessToken();
    const { upload_url } = await photoApi.requestUploadUrl(token, {
      filename: file.name,
      content_type: file.type,
      file_size_bytes: file.size,
      caption,
      album,
    });

    await photoApi.uploadFileToS3(upload_url, file);

    trackEvent("upload_photo", {
      file_type: file.type,
      file_size_kb: Math.round(file.size / 1024),
      album,
    });

    await loadPhotos(selectedAlbum);
  };

  const handleDelete = async (photo: PhotoRecord) => {
    if (!window.confirm(`Delete "${photo.filename}" from AWS S3 and Google Cloud Firestore?`)) {
      return;
    }
    try {
      const token = await acquireAccessToken();
      await photoApi.deletePhoto(token, photo.photo_id);
      trackEvent("delete_photo", { album: photo.album });
      if (selectedPhoto?.photo_id === photo.photo_id) {
        setSelectedPhoto(null);
      }
      await loadPhotos(selectedAlbum);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete photo.");
    }
  };

  const handleSelectPhoto = (photo: PhotoRecord) => {
    setSelectedPhoto(photo);
    trackEvent("view_photo", { album: photo.album, status: photo.status });
  };

  const albumChoices = ["All", ...(gallery?.albums || [])];

  return (
    <div className="app-shell">
      <Header user={user} onLogin={handleLogin} onLogout={handleLogout} authBusy={authBusy} />

      <main className="container">
        {!isEntraConfigured && (
          <div className="alert alert-warn">
            <ShieldAlert size={18} />
            <span>
              Microsoft Entra ID is not configured yet. Set <code>VITE_ENTRA_CLIENT_ID</code> and{" "}
              <code>VITE_ENTRA_TENANT_ID</code> in your environment before deploying.
            </span>
          </div>
        )}

        {error && <div className="alert alert-error">{error}</div>}

        {!isAuthenticated ? (
          <section className="hero card">
            <span className="hero-badge">Multi-Cloud Architecture Demo</span>
            <h2>Your Private Multi-Cloud Photo Vault</h2>
            <p className="muted">
              Sign in with <strong>Microsoft Entra ID</strong> to upload photos into a private{" "}
              <strong>AWS S3</strong> bucket. Uploads automatically trigger an{" "}
              <strong>AWS Lambda</strong> thumbnail &amp; EXIF pipeline that sends an HMAC-signed
              callback to our <strong>Google Cloud Run</strong> API and stores metadata in{" "}
              <strong>Google Cloud Firestore</strong>.
            </p>
            <button className="btn btn-primary btn-lg" onClick={handleLogin} disabled={authBusy}>
              Sign in with Microsoft Entra ID
            </button>
          </section>
        ) : (
          <>
            <UploadPanel onUpload={handleUpload} disabled={loading} />

            <section className="gallery-toolbar">
              <div className="album-pills">
                {albumChoices.map((alb) => (
                  <button
                    key={alb}
                    className={`pill-btn ${selectedAlbum === alb ? "active" : ""}`}
                    onClick={() => setSelectedAlbum(alb)}
                  >
                    {alb}
                  </button>
                ))}
              </div>

              <div className="toolbar-right">
                {gallery && (
                  <span className="muted small">
                    {gallery.ready_count}/{gallery.total_count} processed &bull;{" "}
                    {(gallery.total_bytes / (1024 * 1024)).toFixed(2)} MB
                  </span>
                )}
                <button
                  className="btn btn-ghost btn-sm"
                  onClick={() => loadPhotos(selectedAlbum)}
                  disabled={loading}
                >
                  <RefreshCw size={14} className={loading ? "spin" : ""} />
                  Refresh
                </button>
              </div>
            </section>

            {gallery && gallery.photos.length > 0 ? (
              <section className="photo-grid">
                {gallery.photos.map((photo) => (
                  <PhotoCard
                    key={photo.photo_id}
                    photo={photo}
                    onSelect={handleSelectPhoto}
                    onDelete={handleDelete}
                  />
                ))}
              </section>
            ) : (
              <section className="empty-state card">
                <Images size={36} className="muted" />
                <h3>No photos in this album yet</h3>
                <p className="muted">
                  Upload your first photo above to watch AWS S3, AWS Lambda, GCP Cloud Run, and
                  Firestore work together in real time.
                </p>
              </section>
            )}
          </>
        )}

        <ArchitectureFooter health={health} events={events} />
      </main>

      <PhotoModal photo={selectedPhoto} onClose={() => setSelectedPhoto(null)} />
    </div>
  );
}
export default App;
