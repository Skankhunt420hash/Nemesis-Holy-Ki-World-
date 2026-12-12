import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { Badge, ErrorNote, Panel } from "../components/ui";
import { useAsync } from "../useAsync";

const Flag = ({ on }: { on: boolean }) => <Badge tone={on ? "warn" : "ok"}>{on ? "Enabled" : "Disabled"}</Badge>;

export function Settings() {
  const { user, permissions, logout } = useAuth();
  const settings = useAsync(() => api.settings());
  return (
    <div className="grid">
      <Panel title="Session" actions={<button className="btn ghost" onClick={() => void logout()}>Sign out</button>}>
        <dl className="meta">
          <dt>User</dt>
          <dd>{user?.username}</dd>
          <dt>Role</dt>
          <dd>{user?.role}</dd>
          <dt>Permissions</dt>
          <dd className="perm-list">
            {permissions.map((p) => (
              <code key={p}>{p}</code>
            ))}
          </dd>
        </dl>
      </Panel>
      <Panel title="Safety configuration">
        <ErrorNote error={settings.error} />
        {settings.data && (
          <dl className="meta">
            <dt>Environment</dt>
            <dd>{settings.data.environment}</dd>
            <dt>External execution</dt>
            <dd>
              <Flag on={settings.data.external_execution_enabled} />
            </dd>
            <dt>Paid AI services</dt>
            <dd>
              <Flag on={settings.data.paid_services_enabled} />
            </dd>
            <dt>Agent runtime</dt>
            <dd>{settings.data.agent_runtime_available ? "Available" : "Not implemented (Phase 02+)"}</dd>
            <dt>Real-time transport</dt>
            <dd>{settings.data.realtime_transport_available ? "Available" : "Polling only"}</dd>
            <dt>World limit</dt>
            <dd>{settings.data.max_worlds.toLocaleString()}</dd>
            <dt>Session lifetime</dt>
            <dd>{settings.data.session_ttl_minutes} min</dd>
          </dl>
        )}
      </Panel>
    </div>
  );
}
