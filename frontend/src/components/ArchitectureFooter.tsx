import { Activity, Database, HardDrive, Server } from "lucide-react";
import { AnalyticsEventLogEntry, getMeasurementId } from "../services/analytics";
import { HealthInfo, photoApi } from "../services/api";

interface ArchitectureFooterProps {
  health: HealthInfo | null;
  events: AnalyticsEventLogEntry[];
}

export function ArchitectureFooter({ health, events }: ArchitectureFooterProps) {
  const gaId = getMeasurementId();

  return (
    <section className="telemetry-panel card">
      <div className="telemetry-grid">
        <div className="telemetry-item">
          <Server size={16} />
          <div>
            <span className="meta-label">Backend API</span>
            <strong>{health ? health.api_cloud : "Connecting..."}</strong>
            <span className="muted tiny">{photoApi.getBaseUrl()}</span>
          </div>
        </div>

        <div className="telemetry-item">
          <Database size={16} />
          <div>
            <span className="meta-label">Database</span>
            <strong>{health ? health.database : "gcp-firestore"}</strong>
            <span className="muted tiny">Metadata &amp; album index</span>
          </div>
        </div>

        <div className="telemetry-item">
          <HardDrive size={16} />
          <div>
            <span className="meta-label">Private Storage + Event Function</span>
            <strong>AWS S3 &rarr; AWS Lambda</strong>
            <span className="muted tiny">Presigned URLs + S3 ObjectCreated trigger</span>
          </div>
        </div>

        <div className="telemetry-item">
          <Activity size={16} />
          <div>
            <span className="meta-label">Google Analytics 4</span>
            <strong>{gaId && gaId !== "G-XXXXXXXXXX" ? gaId : "Not configured"}</strong>
            <span className="muted tiny">{events.length} custom event(s) fired this session</span>
          </div>
        </div>
      </div>

      {events.length > 0 && (
        <div className="event-log">
          <span className="meta-label">Recent GA4 Custom Events</span>
          <ul>
            {events.slice(0, 5).map((ev) => (
              <li key={ev.id}>
                <span className="event-time">{ev.timestamp}</span>
                <code>gtag(&apos;event&apos;, &apos;{ev.eventName}&apos;)</code>
                <span className="muted tiny">{JSON.stringify(ev.params)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
