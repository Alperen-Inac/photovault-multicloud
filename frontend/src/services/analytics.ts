/**
 * Google Analytics 4 (GA4) integration with typed custom events.
 * Dynamically loads gtag.js using VITE_GA4_MEASUREMENT_ID so no ID is hardcoded.
 */

export interface AnalyticsEventLogEntry {
  id: string;
  eventName: string;
  params: Record<string, string | number | boolean>;
  timestamp: string;
  sentToGa4: boolean;
}

declare global {
  interface Window {
    dataLayer: unknown[];
    gtag?: (...args: unknown[]) => void;
  }
}

const listeners = new Set<(entry: AnalyticsEventLogEntry) => void>();
let initialized = false;
let activeMeasurementId = "";

export function initAnalytics(): string {
  const measurementId = (import.meta.env.VITE_GA4_MEASUREMENT_ID || "").trim();
  activeMeasurementId = measurementId;

  if (initialized || !measurementId || measurementId === "G-XXXXXXXXXX") {
    return measurementId;
  }

  window.dataLayer = window.dataLayer || [];
  // IMPORTANT: gtag.js requires the native JS `arguments` object in dataLayer (NOT a rest Array).
  window.gtag = function gtag() {
    // eslint-disable-next-line prefer-rest-params
    window.dataLayer.push(arguments);
  };

  const script = document.createElement("script");
  script.async = true;
  script.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(measurementId)}`;
  document.head.appendChild(script);

  window.gtag("js", new Date());
  window.gtag("config", measurementId, {
    send_page_view: true,
    debug_mode: true,
  });

  initialized = true;
  return measurementId;
}

export function getMeasurementId(): string {
  return activeMeasurementId;
}

export function onAnalyticsEvent(
  listener: (entry: AnalyticsEventLogEntry) => void
): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function trackEvent(
  eventName: "upload_photo" | "photo_processed" | "delete_photo" | "sign_in_entra" | "view_photo",
  params: Record<string, string | number | boolean> = {}
): void {
  const sentToGa4 = Boolean(initialized && typeof window.gtag === "function");
  if (sentToGa4 && window.gtag) {
    window.gtag("event", eventName, params);
  }

  const entry: AnalyticsEventLogEntry = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    eventName,
    params,
    timestamp: new Date().toLocaleTimeString(),
    sentToGa4,
  };
  listeners.forEach((cb) => cb(entry));
}
