import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { Badge, Empty, ErrorNote, Panel } from "../components/ui";
import { useAsync } from "../useAsync";
import { LoginPanel } from "./Login";

function Stat({ label, value, tone }: { label: string; value: string; tone?: "ok" | "warn" | "bad" | "violet" }) {
  return (
    <div className={`stat ${tone ?? ""}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
    </div>
  );
}

function EventFeed() {
  const events = useAsync(() => api.events(15));
  const worlds = useAsync(() => api.listWorlds());
  return (
    <>
      <Panel title="Registry">
        <div className="stats">
          <Stat label="World records" value={worlds.data ? String(worlds.data.length) : "…"} tone="violet" />
        </div>
        <ErrorNote error={worlds.error} />
      </Panel>
      <Panel
        title="Recorded system events"
        actions={
          <button className="btn ghost" onClick={events.reload}>
            Refresh
          </button>
        }
      >
        <ErrorNote error={events.error} />
        {events.data && events.data.items.length === 0 && <Empty>No events recorded yet.</Empty>}
        <ul className="event-list">
          {events.data?.items.map((e) => (
            <li key={e.id} className={`event sev-${e.severity}`}>
              <span className="event-type">{e.event_type}</span>
              <span className="event-time">{new Date(e.created_at).toLocaleString()}</span>
            </li>
          ))}
        </ul>
      </Panel>
    </>
  );
}

export function CommandCenter() {
  const { user } = useAuth();
  const health = useAsync(() => api.health());
  const ready = useAsync(() => api.ready());
  const version = useAsync(() => api.version());

  const connected = !!health.data && !health.error;
  const isReady = ready.data?.status === "ready";

  return (
    <div className="grid">
      <Panel
        title="System status"
        actions={
          <button
            className="btn ghost"
            onClick={() => {
              health.reload();
              ready.reload();
              version.reload();
            }}
          >
            Re-check
          </button>
        }
        className="span-2"
      >
        <div className="stats">
          <Stat
            label="Backend connection"
            value={health.loading ? "Checking…" : connected ? "Connected" : "Unreachable"}
            tone={health.loading ? undefined : connected ? "ok" : "bad"}
          />
          <Stat
            label="Readiness"
            value={ready.loading ? "Checking…" : isReady ? "Ready" : "Not ready"}
            tone={ready.loading ? undefined : isReady ? "ok" : "warn"}
          />
          <Stat
            label="Database"
            value={ready.data ? (ready.data.checks.database?.ok ? "Operational" : "Unavailable") : "—"}
            tone={ready.data?.checks.database?.ok ? "ok" : undefined}
          />
          <Stat
            label="Schema revision"
            value={ready.data?.checks.migrations?.revision ?? "—"}
            tone={ready.data?.checks.migrations?.ok ? "ok" : undefined}
          />
          <Stat label="Version" value={version.data ? `v${version.data.version}` : "—"} tone="violet" />
          <Stat label="Phase" value={version.data ? `${version.data.phase} · ${version.data.phase_name}` : "—"} />
        </div>
        <ErrorNote error={health.error} />
      </Panel>

      <Panel title="Honest status" className="span-2">
        <ul className="truth-list">
          <li>
            <Badge tone="ok">Live</Badge> World records, portal registry, agent records & lifecycle, authentication, audit and events.
          </li>
          <li>
            <Badge tone="neutral">Not yet</Badge> No autonomous agent runtime, LLM calls, tool execution, companies, revenue or 3D
            worlds exist yet. Nothing on this screen is simulated activity.
          </li>
        </ul>
      </Panel>

      {user ? <EventFeed /> : <LoginPanel />}
    </div>
  );
}
