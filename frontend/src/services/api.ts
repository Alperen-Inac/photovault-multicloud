export interface UserProfile {
  user_id: string;
  name: string;
  email: string;
  tenant_id: string;
}

export interface PhotoRecord {
  photo_id: string;
  user_id: string;
  filename: string;
  content_type: string;
  caption: string;
  album: string;
  status: "PENDING_UPLOAD" | "READY" | "FAILED";
  object_key: string;
  thumbnail_key: string | null;
  original_url: string | null;
  thumbnail_url: string | null;
  file_size_bytes: number;
  width: number | null;
  height: number | null;
  format: string | null;
  dominant_color: string | null;
  sha256: string | null;
  camera_model: string | null;
  processing_ms: number | null;
  created_at: string;
  processed_at: string | null;
}

export interface PhotoListResponse {
  photos: PhotoRecord[];
  total_count: number;
  ready_count: number;
  total_bytes: number;
  albums: string[];
}

export interface UploadUrlResponse {
  photo_id: string;
  upload_url: string;
  object_key: string;
  expires_in_seconds: number;
}

export interface HealthInfo {
  status: string;
  api_cloud: string;
  database: string;
  storage_cloud: string;
  event_processor: string;
  auth: string;
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");

async function apiFetch<T>(
  path: string,
  accessToken: string | null,
  options: RequestInit = {}
): Promise<T> {
  const headers = new Headers(options.headers);
  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const errBody = (await resp.json()) as { detail?: string };
      if (errBody.detail) detail = errBody.detail;
    } catch {
      // ignore non-JSON errors
    }
    throw new Error(detail);
  }

  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const photoApi = {
  getBaseUrl(): string {
    return API_BASE;
  },

  health(): Promise<HealthInfo> {
    return apiFetch<HealthInfo>("/health", null);
  },

  getMe(token: string): Promise<UserProfile> {
    return apiFetch<UserProfile>("/api/me", token);
  },

  listPhotos(token: string, album?: string): Promise<PhotoListResponse> {
    const query = album && album !== "All" ? `?album=${encodeURIComponent(album)}` : "";
    return apiFetch<PhotoListResponse>(`/api/photos${query}`, token);
  },

  requestUploadUrl(
    token: string,
    payload: {
      filename: string;
      content_type: string;
      file_size_bytes: number;
      caption: string;
      album: string;
    }
  ): Promise<UploadUrlResponse> {
    return apiFetch<UploadUrlResponse>("/api/photos/upload-url", token, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async uploadFileToS3(uploadUrl: string, file: File): Promise<void> {
    const resp = await fetch(uploadUrl, {
      method: "PUT",
      headers: {
        "Content-Type": file.type,
      },
      body: file,
    });
    if (!resp.ok) {
      throw new Error(`Private S3 upload failed with HTTP ${resp.status}`);
    }
  },

  deletePhoto(token: string, photoId: string): Promise<void> {
    return apiFetch<void>(`/api/photos/${encodeURIComponent(photoId)}`, token, {
      method: "DELETE",
    });
  },
};
