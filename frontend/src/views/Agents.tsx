import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { AgentState } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Empty, ErrorNote, Panel, ShortId } from "../components/ui";
import { useAsync } from "../useAsync";

// Administrative transitions a human may perform (mirrors the backend rules).
const ADMIN_TRANSITIONS: Partial<Record<AgentState, AgentState[]>> = {
  created: ["idle", "archived"],
  idle: ["paused", "archived"],
  paused: ["idle", "archived"],
  failed: ["idle", "archived"],
  completed: ["idle", "archived"],
  waiting_for_approval: ["idle", "paused"],
  queued: ["idle", "paused"],
  thinking: ["paused"],
  executing: ["paused"],
};

export function Agents() {
  const { can } = useAuth();
  const agents = useAsync(() => api.listAgents());
  const [name, setName] = useState("");
  const [species, setSpecies] = useState("humanoid");
  const [error, setError] = useState<string>();

  async function create(e: FormEvent) {
    e.preventDefault();
    setError(undefined);
    try {
      await api.createAgent({ name, species: species.toLowerCase() });
      setName("");
      agents.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    }
  }

  async function transition(id: string, to: AgentState) {
    setError(undefined);
    try {
      await api.transitionAgent(id, to, "operator action");
      agents.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    }
  }

  return (
    <div className="grid">
      <Panel title="Agent records" className="span-2">
        <p className="hint">
          These are persistent agent records with a validated lifecycle. The autonomous runtime (reasoning, tools, memory) is not
          implemented yet — no agent performs work in this phase.
        </p>
        <ErrorNote error={agents.error} />
        {error && (
          <p className="error-note" role="alert">
            {error}
          </p>
        )}
        {agents.data?.length === 0 && <Empty>No agents yet.</Empty>}
        {!!agents.data?.length && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Species</th>
                  <th>State</th>
                  <th>ID</th>
                  {can("agents:lifecycle") && <th>Actions</th>}
                </tr>
              </thead>
              <tbody>
                {agents.data.map((a) => (
                  <tr key={a.id}>
                    <td>{a.name}</td>
                    <td>{a.species}</td>
                    <td>
                      <Badge tone={a.lifecycle_state === "archived" ? "neutral" : "violet"}>{a.lifecycle_state}</Badge>
                    </td>
                    <td>
                      <ShortId id={a.id} />
                    </td>
                    {can("agents:lifecycle") && (
                      <td className="row-actions">
                        {(ADMIN_TRANSITIONS[a.lifecycle_state] ?? []).map((t) => (
                          <button key={t} className="btn ghost small" onClick={() => transition(a.id, t)}>
                            → {t}
                          </button>
                        ))}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      {can("agents:write") && (
        <Panel title="Create agent record">
          <form className="form" onSubmit={create}>
            <label>
              Name
              <input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} required />
            </label>
            <label>
              Species <span className="hint">(appearance only — capabilities are identical)</span>
              <input value={species} pattern="[a-zA-Z0-9_\-]+" maxLength={64} onChange={(e) => setSpecies(e.target.value)} required />
            </label>
            <button className="btn primary">Create record</button>
          </form>
        </Panel>
      )}
    </div>
  );
}
