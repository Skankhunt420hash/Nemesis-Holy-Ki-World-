import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import { AGENT_STATES, GOAL_CATEGORIES, PERFORMANCE_MODES, type Agent } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import {
  ActionError,
  AgentControls,
  ConversationPanel,
  formatAge,
  KeyValues,
  StateBadge,
  useAction,
} from "../components/agent";
import { Badge, Empty, ErrorNote, Panel, ShortId } from "../components/ui";
import { useAsync } from "../useAsync";
import { AgentCapabilities, AgentExecutions, AgentModels, AgentResearch, AgentSkills, AgentWorkspaces } from "./AgentEngineTabs";

const TABS = ["overview", "goals", "cycles", "memory", "evolution", "conversation", "capabilities", "executions", "workspace", "research", "skills", "models", "configuration"] as const;
type Tab = (typeof TABS)[number];

export function Agents() {
  const [filters, setFilters] = useState({ q: "", species: "", state: "", intelligent: "", mode: "" });
  const agents = useAsync(() => api.listAgents(filters), [JSON.stringify(filters)]);
  const [selected, setSelected] = useState<string>("");

  const set = (key: keyof typeof filters) => (e: { target: { value: string } }) => setFilters({ ...filters, [key]: e.target.value });

  return (
    <div className="grid">
      <SchedulerPanel />
      <Panel title="Agent Management Center" className="span-2">
        <div className="config-grid" role="search">
          <label>
            Search
            <input value={filters.q} onChange={set("q")} placeholder="name" maxLength={120} />
          </label>
          <label>
            Species
            <input value={filters.species} onChange={set("species")} maxLength={64} />
          </label>
          <label>
            State
            <select value={filters.state} onChange={set("state")}>
              <option value="">any</option>
              {AGENT_STATES.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
          <label>
            Kind
            <select value={filters.intelligent} onChange={set("intelligent")}>
              <option value="">any</option>
              <option value="true">intelligent agent</option>
              <option value="false">simulated creature</option>
            </select>
          </label>
          <label>
            Mode
            <select value={filters.mode} onChange={set("mode")}>
              <option value="">any</option>
              {PERFORMANCE_MODES.map((m) => (
                <option key={m}>{m}</option>
              ))}
            </select>
          </label>
        </div>
        <ErrorNote error={agents.error} />
        {agents.data?.length === 0 && <Empty>No agents match. Create one in the Genesis Laboratory.</Empty>}
        {!!agents.data?.length && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Species</th>
                  <th>State</th>
                  <th>Schedule</th>
                  <th>Mode</th>
                  <th>Cycles</th>
                  <th>Age</th>
                  <th>ID</th>
                </tr>
              </thead>
              <tbody>
                {agents.data.map((a) => (
                  <tr key={a.id} className={a.id === selected ? "selected" : ""}>
                    <td>
                      <button className="btn ghost small" onClick={() => setSelected(a.id)}>
                        {a.name}
                      </button>
                      {!a.is_intelligent && <Badge>creature</Badge>}
                      {a.generation > 0 && <Badge tone="violet">gen {a.generation}</Badge>}
                    </td>
                    <td>{a.species}</td>
                    <td>
                      <StateBadge state={a.lifecycle_state} />
                    </td>
                    <td>{a.schedule_status}</td>
                    <td>{a.performance_mode}</td>
                    <td>
                      {a.cycles_completed} / {a.cycles_failed} failed
                    </td>
                    <td>{formatAge(a.digital_age_seconds)}</td>
                    <td>
                      <ShortId id={a.id} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      {selected && <AgentProfile key={selected} id={selected} onChange={agents.reload} />}
    </div>
  );
}

function SchedulerPanel() {
  const { can } = useAuth();
  const status = useAsync(() => api.scheduler());
  const act = useAction();
  const [reason, setReason] = useState("");
  const s = status.data;
  return (
    <Panel title="Scheduler & safety" className="span-2">
      <ErrorNote error={status.error} />
      {s && (
        <KeyValues
          items={[
            ["Emergency stop", s.settings.emergency_stop ? <Badge tone="bad">ACTIVE</Badge> : <Badge tone="ok">inactive</Badge>],
            ["Global autonomy", s.settings.autonomy_enabled ? <Badge tone="warn">enabled</Badge> : <Badge>disabled</Badge>],
            ["Concurrent cycles", `${s.settings.max_concurrent} (cap ${s.limits.global_max_concurrent_cycles})`],
            ["Jobs", Object.entries(s.jobs).map(([k, v]) => `${k}: ${v}`).join(", ") || "none"],
            ["Global model calls today", `${s.global_budget.used_model_calls} / ${s.global_budget.max_model_calls}`],
            ["Worker", s.worker_note],
          ]}
        />
      )}
      <div className="row-actions">
        {can("scheduler:control") && s && (
          <button className="btn ghost small" disabled={act.busy}
            onClick={() => act.run(() => api.updateScheduler({ autonomy_enabled: !s.settings.autonomy_enabled }), status.reload)}>
            {s.settings.autonomy_enabled ? "Disable global autonomy" : "Enable global autonomy"}
          </button>
        )}
        {can("system:emergency_stop") && s && !s.settings.emergency_stop && (
          <>
            <input aria-label="Emergency stop reason" placeholder="reason" value={reason} onChange={(e) => setReason(e.target.value)} />
            <button className="btn primary small" disabled={act.busy || !reason.trim()}
              onClick={() => act.run(() => api.emergencyStop(reason), status.reload)}>
              GLOBAL EMERGENCY STOP
            </button>
          </>
        )}
        {can("system:emergency_stop") && s?.settings.emergency_stop && (
          <button className="btn ghost small" disabled={act.busy} onClick={() => act.run(() => api.releaseEmergencyStop(), status.reload)}>
            Release emergency stop
          </button>
        )}
      </div>
      <ActionError error={act.error} />
    </Panel>
  );
}

function AgentProfile({ id, onChange }: { id: string; onChange: () => void }) {
  const agent = useAsync(() => api.getAgent(id), [id]);
  const [tab, setTab] = useState<Tab>("overview");
  const refresh = () => {
    agent.reload();
    onChange();
  };
  const a = agent.data;
  return (
    <Panel title={a ? `${a.name} — profile` : "Agent profile"} className="span-2"
      actions={<button className="btn ghost small" onClick={refresh}>Refresh</button>}>
      <ErrorNote error={agent.error} />
      {a && (
        <>
          <div className="row-actions" role="tablist">
            {TABS.filter((t) => a.is_intelligent || t === "overview" || t === "configuration").map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} className={`btn small ${tab === t ? "primary" : "ghost"}`}
                onClick={() => setTab(t)}>
                {t}
              </button>
            ))}
          </div>
          {tab === "overview" && <Overview agent={a} onChange={refresh} />}
          {tab === "goals" && <Goals agent={a} />}
          {tab === "cycles" && <Cycles agent={a} />}
          {tab === "memory" && <Memories agent={a} />}
          {tab === "evolution" && <Evolution agent={a} />}
          {tab === "conversation" && <ConversationPanel agent={a} />}
          {tab === "capabilities" && <AgentCapabilities agent={a} />}
          {tab === "executions" && <AgentExecutions agent={a} />}
          {tab === "workspace" && <AgentWorkspaces agent={a} />}
          {tab === "research" && <AgentResearch agent={a} />}
          {tab === "skills" && <AgentSkills agent={a} />}
          {tab === "models" && <AgentModels agent={a} />}
          {tab === "configuration" && <Configuration agent={a} onChange={refresh} />}
        </>
      )}
    </Panel>
  );
}

function Overview({ agent, onChange }: { agent: Agent; onChange: () => void }) {
  const reasoning = useAsync(() => api.reasoning(agent.id), [agent.id, agent.updated_at]);
  const metrics = useAsync(() => api.metrics(agent.id), [agent.id, agent.updated_at]);
  const budget = useAsync(() => api.budget(agent.id), [agent.id, agent.updated_at]);
  const m = metrics.data;
  return (
    <div>
      <KeyValues
        items={[
          ["Kind", agent.is_intelligent ? "Intelligent agent" : "Ordinary simulated creature (no AI runtime)"],
          ["State", <StateBadge key="s" state={agent.lifecycle_state} />],
          ["Schedule", `${agent.schedule_status}${agent.next_run_at ? ` · next ${new Date(agent.next_run_at).toLocaleString()}` : ""}`],
          ["Specialization", agent.specialization],
          ["AI reasoning", reasoning.data ? (reasoning.data.can_reason
            ? `${reasoning.data.provider} · ${reasoning.data.model}`
            : <Badge key="r" tone="warn">{reasoning.data.reason}</Badge>) : "…"],
          ["Digital age", formatAge(agent.digital_age_seconds)],
          ["Generation", agent.parent_agent_id ? `${agent.generation} (clone)` : "original"],
          ["Workspace", agent.workspace_ref ?? "—"],
          ["Cycles", m ? `${m.cycles_completed} completed · ${m.cycles_failed} failed · avg ${m.avg_cycle_ms} ms` : "…"],
          ["Model usage (all time)", m ? `${m.model_calls_total} calls · ${m.tokens_total} tokens` : "…"],
          ["Budget (period)", budget.data ? `${budget.data.used_model_calls}/${budget.data.max_model_calls} calls · ` +
            `${budget.data.used_tokens}/${budget.data.max_tokens} tokens · ${budget.data.used_capability_calls}/${budget.data.max_capability_calls} capability calls` : "…"],
          ["Memories / goals", m ? `${m.memories} memories · ${m.goals_active} active goals · ${m.goals_completed} completed` : "…"],
        ]}
      />
      <AgentControls agent={agent} onChange={onChange} />
    </div>
  );
}

function Goals({ agent }: { agent: Agent }) {
  const { can } = useAuth();
  const goals = useAsync(() => api.goals(agent.id), [agent.id]);
  const tasks = useAsync(() => api.tasks(agent.id), [agent.id]);
  const act = useAction();
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState<string>("research");

  async function add(e: FormEvent) {
    e.preventDefault();
    await act.run(() => api.createGoal(agent.id, { title, category }), () => {
      setTitle("");
      goals.reload();
    });
  }
  return (
    <div>
      <ErrorNote error={goals.error} />
      {goals.data?.length === 0 && <Empty>No goals.</Empty>}
      <ul className="truth-list">
        {goals.data?.map((g) => (
          <li key={g.id}>
            <Badge tone={g.status === "active" ? "ok" : g.status === "proposed" ? "violet" : "neutral"}>{g.status}</Badge>{" "}
            <strong>{g.title}</strong> <span className="hint">({g.category}, {g.source}, {g.progress}%)</span>
            {g.latest_plan && <div className="hint">Latest plan: {g.latest_plan.objective}</div>}
            {can("agents:write") && g.status === "proposed" && (
              <button className="btn ghost small" onClick={() => act.run(() => api.setGoalStatus(agent.id, g.id, "active"), goals.reload)}>
                Approve
              </button>
            )}
          </li>
        ))}
      </ul>
      {can("agents:write") && (
        <form className="form" onSubmit={add}>
          <label>
            New goal
            <input value={title} minLength={3} maxLength={200} onChange={(e) => setTitle(e.target.value)} required />
          </label>
          <label>
            Category
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              {GOAL_CATEGORIES.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          <button className="btn primary small">Add goal</button>
        </form>
      )}
      <h3>Proposed tasks</h3>
      {tasks.data?.length === 0 && <Empty>No tasks.</Empty>}
      <ul className="truth-list">
        {tasks.data?.map((t) => (
          <li key={t.id}>
            <Badge>{t.status}</Badge> {t.title} <span className="hint">by {t.proposed_by}</span>
            {can("agents:control") && t.status === "proposed" && (
              <>
                <button className="btn ghost small" onClick={() => act.run(() => api.decideTask(agent.id, t.id, true), tasks.reload)}>
                  Approve
                </button>
                <button className="btn ghost small" onClick={() => act.run(() => api.decideTask(agent.id, t.id, false), tasks.reload)}>
                  Reject
                </button>
              </>
            )}
          </li>
        ))}
      </ul>
      <p className="hint">Approving a task records the decision; task execution beyond the registered capabilities is not implemented.</p>
      <ActionError error={act.error} />
    </div>
  );
}

function Cycles({ agent }: { agent: Agent }) {
  const cycles = useAsync(() => api.cycles(agent.id), [agent.id]);
  const [open, setOpen] = useState<string>("");
  const detail = useAsync(() => (open ? api.cycle(agent.id, open) : Promise.resolve(undefined)), [open]);
  return (
    <div>
      <button className="btn ghost small" onClick={cycles.reload}>Reload</button>
      <ErrorNote error={cycles.error} />
      {cycles.data?.length === 0 && <Empty>No cognitive cycles yet.</Empty>}
      <ul className="event-list">
        {cycles.data?.map((c) => (
          <li key={c.id} className={`event ${c.status === "failed" ? "sev-error" : ""}`}>
            <button className="btn ghost small" onClick={() => setOpen(c.id)}>
              {new Date(c.started_at).toLocaleString()}
            </button>
            <Badge tone={c.status === "completed" ? "ok" : c.status === "failed" ? "bad" : "warn"}>{c.status}</Badge>
            <span>{c.summary || c.error}</span>
            <span className="event-time">
              {c.model_name} · {c.model_calls} calls · {c.input_tokens + c.output_tokens} tokens · {c.duration_ms ?? "?"} ms
            </span>
          </li>
        ))}
      </ul>
      {detail.data && (
        <div className="panel">
          <h3>Plan: {detail.data.decision?.plan.objective ?? "—"}</h3>
          <ol>
            {detail.data.decision?.plan.steps.map((s, i) => (
              <li key={i}>
                {s.description} {s.capability && <code>{s.capability}</code>}
              </li>
            ))}
          </ol>
          <h3>Operations</h3>
          <ul>
            {detail.data.operations?.map((o, i) => (
              <li key={i}>
                <code>{o.capability}</code> {o.ok ? <Badge tone="ok">ok</Badge> : <Badge tone="bad">{o.error_code}</Badge>}
              </li>
            ))}
          </ul>
          {detail.data.evaluation && (
            <>
              <h3>Self-evaluation ({detail.data.evaluation.outcome})</h3>
              <p>{detail.data.evaluation.summary}</p>
              <p className="hint">
                System findings: {detail.data.evaluation.system_findings.map((f) => f.description).join("; ") || "none"}
              </p>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export function Memories({ agent }: { agent: Agent }) {
  const { can } = useAuth();
  const [kind, setKind] = useState("");
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const list = useAsync(() => (submitted ? api.searchMemories(agent.id, submitted) : api.memories(agent.id, kind)),
    [agent.id, kind, submitted]);
  const act = useAction();
  return (
    <div>
      <form className="config-grid" onSubmit={(e) => { e.preventDefault(); setSubmitted(query.trim()); }}>
        <label>
          Search memories
          <input value={query} maxLength={500} onChange={(e) => setQuery(e.target.value)} />
        </label>
        <label>
          Kind
          <select value={kind} onChange={(e) => { setKind(e.target.value); setSubmitted(""); }}>
            <option value="">all</option>
            {["episodic", "semantic", "procedural", "social", "goal", "failure"].map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
        <button className="btn ghost small">Search</button>
      </form>
      <ErrorNote error={list.error} />
      {list.data?.length === 0 && <Empty>No memories.</Empty>}
      <ul className="event-list">
        {list.data?.map((m) => (
          <li key={m.id} className="event">
            <span className="event-type">{m.kind}</span>
            <span>{m.content}</span>
            <span className="event-time">
              {m.trust} · importance {m.importance.toFixed(2)} · confidence {m.confidence.toFixed(2)}
              {m.confidential ? " · confidential" : ""}
            </span>
            {can("memories:write") && (
              <button className="btn ghost small" onClick={() => act.run(() => api.deleteMemory(agent.id, m.id), list.reload)}>
                Delete
              </button>
            )}
          </li>
        ))}
      </ul>
      <ActionError error={act.error} />
    </div>
  );
}

export function Evolution({ agent }: { agent: Agent }) {
  const { can } = useAuth();
  const requests = useAsync(() => api.capabilityRequests(agent.id), [agent.id]);
  const proposals = useAsync(() => api.proposals(agent.id), [agent.id]);
  const caps = useAsync(() => api.capabilities(agent.id), [agent.id]);
  const act = useAction();
  return (
    <div>
      <h3>Granted capabilities</h3>
      <p className="hint">{caps.data?.filter((c) => c.granted).map((c) => c.id).join(", ") || "none"}</p>
      <h3>Missing capabilities requested</h3>
      {requests.data?.length === 0 && <Empty>No capability requests.</Empty>}
      <ul className="truth-list">
        {requests.data?.map((r) => (
          <li key={r.id}>
            <Badge tone="violet">{r.status}</Badge> <code>{r.capability_name}</code> — {r.justification || r.description}
          </li>
        ))}
      </ul>
      <h3>Improvement proposals</h3>
      {proposals.data?.length === 0 && <Empty>No improvement proposals.</Empty>}
      {proposals.data?.map((p) => (
        <div key={p.id} className="panel">
          <p>
            <Badge>{p.limitation_type}</Badge> <Badge tone="violet">{p.status}</Badge> {p.limitation}
          </p>
          <KeyValues
            items={[
              ["Proposed improvement", p.proposed_improvement],
              ["Required capabilities", p.required_capabilities.join(", ") || "—"],
              ["Expected benefit", p.expected_benefit || "—"],
              ["Required resources", p.required_resources || "—"],
              ["Risks", p.risks || "—"],
              ["Validation criteria", p.validation_criteria.join("; ") || "—"],
              ["Evidence", p.evidence.join("; ") || "—"],
            ]}
          />
          {can("agents:control") && p.status === "proposed" && (
            <div className="row-actions">
              <button className="btn ghost small" onClick={() => act.run(() => api.setProposal(agent.id, p.id, "accepted"), proposals.reload)}>
                Accept (record only)
              </button>
              <button className="btn ghost small" onClick={() => act.run(() => api.setProposal(agent.id, p.id, "rejected"), proposals.reload)}>
                Reject
              </button>
            </div>
          )}
        </div>
      ))}
      <p className="hint">Accepting a proposal records the decision. Agents never modify their own code, permissions or configuration.</p>
      <ActionError error={act.error} />
    </div>
  );
}

function Configuration({ agent, onChange }: { agent: Agent; onChange: () => void }) {
  const { can } = useAuth();
  const providers = useAsync(() => api.providers());
  const worlds = useAsync(() => api.listWorlds());
  const lineage = useAsync(() => api.lineage(agent.id), [agent.id]);
  const act = useAction();
  const [mode, setMode] = useState(agent.performance_mode);
  const [provider, setProvider] = useState(agent.provider_id ?? "");
  const [model, setModel] = useState(agent.model_name ?? "");
  const [world, setWorld] = useState("");
  const [cloneName, setCloneName] = useState("");
  const editable = can("agents:write") && agent.lifecycle_state !== "archived";
  return (
    <div className="grid">
      {editable && agent.is_intelligent && (
        <form className="form" onSubmit={(e) => {
          e.preventDefault();
          act.run(() => api.updateAgent(agent.id, provider
            ? { performance_mode: mode, provider_id: provider, model_name: model || null }
            : { performance_mode: mode, clear_provider: true }), onChange);
        }}>
          <label>
            Performance mode
            <select value={mode} onChange={(e) => setMode(e.target.value as Agent["performance_mode"])}>
              {PERFORMANCE_MODES.filter((m) => m !== "custom").map((m) => (
                <option key={m}>{m}</option>
              ))}
            </select>
          </label>
          <label>
            AI provider
            <select value={provider} onChange={(e) => setProvider(e.target.value)}>
              <option value="">none (agent cannot reason)</option>
              {providers.data?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.kind}{p.is_paid ? ", paid" : ""})
                </option>
              ))}
            </select>
          </label>
          <label>
            Model <span className="hint">(empty = provider default)</span>
            <input value={model} maxLength={200} onChange={(e) => setModel(e.target.value)} />
          </label>
          <button className="btn primary small">Save configuration</button>
        </form>
      )}
      {can("agents:control") && agent.lifecycle_state !== "archived" && (
        <form className="form" onSubmit={(e) => {
          e.preventDefault();
          act.run(() => api.setLocation(agent.id, world, "assigned by owner"), onChange);
        }}>
          <label>
            Assign world / dimension
            <select value={world} onChange={(e) => setWorld(e.target.value)} required>
              <option value="">— world —</option>
              {worlds.data?.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
          </label>
          <button className="btn ghost small">Migrate (primary dimension)</button>
        </form>
      )}
      {can("agents:control") && agent.is_intelligent && agent.lifecycle_state !== "archived" && (
        <form className="form" onSubmit={(e) => {
          e.preventDefault();
          act.run(() => api.clone(agent.id, { name: cloneName || null, memory_kinds: ["semantic", "procedural"] }), onChange);
        }}>
          <label>
            Quick clone (DNA + semantic & procedural memories)
            <input value={cloneName} placeholder="clone name (optional)" maxLength={120} onChange={(e) => setCloneName(e.target.value)} />
          </label>
          <button className="btn ghost small">Clone</button>
        </form>
      )}
      <div>
        <h3>Lineage</h3>
        <p className="hint">
          Ancestors: {lineage.data?.ancestors.map((x) => x.name).join(" ← ") || "none"} · Clones:{" "}
          {lineage.data?.children.map((x) => x.name).join(", ") || "none"}
        </p>
      </div>
      <ActionError error={act.error} />
    </div>
  );
}
