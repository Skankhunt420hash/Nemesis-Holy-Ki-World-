/** Agent profile tabs added in Phase 03: capabilities & autonomy, workspaces, executions, skills, research/artifacts, models. */
import { useState } from "react";
import type { Agent } from "../api/types";
import { bytes, engine, type Json, type Workspace } from "../api/engine";
import { useAuth } from "../auth/AuthContext";
import { ActionError, KeyValues, useAction } from "../components/agent";
import { Badge, Empty, ErrorNote, Panel, ShortId } from "../components/ui";
import { useAsync } from "../useAsync";
import { NeuralArchitect, ResearchReactor, UniversalArchive } from "./CapabilityLab";

const STATUS_TONE: Record<string, "ok" | "warn" | "bad" | "violet" | "neutral"> = {
  usable: "ok", requires_authorization: "violet", not_permitted: "neutral", unavailable: "warn", suspended: "bad",
  succeeded: "ok", failed: "bad", denied: "bad", timeout: "bad", cancelled: "warn", running: "violet", pending: "warn",
  approved: "ok", rejected: "bad", executed: "ok",
};
const T = ({ s }: { s: string }) => <Badge tone={STATUS_TONE[s] ?? "neutral"}>{s.replace(/_/g, " ")}</Badge>;

export function AgentCapabilities({ agent }: { agent: Agent }) {
  const { can } = useAuth();
  const status = useAsync(() => engine.agentStatus(agent.id), [agent.id]);
  const policy = useAsync(() => engine.agentPolicy(agent.id), [agent.id]);
  const policies = useAsync(() => engine.policies());
  const auths = useAsync(() => engine.authorizations("", agent.id), [agent.id]);
  const act = useAction();
  const [filter, setFilter] = useState("");
  const [run, setRun] = useState({ capability: "", args: "{}" });
  const [note, setNote] = useState("");
  const rows = (status.data ?? []).filter((c) => !filter || c.status === filter);
  const counts = (status.data ?? []).reduce<Record<string, number>>((m, c) => ({ ...m, [c.status]: (m[c.status] ?? 0) + 1 }), {});
  return (
    <div className="grid">
      <Panel title="Autonomy policy">
        <ErrorNote error={policy.error} />
        <p className="hint">The policy decides which capability permissions the agent may use on its own. Restricted actions (external
          execution, spending, outreach…) always need your authorization; agents cannot change their own policy.</p>
        <KeyValues items={[
          ["Policy", policy.data?.policy ? `${policy.data.policy.name} (${policy.data.policy.profile})` : "none — agent may not use capabilities"],
          ["Allowed permissions", policy.data?.policy?.allowed_permissions.join(", ") || "—"],
          ["Auto-activated goal categories", policy.data?.policy?.auto_activate_goal_categories.join(", ") || "—"],
          ["Daily limits", policy.data?.policy ? `${policy.data.policy.max_executions_per_day} executions · ${policy.data.policy.max_research_runs_per_day} research runs · ${policy.data.policy.max_sandbox_seconds_per_day}s sandbox` : "—"],
        ]} />
        {can("policies:write") && (
          <label>Assign policy{" "}
            <select aria-label="autonomy policy" value={policy.data?.policy?.id ?? ""} disabled={act.busy}
              onChange={(e) => act.run(() => engine.assignPolicy(agent.id, e.target.value || null), () => { policy.reload(); status.reload(); })}>
              <option value="">none</option>
              {(policies.data?.policies ?? []).map((p) => <option key={p.id} value={p.id}>{p.name} ({p.profile})</option>)}
            </select>
          </label>
        )}
        <ActionError error={act.error} />
      </Panel>
      <Panel title="Authorization requests">
        <ErrorNote error={auths.error} />
        {!auths.data?.length && <Empty>No authorization requests from this agent.</Empty>}
        <ul className="truth-list">
          {(auths.data ?? []).map((r) => (
            <li key={r.id}>
              <T s={r.status} /> <code>{r.capability_key}</code> <span className="hint">({r.restricted_scope}) {r.reason}</span>
              <details><summary>arguments</summary><pre className="code-block">{JSON.stringify(r.arguments, null, 2)}</pre></details>
              {r.status === "pending" && can("authorizations:decide") && (
                <div className="row-actions">
                  <button className="btn small primary" disabled={act.busy} onClick={() => act.run(async () => {
                    const d = await engine.decide(r.id, true, "approved in agent profile");
                    setNote(d.job_id ? `Approved — execution queued as job ${d.job_id.slice(0, 8)}.` : "Approved.");
                  }, auths.reload)}>Approve & execute once</button>
                  <button className="btn small danger" disabled={act.busy} onClick={() => act.run(() => engine.decide(r.id, false, "rejected in agent profile"), auths.reload)}>Reject</button>
                </div>
              )}
              {r.decision_note && <span className="hint"> — {r.decision_note}</span>}
            </li>
          ))}
        </ul>
        {note && <p className="hint">{note}</p>}
      </Panel>
      <Panel title="Capability status" className="span-2">
        <ErrorNote error={status.error} />
        <div className="row-actions">
          <button className={`btn small ${filter === "" ? "primary" : "ghost"}`} onClick={() => setFilter("")}>all ({status.data?.length ?? 0})</button>
          {Object.entries(counts).map(([k, n]) => (
            <button key={k} className={`btn small ${filter === k ? "primary" : "ghost"}`} onClick={() => setFilter(k)}>{k.replace(/_/g, " ")} ({n})</button>
          ))}
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Capability</th><th>Category</th><th>Status</th><th>Detail</th><th>Risk</th></tr></thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.id}><td><code>{c.id}</code></td><td>{c.category}</td><td><T s={c.status} /></td><td className="hint">{c.detail}</td><td>{c.risk_level}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        {can("capabilities:run") && (
          <div className="form inline">
            <label>Run capability for this agent (worker job, as owner)
              <select aria-label="capability to run" value={run.capability} onChange={(e) => setRun({ ...run, capability: e.target.value })}>
                <option value="">—</option>
                {(status.data ?? []).filter((c) => c.status !== "unavailable" && c.status !== "suspended").map((c) => <option key={c.id}>{c.id}</option>)}
              </select></label>
            <label>Arguments (JSON)<input value={run.args} onChange={(e) => setRun({ ...run, args: e.target.value })} /></label>
            <button className="btn" disabled={act.busy || !run.capability} onClick={() => act.run(async () => {
              let args: Json;
              try { args = JSON.parse(run.args) as Json; } catch { throw new Error("Arguments are not valid JSON"); }
              const r = await engine.startRun(agent.id, run.capability, args);
              setNote(`Queued as job ${r.job_id.slice(0, 8)} — see the Executions tab once a worker runs it.`);
            })}>Queue run</button>
          </div>
        )}
      </Panel>
    </div>
  );
}

