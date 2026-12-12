import { useMemo, useState, type FormEvent } from "react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { Badge, Empty, ErrorNote, Panel, ShortId } from "../components/ui";
import { useAsync } from "../useAsync";

export function Multiverse() {
  const { can } = useAuth();
  const worlds = useAsync(() => api.listWorlds());
  const portals = useAsync(() => api.listPortals());
  const names = useMemo(() => new Map(worlds.data?.map((w) => [w.id, w.name]) ?? []), [worlds.data]);

  const [source, setSource] = useState("");
  const [target, setTarget] = useState("");
  const [bidirectional, setBidirectional] = useState(true);
  const [formError, setFormError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function registerPortal(e: FormEvent) {
    e.preventDefault();
    setFormError(undefined);
    if (!source || !target) return setFormError("Choose two worlds.");
    if (source === target) return setFormError("A portal must connect two different worlds.");
    setBusy(true);
    try {
      await api.createPortal({ source_world_id: source, target_world_id: target, bidirectional });
      setSource("");
      setTarget("");
      portals.reload();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid">
      <Panel title="Registered worlds" className="span-2" actions={<button className="btn ghost" onClick={worlds.reload}>Refresh</button>}>
        <ErrorNote error={worlds.error} />
        {worlds.data?.length === 0 && <Empty>No worlds yet. Create one in the World Builder.</Empty>}
        {!!worlds.data?.length && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Slug</th>
                  <th>Status</th>
                  <th>Version</th>
                  <th>ID</th>
                </tr>
              </thead>
              <tbody>
                {worlds.data.map((w) => (
                  <tr key={w.id}>
                    <td>
                      {w.name} {w.is_dev_fixture && <Badge tone="warn">Dev fixture</Badge>}
                    </td>
                    <td>
                      <code>{w.slug}</code>
                    </td>
                    <td>
                      <Badge tone={w.status === "active" ? "ok" : "neutral"}>{w.status}</Badge>
                    </td>
                    <td>{w.version}</td>
                    <td>
                      <ShortId id={w.id} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="Portal connections">
        <ErrorNote error={portals.error} />
        {portals.data?.length === 0 && <Empty>No portal connections registered.</Empty>}
        <ul className="portal-list">
          {portals.data?.map((p) => (
            <li key={p.id}>
              <span>{names.get(p.source_world_id) ?? <ShortId id={p.source_world_id} />}</span>
              <span className="portal-arrow" aria-label={p.bidirectional ? "bidirectional" : "one-way"}>
                {p.bidirectional ? "⇄" : "→"}
              </span>
              <span>{names.get(p.target_world_id) ?? <ShortId id={p.target_world_id} />}</span>
              <Badge tone={p.status === "active" ? "ok" : "neutral"}>{p.status}</Badge>
            </li>
          ))}
        </ul>
        <p className="hint">Portals are registry records. Travel between 3D worlds arrives with the Portal Gun (Phase 18).</p>
      </Panel>

      {can("portals:write") && (
        <Panel title="Register portal">
          <form className="form" onSubmit={registerPortal}>
            <label>
              Source world
              <select value={source} onChange={(e) => setSource(e.target.value)} required>
                <option value="">Select…</option>
                {worlds.data?.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Target world
              <select value={target} onChange={(e) => setTarget(e.target.value)} required>
                <option value="">Select…</option>
                {worlds.data?.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="check">
              <input type="checkbox" checked={bidirectional} onChange={(e) => setBidirectional(e.target.checked)} />
              Bidirectional
            </label>
            {formError && (
              <p className="error-note" role="alert">
                {formError}
              </p>
            )}
            <button className="btn primary" disabled={busy || (worlds.data?.length ?? 0) < 2}>
              Register portal
            </button>
          </form>
        </Panel>
      )}
    </div>
  );
}