export function AgentExecutions({ agent }: { agent: Agent }) {
  const { can } = useAuth();
  const [status, setStatus] = useState("");
  const list = useAsync(() => engine.executions({ agent_id: agent.id, status }), [agent.id, status]);
  const act = useAction();
  const [open, setOpen] = useState("");
  return (
    <Panel title="Capability executions" className="span-2" actions={<button className="btn small ghost" onClick={list.reload}>Refresh</button>}>
      <label>Status <select value={status} onChange={(e) => setStatus(e.target.value)}>
        {["", "running", "succeeded", "failed", "denied", "timeout", "cancelled"].map((s) => <option key={s} value={s}>{s || "all"}</option>)}
      </select></label>
      <ErrorNote error={list.error} />
      <ActionError error={act.error} />
      <div className="table-wrap">
        <table>
          <thead><tr><th>When</th><th>Capability</th><th>Actor</th><th>Status</th><th>Duration</th><th>Error</th><th /></tr></thead>
          <tbody>
            {(list.data ?? []).map((x) => (
              <tr key={x.id}>
                <td>{x.created_at.slice(0, 19)}</td>
                <td><button className="link" onClick={() => setOpen(open === x.id ? "" : x.id)}><code>{x.capability}</code></button>
                  {open === x.id && <pre className="code-block">{JSON.stringify(x.output, null, 2)}</pre>}</td>
                <td>{x.actor}</td><td><T s={x.status} /></td><td>{x.duration_ms != null ? `${x.duration_ms} ms` : "—"}</td>
                <td className="hint">{x.error_code ?? ""} {x.error ?? ""}</td>
                <td>{x.status === "running" && can("capabilities:run") && (
                  <button className="btn small danger" disabled={act.busy} onClick={() => act.run(() => engine.cancelExecution(x.id), list.reload)}>Cancel</button>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!list.data?.length && <Empty>No capability executions.</Empty>}
      </div>
    </Panel>
  );
}

export function AgentWorkspaces({ agent }: { agent: Agent }) {
  const { can } = useAuth();
  const list = useAsync(() => engine.workspaces(agent.id), [agent.id]);
  const [ws, setWs] = useState<Workspace>();
  const [name, setName] = useState("");
  const act = useAction();
  return (
    <div className="grid">
      <Panel title="Workspaces">
        <p className="hint">Isolated per-agent directories with quotas. Only the sandbox mounts them; agents never see the host.</p>
        <ErrorNote error={list.error} />
        <ul className="truth-list">
          {(list.data ?? []).map((w) => (
            <li key={w.id}><button className="link" onClick={() => setWs(w)}>{w.name}</button> <span className="hint">{bytes(w.used_bytes)} / {bytes(w.quota_bytes)} · {w.status}</span></li>
          ))}
        </ul>
        {!list.data?.length && <Empty>No workspaces.</Empty>}
        {can("workspaces:write") && (
          <form className="form inline" onSubmit={(e) => { e.preventDefault(); act.run(async () => { setWs(await engine.createWorkspace(agent.id, name)); setName(""); }, list.reload); }}>
            <label>Name<input required minLength={2} value={name} onChange={(e) => setName(e.target.value)} /></label>
            <button className="btn" disabled={act.busy}>Create</button>
          </form>
        )}
        <ActionError error={act.error} />
      </Panel>
      {ws ? <WorkspaceBrowser agentId={agent.id} ws={ws} /> : <Panel title="Files"><Empty>Select a workspace.</Empty></Panel>}
    </div>
  );
}

function WorkspaceBrowser({ agentId, ws }: { agentId: string; ws: Workspace }) {
  const { can } = useAuth();
  const files = useAsync(() => engine.files(agentId, ws.id), [agentId, ws.id]);
  const [path, setPath] = useState("");
  const [content, setContent] = useState("");
  const [loaded, setLoaded] = useState(false);
  const act = useAction();
  return (
    <Panel title={`Files — ${ws.name}`} actions={<button className="btn small ghost" onClick={() => act.run(() => engine.exportWorkspace(agentId, ws))}>Export zip</button>}>
      <ErrorNote error={files.error} />
      <ul className="truth-list">
        {(files.data?.files ?? []).map((f) => (
          <li key={f.path}><button className="link" onClick={() => act.run(async () => {
            const r = await engine.file(agentId, ws.id, f.path); setPath(f.path); setContent(r.content); setLoaded(true);
          })}>{f.path}</button> <span className="hint">{f.type === "symlink" ? "symlink (not followed)" : bytes(f.bytes)}</span></li>
        ))}
      </ul>
      {!files.data?.files.length && <Empty>Empty workspace.</Empty>}
      {can("workspaces:write") && (
        <form className="form" onSubmit={(e) => { e.preventDefault(); act.run(() => engine.writeFile(agentId, ws.id, path, content), files.reload); }}>
          <label>Path<input required value={path} onChange={(e) => setPath(e.target.value)} placeholder="notes/readme.md" /></label>
          <label>Content{loaded && <span className="hint"> (loaded from workspace)</span>}<textarea rows={8} value={content} onChange={(e) => setContent(e.target.value)} spellCheck={false} /></label>
          <button className="btn" disabled={act.busy}>Save file</button>
        </form>
      )}
      <ActionError error={act.error} />
    </Panel>
  );
}

export function AgentSkills({ agent }: { agent: Agent }) {
  const { can } = useAuth();
  const assigned = useAsync(() => engine.agentSkills(agent.id), [agent.id]);
  const all = useAsync(() => engine.skills());
  const act = useAction();
  const [pick, setPick] = useState("");
  const candidates = (all.data ?? []).filter((s) => s.status === "validated" && !(assigned.data ?? []).some((a) => a.id === s.id));
  return (
    <Panel title="Assigned skills" className="span-2">
      <p className="hint">Skills are know-how shown to the agent's model. They never grant permissions.</p>
      <ErrorNote error={assigned.error} />
      <ul className="truth-list">
        {(assigned.data ?? []).map((s) => (
          <li key={s.id}>{s.name} <Badge tone={s.trust === "untrusted" ? "warn" : "ok"}>{s.trust}</Badge> <span className="hint">v{s.pinned_version ?? s.current_version} · used {s.usage_count}×</span>
            {can("skills:write") && <button className="btn small" onClick={() => act.run(() => engine.unassignSkill(s.id, agent.id), assigned.reload)}>Unassign</button>}</li>
        ))}
      </ul>
      {!assigned.data?.length && <Empty>No skills assigned.</Empty>}
      {can("skills:write") && (
        <div className="form inline">
          <label>Validated skill<select value={pick} onChange={(e) => setPick(e.target.value)}><option value="">—</option>{candidates.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
          <button className="btn" disabled={!pick || act.busy} onClick={() => act.run(() => engine.assignSkill(pick, agent.id), () => { setPick(""); assigned.reload(); })}>Assign</button>
        </div>
      )}
      <ActionError error={act.error} />
    </Panel>
  );
}

export function AgentResearch({ agent }: { agent: Agent }) {
  return (
    <div className="grid">
      <ResearchReactor agentId={agent.id} />
      <UniversalArchive agentId={agent.id} />
    </div>
  );
}

export function AgentModels({ agent }: { agent: Agent }) {
  return (
    <div className="grid">
      <Panel title="Default model" className="span-2">
        <KeyValues items={[["Agent", <ShortId key="a" id={agent.id} />], ["Default", `${agent.provider_id ? agent.provider_id.slice(0, 8) : "none"} / ${agent.model_name || "—"}`]]} />
      </Panel>
      <NeuralArchitect agentId={agent.id} />
    </div>
  );
}
