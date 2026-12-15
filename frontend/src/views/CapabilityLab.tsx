/**
 * Genesis Laboratory — Phase 03 machines. Every control calls a real backend
 * operation; disabled infrastructure (sandbox, web research, integrations) is
 * shown as unavailable with the backend's reason, never simulated.
 */
import { useState, type FormEvent, type ReactNode } from "react";
import { api } from "../api/client";
import {
  bytes,
  engine,
  type Acquisition,
  type ArtifactItem,
  type CapabilityRecord,
  type ForgeProject,
  type Json,
  type ResearchTask,
  type Skill,
} from "../api/engine";
import { useAuth } from "../auth/AuthContext";
import { ActionError, AgentPicker, KeyValues, useAction } from "../components/agent";
import { Badge, Empty, ErrorNote, Panel, ShortId } from "../components/ui";
import { useAsync } from "../useAsync";

export const LAB_SECTIONS = [
  ["tool-fabricator", "Tool Fabricator"],
  ["technology-scanner", "Technology Scanner"],
  ["api-connector", "API Connector"],
  ["research-reactor", "Research Reactor"],
  ["neural-architect", "Neural Architect"],
  ["invention-engine", "Invention Engine"],
  ["universal-archive", "Universal Archive"],
  ["skill-injector", "Skill Injector"],
] as const;
export type LabSection = (typeof LAB_SECTIONS)[number][0];

const tone = (status: string): "ok" | "warn" | "bad" | "violet" | "neutral" => {
  if (["active", "registered", "validated", "passed", "succeeded", "completed", "usable", "live_verified", "online", "executed"].includes(status)) return "ok";
  if (["failed", "rejected", "denied", "error", "offline", "suspended", "timeout", "blocked"].includes(status)) return "bad";
  if (["unavailable", "not_permitted", "draft", "unverified", "implemented_not_live_verified", "untrusted", "pending", "awaiting_authorization"].includes(status)) return "warn";
  return "violet";
};

function S({ s }: { s: string }) {
  return <Badge tone={tone(s)}>{s.replace(/_/g, " ")}</Badge>;
}

function parseJson(text: string, what: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    throw new Error(`${what} is not valid JSON`);
  }
}

function Pre({ children }: { children: ReactNode }) {
  return <pre className="code-block">{children}</pre>;
}

export function EngineStatusBar() {
  const st = useAsync(() => engine.status());
  if (st.error) return <ErrorNote error={st.error} />;
  if (!st.data) return <p className="hint">Checking engine status…</p>;
  const d = st.data;
  return (
    <div className="row-actions" aria-label="engine status">
      <span>Sandbox: <S s={d.sandbox.ok ? "active" : "unavailable"} /> {!d.sandbox.ok && <span className="hint">{d.sandbox.reason}</span>}</span>
      <span>Web research: <S s={d.web_research.enabled ? "active" : "unavailable"} />{" "}
        <span className="hint">{d.web_research.providers.join(", ") || "no providers"}</span></span>
      {d.integrations.map((i) => <span key={i.kind}>{i.kind}: <S s={i.verification_status} /></span>)}
    </div>
  );
}

// ------------------------------------------------------------------ Tool Fabricator (Tool Forge)

const EXAMPLE_TOOL = {
  input_schema: { type: "object", properties: { csv: { type: "string" } }, required: ["csv"] },
  output_schema: { type: "object", properties: { rows: { type: "integer" }, columns: { type: "object" } }, required: ["rows", "columns"] },
  test_cases: [{ name: "two rows", input: { csv: "a\n1\n3\n" }, expected: { rows: 2, columns: { a: { mean: 2.0 } } } }],
};

export function ToolFabricator({ agentId }: { agentId: string }) {
  const { can } = useAuth();
  const projects = useAsync(() => engine.forgeProjects(), []);
  const [selected, setSelected] = useState("");
  const act = useAction();
  const [form, setForm] = useState({
    name: "", objective: "", input: JSON.stringify(EXAMPLE_TOOL.input_schema, null, 1),
    output: JSON.stringify(EXAMPLE_TOOL.output_schema, null, 1), cases: JSON.stringify(EXAMPLE_TOOL.test_cases, null, 1),
  });
  const tools = (projects.data ?? []).filter((p) => p.kind === "tool");

  async function create(ev: FormEvent) {
    ev.preventDefault();
    await act.run(async () => {
      const p = await engine.createForge({
        kind: "tool", name: form.name, objective: form.objective, agent_id: agentId || null,
        input_schema: parseJson(form.input, "Input schema"), output_schema: parseJson(form.output, "Output schema"),
        test_cases: parseJson(form.cases, "Test cases"),
      });
      setSelected(p.id);
    }, projects.reload);
  }

  return (
    <Panel title="Tool Fabricator — Tool Forge" className="span-2">
      <p className="hint">
        Tools are written by the lead agent's coding model (or pasted by you), statically checked, then tested in the isolated
        sandbox against test cases you write. Only versions that pass every case can be registered as <code>tool.&lt;name&gt;</code>.
      </p>
      <ErrorNote error={projects.error} />
      <div className="table-wrap">
        <table>
          <thead><tr><th>Project</th><th>Status</th><th>Active</th><th>Capability</th><th>Lead agent</th></tr></thead>
          <tbody>
            {tools.map((p) => (
              <tr key={p.id} className={selected === p.id ? "selected" : ""} onClick={() => setSelected(p.id)}>
                <td><button className="link" onClick={() => setSelected(p.id)}>{p.name}</button></td>
                <td><S s={p.status} /></td>
                <td>{p.active_version ? `v${p.active_version}` : "—"}</td>
                <td>{p.capability_key ?? "—"}</td>
                <td>{p.agent_id ? <ShortId id={p.agent_id} /> : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!tools.length && <Empty>No tool projects yet.</Empty>}
      </div>
      {can("forge:write") && (
        <details>
          <summary>New tool project {agentId ? "(lead: selected agent)" : "(no lead agent — owner code only)"}</summary>
          <form className="form" onSubmit={create}>
            <label>Name<input required minLength={3} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label>Objective<textarea required minLength={10} value={form.objective} onChange={(e) => setForm({ ...form, objective: e.target.value })} /></label>
            <label>Input JSON schema<textarea rows={4} value={form.input} onChange={(e) => setForm({ ...form, input: e.target.value })} /></label>
            <label>Output JSON schema<textarea rows={4} value={form.output} onChange={(e) => setForm({ ...form, output: e.target.value })} /></label>
            <label>Test cases (owner-written)<textarea rows={5} value={form.cases} onChange={(e) => setForm({ ...form, cases: e.target.value })} /></label>
            <button className="btn primary" disabled={act.busy}>Create project</button>
          </form>
        </details>
      )}
      <ActionError error={act.error} />
      {selected && <ForgeDetail id={selected} onChange={projects.reload} />}
    </Panel>
  );
}

function ForgeDetail({ id, onChange }: { id: string; onChange: () => void }) {
  const { can } = useAuth();
  const p = useAsync(() => engine.forgeProject(id), [id]);
  const act = useAction();
  const [code, setCode] = useState("");
  const [liveArgs, setLiveArgs] = useState("{}");
  const [note, setNote] = useState("");
  const refresh = () => { p.reload(); onChange(); };
  if (p.error) return <ErrorNote error={p.error} />;
  if (!p.data) return <p className="hint">Loading…</p>;
  const d: ForgeProject = p.data;
  const versions = d.versions ?? [];
  return (
    <div className="subpanel">
      <h3>{d.name} <S s={d.status} /></h3>
      <KeyValues items={[
        ["Objective", d.objective], ["Kind", d.kind], ["Test cases", `${d.test_case_count} (written by ${d.test_cases_author})`],
        ["Attempts", d.attempts], ["Capability", d.capability_key ?? "not registered"],
      ]} />
      <div className="row-actions">
        {can("forge:write") && d.agent_id && (
          <button className="btn" disabled={act.busy} onClick={() => act.run(async () => {
            const r = await engine.develop(d.id);
            setNote(`Development queued as job ${r.job_id.slice(0, 8)} — a running worker executes it.`);
          }, refresh)}>Develop with agent model</button>
        )}
        {can("forge:register") && d.active_version && d.status !== "registered" && (
          <button className="btn primary" disabled={act.busy} onClick={() => act.run(() => engine.register(d.id), refresh)}>
            Register v{d.active_version}
          </button>
        )}
        {can("forge:register") && d.status === "registered" && (
          <button className="btn danger" disabled={act.busy} onClick={() => act.run(() => engine.disableForge(d.id), refresh)}>Disable</button>
        )}
        <button className="btn ghost" onClick={() => act.run(() => engine.exportForge(d))}>Export zip</button>
        <button className="btn ghost" onClick={refresh}>Refresh</button>
      </div>
      {note && <p className="hint">{note}</p>}
      {d.kind === "connector" && can("forge:register") && d.active_version && (
        <div className="form inline">
          <label>Live verification arguments (calls the REAL service once)
            <input value={liveArgs} onChange={(e) => setLiveArgs(e.target.value)} /></label>
          <button className="btn" disabled={act.busy}
            onClick={() => act.run(async () => {
              const r = await engine.verifyConnector(d.id, parseJson(liveArgs, "Arguments") as Json);
              setNote(r.ok ? "Live verification succeeded." : `Live verification failed: ${r.error}`);
            }, refresh)}>Verify live</button>
        </div>
      )}
      <ActionError error={act.error} />
      <h4>Versions</h4>
      {versions.length === 0 && <Empty>No versions yet.</Empty>}
      {versions.map((v) => (
        <details key={v.version}>
          <summary>
            v{v.version} <S s={v.status} /> <Badge tone={v.generation_method === "owner" ? "neutral" : "violet"}>{v.generation_method}</Badge>{" "}
            <span className="hint">{v.generated_by}</span>
            {v.test_report?.total !== undefined && <span className="hint"> · tests {v.test_report.passed}/{v.test_report.total}</span>}
          </summary>
          {!v.static_check.ok && <p className="error-note">Static check: {v.static_check.issues.join("; ")}</p>}
          {v.test_report?.load_error && <Pre>{v.test_report.load_error}</Pre>}
          <ul className="truth-list">
            {(v.test_report?.cases ?? []).map((c) => (
              <li key={c.name}><S s={c.passed ? "passed" : "failed"} /> {c.name} {c.problems.length > 0 && <span className="hint">— {c.problems.join("; ")}</span>}</li>
            ))}
          </ul>
          <Pre>{v.source_code}</Pre>
          <div className="row-actions">
            {can("forge:write") && v.static_check.ok && (
              <button className="btn small" disabled={act.busy} onClick={() => act.run(() => engine.testVersion(d.id, v.version), refresh)}>
                Run sandbox tests
              </button>
            )}
            {can("forge:register") && v.status === "passed" && d.active_version !== v.version && (
              <button className="btn small" disabled={act.busy} onClick={() => act.run(() => engine.rollback(d.id, v.version), refresh)}>
                Make active (rollback)
              </button>
            )}
          </div>
        </details>
      ))}
      {can("forge:write") && (
        <form className="form" onSubmit={(e) => { e.preventDefault(); act.run(() => engine.addVersion(d.id, code), () => { setCode(""); refresh(); }); }}>
          <label>Owner-written implementation (Python, <code>{d.kind === "tool" ? "def run(args)" : "build_request(args) + parse(status, body)"}</code>)
            <textarea rows={8} value={code} onChange={(e) => setCode(e.target.value)} spellCheck={false} /></label>
          <button className="btn" disabled={act.busy || code.length < 10}>Add version</button>
        </form>
      )}
      <h4>History</h4>
      <ul className="truth-list">
        {(d.history ?? []).slice(-12).map((h, i) => (
          <li key={i}><span className="hint">{h.at.slice(0, 19)}</span> {h.step}{" "}
            <Badge tone={h.model_directed ? "violet" : "neutral"}>{h.model_directed ? "model-directed" : "deterministic"}</Badge></li>
        ))}
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------ Technology Scanner (acquisition + hunter)

export function TechnologyScanner({ agentId }: { agentId: string }) {
  const { can } = useAuth();
  const list = useAsync(() => engine.acquisitions(), []);
  const [selected, setSelected] = useState("");
  const act = useAction();
  const [form, setForm] = useState({ name: "", description: "" });
  return (
    <Panel title="Technology Scanner — capability acquisition" className="span-2">
      <p className="hint">
        Missing capabilities become acquisition projects (one per requirement — duplicate requests are merged). The Technology Hunter
        searches real registries (GitHub, npm, PyPI) and writes a cited integration proposal. Recommendations are agent claims.
      </p>
      <ErrorNote error={list.error} />
      <div className="table-wrap">
        <table>
          <thead><tr><th>Capability</th><th>Status</th><th>Requests</th><th>Technology</th><th>Attempts</th></tr></thead>
          <tbody>
            {(list.data ?? []).map((p) => (
              <tr key={p.id} onClick={() => setSelected(p.id)} className={selected === p.id ? "selected" : ""}>
                <td><button className="link" onClick={() => setSelected(p.id)}>{p.capability_name}</button></td>
                <td><S s={p.status} /></td><td>{p.capability_request_ids.length}</td>
                <td>{p.selected_technology ?? "—"}</td><td>{p.attempts}/{p.max_attempts}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!list.data?.length && <Empty>No acquisition projects. Agents open them by requesting missing capabilities.</Empty>}
      </div>
      {can("acquisition:write") && (
        <form className="form inline" onSubmit={(e) => {
          e.preventDefault();
          act.run(async () => { const p = await engine.createAcquisition({ capability_name: form.name, description: form.description, lead_agent_id: agentId || null }); setSelected(p.id); }, list.reload);
        }}>
          <label>Capability<input required minLength={3} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
          <label>Description<input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
          <button className="btn" disabled={act.busy}>Open / join project</button>
        </form>
      )}
      <ActionError error={act.error} />
      {selected && <AcquisitionDetail id={selected} agentId={agentId} onChange={list.reload} />}
    </Panel>
  );
}

const ACQ_TARGETS = ["researching", "technology_selected", "proposal_ready", "developing", "testing", "validated",
  "awaiting_authorization", "registered", "active", "failed", "rejected"];

function AcquisitionDetail({ id, agentId, onChange }: { id: string; agentId: string; onChange: () => void }) {
  const { can } = useAuth();
  const p = useAsync(() => engine.acquisition(id), [id]);
  const act = useAction();
  const [target, setTarget] = useState("failed");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState("");
  const refresh = () => { p.reload(); onChange(); };
  if (p.error) return <ErrorNote error={p.error} />;
  if (!p.data) return <p className="hint">Loading…</p>;
  const d: Acquisition = p.data;
  const proposal = (d.proposal ?? {}) as { candidates?: { id: number; name: string; url: string; provider: string; license?: string; stars?: number }[]; proposal?: Json; model_directed?: boolean };
  return (
    <div className="subpanel">
      <h3>{d.capability_name} <S s={d.status} /></h3>
      <div className="row-actions">
        {can("acquisition:write") && (
          <>
            <button className="btn" disabled={act.busy} onClick={() => act.run(async () => { const r = await engine.acquisitionResearch(d.id, agentId); setMsg(`Research job ${r.job_id.slice(0, 8)} queued`); }, refresh)}>
              Start research {agentId ? "(selected agent)" : "(lead agent)"}
            </button>
            <button className="btn" disabled={act.busy} onClick={() => act.run(async () => { const r = await engine.hunt(d.id, agentId); setMsg(`Technology Hunter job ${r.job_id.slice(0, 8)} queued`); }, refresh)}>
              Run Technology Hunter
            </button>
          </>
        )}
        <button className="btn ghost" onClick={refresh}>Refresh</button>
      </div>
      {msg && <p className="hint">{msg}</p>}
      {proposal.candidates && (
        <>
          <h4>Candidates (retrieved metadata) {proposal.model_directed === false && <Badge tone="warn">no model recommendation</Badge>}</h4>
          <ul className="truth-list">
            {proposal.candidates.map((c) => (
              <li key={c.id}>#{c.id} <a href={c.url} target="_blank" rel="noreferrer noopener">{c.name}</a> <span className="hint">{c.provider} · {c.license ?? "licence unknown"}{c.stars != null ? ` · ★${c.stars}` : ""}</span></li>
            ))}
          </ul>
          <Pre>{JSON.stringify(proposal.proposal, null, 2)}</Pre>
        </>
      )}
      {(d.failed_approaches ?? []).length > 0 && (
        <><h4>Failed approaches</h4><ul className="truth-list">{d.failed_approaches!.map((f, i) => <li key={i}>{f.approach}</li>)}</ul></>
      )}
      {can("acquisition:write") && (
        <div className="form inline">
          <label>Move to<select value={target} onChange={(e) => setTarget(e.target.value)}>{ACQ_TARGETS.map((t) => <option key={t}>{t}</option>)}</select></label>
          <label>Note<input value={note} onChange={(e) => setNote(e.target.value)} /></label>
          <button className="btn" disabled={act.busy} onClick={() => act.run(() => engine.transitionAcquisition(d.id, target, note), refresh)}>Apply</button>
        </div>
      )}
      <ActionError error={act.error} />
      <h4>History</h4>
      <ul className="truth-list">{(d.history ?? []).slice(-10).map((h, i) => <li key={i}><span className="hint">{h.at.slice(0, 19)}</span> {h.event} {String(h.to ?? "")}</li>)}</ul>
    </div>
  );
}

// ------------------------------------------------------------------ API Connector (connector builder + integrations)

export function ApiConnector({ agentId }: { agentId: string }) {
  const { can } = useAuth();
  const ints = useAsync(() => engine.integrations(), []);
  const projects = useAsync(() => engine.forgeProjects(), []);
  const act = useAction();
  const [form, setForm] = useState({ kind: "searxng", name: "", base_url: "", api_key_env: "" });
  const [conn, setConn] = useState({ name: "", objective: "", base_url: "", cases: '[{"request_input": {"q": "x"}, "expected_request": {"method": "GET"}}]', input: '{"type":"object","properties":{"q":{"type":"string"}}}', output: '{"type":"object"}' });
  const [selected, setSelected] = useState("");
  const connectors = (projects.data ?? []).filter((p) => p.kind === "connector");
  return (
    <Panel title="API Connector — integrations & connector builder" className="span-2">
      <p className="hint">
        External services are configured by the owner and start disabled. Only a real, kind-specific probe marks an integration
        <em> live verified</em>. Keys are never stored: name a server environment variable (<code>NEMESIS_INTEGRATION_*</code>).
      </p>
      <ErrorNote error={ints.error} />
      <div className="table-wrap">
        <table>
          <thead><tr><th>Name</th><th>Kind</th><th>Endpoint</th><th>Enabled</th><th>Verification</th><th>Last error</th><th /></tr></thead>
          <tbody>
            {(ints.data?.integrations ?? []).map((i) => (
              <tr key={i.id}>
                <td>{i.name}</td><td>{i.kind}</td><td><code>{i.base_url}</code></td>
                <td>{i.enabled ? "yes" : "no"}</td><td><S s={i.verification_status} /></td><td className="hint">{i.last_error ?? ""}</td>
                <td className="row-actions">
                  {can("integrations:write") && (
                    <>
                      <button className="btn small" disabled={act.busy} onClick={() => act.run(() => engine.testIntegration(i.id), ints.reload)}>Test</button>
                      <button className="btn small" disabled={act.busy} onClick={() => act.run(() => engine.updateIntegration(i.id, { enabled: !i.enabled }), ints.reload)}>
                        {i.enabled ? "Disable" : "Enable"}
                      </button>
                      <button className="btn small danger" disabled={act.busy} onClick={() => act.run(() => engine.deleteIntegration(i.id), ints.reload)}>Delete</button>
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {can("integrations:write") && (
        <form className="form inline" onSubmit={(e) => { e.preventDefault(); act.run(() => engine.createIntegration({ ...form, api_key_env: form.api_key_env || null }), ints.reload); }}>
          <label>Kind<select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
            {["searxng", "openhands", "openclaw", "comfyui"].map((k) => <option key={k}>{k}</option>)}</select></label>
          <label>Name<input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
          <label>Base URL<input required placeholder="http://127.0.0.1:8888" value={form.base_url} onChange={(e) => setForm({ ...form, base_url: e.target.value })} /></label>
          <label>Key env var<input placeholder="NEMESIS_INTEGRATION_X_KEY" value={form.api_key_env} onChange={(e) => setForm({ ...form, api_key_env: e.target.value })} /></label>
          <button className="btn" disabled={act.busy}>Add integration</button>
        </form>
      )}
      <h4>Connector projects</h4>
      <ul className="truth-list">
        {connectors.map((c) => <li key={c.id}><button className="link" onClick={() => setSelected(c.id)}>{c.name}</button> <S s={c.status} /></li>)}
        {!connectors.length && <li className="hint">No connector projects.</li>}
      </ul>
      {can("forge:write") && (
        <details>
          <summary>New connector (read-only GET API)</summary>
          <form className="form" onSubmit={(e) => {
            e.preventDefault();
            act.run(async () => {
              const p = await engine.createForge({ kind: "connector", name: conn.name, objective: conn.objective, agent_id: agentId || null,
                spec: { base_url: conn.base_url }, input_schema: parseJson(conn.input, "Input schema"),
                output_schema: parseJson(conn.output, "Output schema"), test_cases: parseJson(conn.cases, "Test cases") });
              setSelected(p.id);
            }, projects.reload);
          }}>
            <label>Name<input required value={conn.name} onChange={(e) => setConn({ ...conn, name: e.target.value })} /></label>
            <label>Objective<input required minLength={10} value={conn.objective} onChange={(e) => setConn({ ...conn, objective: e.target.value })} /></label>
            <label>Base URL<input required value={conn.base_url} onChange={(e) => setConn({ ...conn, base_url: e.target.value })} /></label>
            <label>Input schema<textarea rows={2} value={conn.input} onChange={(e) => setConn({ ...conn, input: e.target.value })} /></label>
            <label>Output schema<textarea rows={2} value={conn.output} onChange={(e) => setConn({ ...conn, output: e.target.value })} /></label>
            <label>Fixture test cases<textarea rows={3} value={conn.cases} onChange={(e) => setConn({ ...conn, cases: e.target.value })} /></label>
            <button className="btn" disabled={act.busy}>Create connector project</button>
          </form>
        </details>
      )}
      <ActionError error={act.error} />
      {selected && <ForgeDetail id={selected} onChange={projects.reload} />}
    </Panel>
  );
}

// ------------------------------------------------------------------ Research Reactor

export function ResearchReactor({ agentId }: { agentId: string }) {
  const { can } = useAuth();
  const tasks = useAsync(() => engine.research(agentId), [agentId]);
  const [selected, setSelected] = useState("");
  const [objective, setObjective] = useState("");
  const act = useAction();
  return (
    <Panel title="Research Reactor — deep research" className="span-2">
      <p className="hint">
        Bounded, cited research with real sources (budget scales with the agent's performance mode). Every step records whether it was
        model-directed or deterministic. Findings are model summaries of cited sources — not verified facts.
      </p>
      {can("capabilities:run") && agentId && (
        <form className="form inline" onSubmit={(e) => { e.preventDefault(); act.run(async () => { const r = await engine.startResearch(agentId, objective); setSelected(r.research_task_id); setObjective(""); }, tasks.reload); }}>
          <label>Objective<input required minLength={10} value={objective} onChange={(e) => setObjective(e.target.value)} /></label>
          <button className="btn primary" disabled={act.busy}>Start research (worker job)</button>
        </form>
      )}
      {!agentId && <p className="hint">Select an agent to start research.</p>}
      <ActionError error={act.error} />
      <ErrorNote error={tasks.error} />
      <div className="table-wrap">
        <table>
          <thead><tr><th>Objective</th><th>Status</th><th>Mode</th><th>Sources</th><th>Findings</th></tr></thead>
          <tbody>
            {(tasks.data ?? []).map((t) => (
              <tr key={t.id} className={selected === t.id ? "selected" : ""}>
                <td><button className="link" onClick={() => setSelected(t.id)}>{t.objective.slice(0, 90)}</button></td>
                <td><S s={t.status} /></td><td>{t.mode}</td><td>{t.source_count ?? 0}</td><td>{t.findings.length}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!tasks.data?.length && <Empty>No research tasks.</Empty>}
      </div>
      {selected && <ResearchDetail id={selected} />}
    </Panel>
  );
}

function ResearchDetail({ id }: { id: string }) {
  const t = useAsync(() => engine.researchTask(id), [id]);
  if (t.error) return <ErrorNote error={t.error} />;
  if (!t.data) return <p className="hint">Loading…</p>;
  const d: ResearchTask = t.data;
  return (
    <div className="subpanel">
      <h3>Research <S s={d.status} /> <button className="btn small ghost" onClick={t.reload}>Refresh</button></h3>
      {d.error && <p className="error-note">{d.error}</p>}
      <p>{d.summary}</p>
      <h4>Findings</h4>
      <ul className="truth-list">{d.findings.map((f, i) => <li key={i}>{f.statement} <span className="hint">[{f.source_ids.join(", ")}] · {f.confidence}</span></li>)}</ul>
      {d.conflicts.length > 0 && (<><h4>Conflicts</h4><ul className="truth-list">{d.conflicts.map((c, i) => <li key={i}>{c.description} <span className="hint">[{c.source_ids.join(", ")}]</span></li>)}</ul></>)}
      <h4>Sources</h4>
      <ol>{(d.sources ?? []).map((s) => <li key={s.id}><a href={s.url} target="_blank" rel="noreferrer noopener">{s.title || s.url}</a> <span className="hint">{s.provider} · retrieved {String(s.retrieved_at ?? "").slice(0, 19)}</span></li>)}</ol>
      <h4>Steps</h4>
      <ul className="truth-list">{(d.steps ?? []).map((s, i) => <li key={i}>{s.step}. {s.name} <Badge tone={s.model_directed ? "violet" : "neutral"}>{s.model_directed ? "model-directed" : "deterministic"}</Badge></li>)}</ul>
      <KeyValues items={Object.entries(d.stats).map(([k, v]) => [k, String(v)])} />
    </div>
  );
}

// ------------------------------------------------------------------ Neural Architect (routes + benchmarks)

export function NeuralArchitect({ agentId }: { agentId: string }) {
  const { can } = useAuth();
  const routes = useAsync(() => engine.routes(agentId), [agentId]);
  const providers = useAsync(() => api.providers());
  const bench = useAsync(() => engine.benchmarks(), []);
  const act = useAction();
  const [form, setForm] = useState({ task_kind: "coding", provider_id: "", model: "", scope: "global", priority: 0 });
  const [bp, setBp] = useState({ provider_id: "", model: "" });
  const pname = (id: string) => providers.data?.find((p) => p.id === id)?.name ?? id.slice(0, 8);
  return (
    <Panel title="Neural Architect — model routing & benchmarks" className="span-2">
      <p className="hint">Route task kinds (planning, coding, research, …) to specific models. Unknown-cost and paid providers are never used unless paid services are enabled. Fallback follows priority.</p>
      <ErrorNote error={routes.error} />
      <div className="table-wrap">
        <table>
          <thead><tr><th>Task</th><th>Scope</th><th>Provider</th><th>Model</th><th>Priority</th><th>Fallback</th><th /></tr></thead>
          <tbody>
            {(routes.data?.routes ?? []).map((r) => (
              <tr key={r.id}><td>{r.task_kind}</td><td>{r.agent_id ? <ShortId id={r.agent_id} /> : "global"}</td><td>{pname(r.provider_id)}</td>
                <td>{r.model}</td><td>{r.priority}</td><td>{r.allow_fallback ? "yes" : "no"}</td>
                <td>{can("providers:write") && <button className="btn small danger" onClick={() => act.run(() => engine.deleteRoute(r.id), routes.reload)}>Remove</button>}</td></tr>
            ))}
          </tbody>
        </table>
        {!routes.data?.routes.length && <Empty>No routes: every task uses the agent's default model.</Empty>}
      </div>
      {can("providers:write") && (
        <form className="form inline" onSubmit={(e) => { e.preventDefault(); act.run(() => engine.createRoute({ task_kind: form.task_kind, provider_id: form.provider_id, model: form.model, priority: Number(form.priority), agent_id: form.scope === "agent" && agentId ? agentId : null }), routes.reload); }}>
          <label>Task<select value={form.task_kind} onChange={(e) => setForm({ ...form, task_kind: e.target.value })}>{(routes.data?.task_kinds ?? []).map((k) => <option key={k}>{k}</option>)}</select></label>
          <label>Provider<select required value={form.provider_id} onChange={(e) => setForm({ ...form, provider_id: e.target.value })}><option value="">—</option>{(providers.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
          <label>Model<input required value={form.model} onChange={(e) => setForm({ ...form, model: e.target.value })} /></label>
          <label>Scope<select value={form.scope} onChange={(e) => setForm({ ...form, scope: e.target.value })}><option value="global">global</option><option value="agent" disabled={!agentId}>selected agent</option></select></label>
          <label>Priority<input type="number" value={form.priority} onChange={(e) => setForm({ ...form, priority: Number(e.target.value) })} /></label>
          <button className="btn" disabled={act.busy}>Add route</button>
        </form>
      )}
      {routes.data?.explain && (<details><summary>Route explanation for the selected agent</summary><Pre>{JSON.stringify(routes.data.explain, null, 2)}</Pre></details>)}
      <h4>Benchmark suite {bench.data?.suite} ({bench.data?.cases.length ?? 0} fixed cases, temperature 0)</h4>
      {can("providers:write") && (
        <div className="form inline">
          <label>Provider<select value={bp.provider_id} onChange={(e) => setBp({ ...bp, provider_id: e.target.value })}><option value="">—</option>{(providers.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
          <label>Model<input placeholder="provider default" value={bp.model} onChange={(e) => setBp({ ...bp, model: e.target.value })} /></label>
          <button className="btn" disabled={act.busy || !bp.provider_id} onClick={() => act.run(() => engine.startBenchmark(bp.provider_id, bp.model), bench.reload)}>Run benchmark</button>
          <button className="btn ghost" onClick={bench.reload}>Refresh</button>
        </div>
      )}
      <ActionError error={act.error} />
      <div className="table-wrap">
        <table>
          <thead><tr><th>Model</th><th>Status</th><th>Pass rate</th><th>Structured</th><th>By dimension</th><th>Latency p50</th><th>Started</th></tr></thead>
          <tbody>
            {(bench.data?.runs ?? []).map((r) => (
              <tr key={r.id}><td>{r.model}</td><td><S s={r.status} /></td><td>{r.metrics.overall_pass_rate ?? "—"}</td>
                <td>{r.metrics.structured_validity ?? "—"}</td>
                <td className="hint">{Object.entries(r.metrics.by_dimension ?? {}).map(([k, v]) => `${k}: ${v ?? "—"}`).join(" · ")}</td>
                <td>{String((r.metrics.latency_ms as Json | undefined)?.p50 ?? "—")} ms</td><td>{r.created_at.slice(0, 16)}</td></tr>
            ))}
          </tbody>
        </table>
        {!bench.data?.runs.length && <Empty>No benchmark has been run. Scores only exist after a real run.</Empty>}
      </div>
    </Panel>
  );
}

// ------------------------------------------------------------------ Invention Engine (capability catalogue)

export function InventionEngine() {
  const { can } = useAuth();
  const [category, setCategory] = useState("");
  const cat = useAsync(() => engine.catalogue(category), [category]);
  const act = useAction();
  const [open, setOpen] = useState("");
  const caps: CapabilityRecord[] = cat.data?.capabilities ?? [];
  return (
    <Panel title="Invention Engine — universal capability catalogue" className="span-2">
      <p className="hint">Every capability with its real availability. Unavailable ones show why (disabled infrastructure, missing integration). Plugins: {Object.entries(cat.data?.plugins ?? {}).map(([k, v]) => `${k}@${v}`).join(", ")}</p>
      <label>Category <select value={category} onChange={(e) => setCategory(e.target.value)}><option value="">all</option>{(cat.data?.categories ?? []).map((c) => <option key={c}>{c}</option>)}</select></label>
      <ErrorNote error={cat.error} />
      <ActionError error={act.error} />
      <div className="table-wrap">
        <table>
          <thead><tr><th>Capability</th><th>Category</th><th>Availability</th><th>Risk</th><th>Source</th><th>Uses</th><th /></tr></thead>
          <tbody>
            {caps.map((c) => (
              <tr key={c.id}>
                <td><button className="link" onClick={() => setOpen(open === c.id ? "" : c.id)}><code>{c.id}</code></button>
                  {c.requires_owner_authorization && <> <Badge tone="warn">owner authorization</Badge></>}
                  {open === c.id && (<div className="hint">{c.description}<br />permissions: {c.required_permissions.join(", ")} · licence: {c.license} · timeout {c.timeout_seconds}s{c.availability_reason && <><br />{c.availability_reason}</>}</div>)}
                </td>
                <td>{c.category}</td><td><S s={c.availability} /></td><td>{c.risk_level}</td><td>{c.source}</td><td>{c.usage_count}{c.error_count ? ` (${c.error_count} err)` : ""}</td>
                <td>{can("capabilities:manage") && !["capability.request", "improvement.propose"].includes(c.id) && (
                  <button className="btn small" disabled={act.busy} onClick={() => act.run(() => engine.suspend(c.id, !c.admin_suspended), cat.reload)}>
                    {c.admin_suspended ? "Unsuspend" : "Suspend"}
                  </button>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

// ------------------------------------------------------------------ Universal Archive (artifacts)

export function UniversalArchive({ agentId }: { agentId: string }) {
  const { can } = useAuth();
  const [kind, setKind] = useState("");
  const list = useAsync(() => engine.artifacts({ agent_id: agentId, kind }), [agentId, kind]);
  const [open, setOpen] = useState<ArtifactItem>();
  const [picked, setPicked] = useState<string[]>([]);
  const act = useAction();
  const kinds = ["research_report", "integration_proposal", "source_code", "test_report", "tool_package", "image", "documentation", "data", "project_archive"];
  return (
    <Panel title="Universal Archive — artifacts" className="span-2">
      <p className="hint">Stored files with checksum, provenance and quota. {agentId ? "Showing the selected agent." : "Showing all agents."} Usage: {bytes(list.data?.usage_bytes ?? 0)}</p>
      <div className="form inline">
        <label>Kind<select value={kind} onChange={(e) => setKind(e.target.value)}><option value="">all</option>{kinds.map((k) => <option key={k}>{k}</option>)}</select></label>
        <button className="btn" disabled={!picked.length || act.busy} onClick={() => act.run(() => engine.exportArtifacts(picked))}>Export {picked.length} as zip</button>
      </div>
      <ErrorNote error={list.error} />
      <ActionError error={act.error} />
      <div className="table-wrap">
        <table>
          <thead><tr><th /><th>Name</th><th>Kind</th><th>Size</th><th>Creator</th><th>Access</th><th>Created</th><th /></tr></thead>
          <tbody>
            {(list.data?.items ?? []).map((x) => (
              <tr key={x.id}>
                <td><input type="checkbox" aria-label={`select ${x.name}`} checked={picked.includes(x.id)} onChange={(e) => setPicked(e.target.checked ? [...picked, x.id] : picked.filter((p) => p !== x.id))} /></td>
                <td><button className="link" onClick={() => act.run(async () => setOpen(await engine.artifact(x.id)))}>{x.name}</button></td>
                <td>{x.kind}</td><td>{bytes(x.size_bytes)}</td><td>{x.creator_type}</td><td>{x.access}</td><td>{x.created_at.slice(0, 16)}</td>
                <td className="row-actions">
                  <button className="btn small" onClick={() => act.run(() => engine.downloadArtifact(x))}>Download</button>
                  {can("artifacts:manage") && <>
                    <button className="btn small" onClick={() => act.run(() => engine.setArtifactAccess(x.id, x.access === "private" ? "shared" : "private"), list.reload)}>{x.access === "private" ? "Share" : "Make private"}</button>
                    <button className="btn small danger" onClick={() => act.run(() => engine.deleteArtifact(x.id), list.reload)}>Delete</button>
                  </>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!list.data?.items.length && <Empty>No artifacts.</Empty>}
      </div>
      {open && (
        <div className="subpanel">
          <h3>{open.name} <button className="btn small ghost" onClick={() => setOpen(undefined)}>Close</button></h3>
          <KeyValues items={[["sha256", <code key="s">{open.sha256}</code>], ["MIME", open.mime_type], ["Validation", open.validation_status], ["Provenance", <code key="p">{JSON.stringify(open.provenance)}</code>]]} />
          {open.text !== undefined ? <Pre>{open.text}</Pre> : <p className="hint">Binary artifact — use Download.</p>}
        </div>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------ Skill Injector

export function SkillInjector({ agentId }: { agentId: string }) {
  const { can } = useAuth();
  const list = useAsync(() => engine.skills(), []);
  const [selected, setSelected] = useState("");
  const act = useAction();
  const [form, setForm] = useState({ name: "", description: "", instructions: "", workflow: "[]" });
  const [md, setMd] = useState("");
  return (
    <Panel title="Skill Injector — skill library" className="span-2">
      <p className="hint">Versioned know-how. Skills never grant permissions. Imported skills (OpenClaw <code>SKILL.md</code>) stay <em>untrusted</em> until reviewed and are shown to models only as data.</p>
      <ErrorNote error={list.error} />
      <div className="table-wrap">
        <table>
          <thead><tr><th>Skill</th><th>Status</th><th>Trust</th><th>Version</th><th>Uses</th></tr></thead>
          <tbody>
            {(list.data ?? []).map((s) => (
              <tr key={s.id} className={selected === s.id ? "selected" : ""}><td><button className="link" onClick={() => setSelected(s.id)}>{s.name}</button></td>
                <td><S s={s.status} /></td><td><S s={s.trust} /></td><td>v{s.current_version}</td><td>{s.usage_count}</td></tr>
            ))}
          </tbody>
        </table>
        {!list.data?.length && <Empty>No skills.</Empty>}
      </div>
      {can("skills:write") && (
        <div className="grid">
          <form className="form" onSubmit={(e) => { e.preventDefault(); act.run(async () => { const s = await engine.createSkill({ name: form.name, description: form.description, instructions: form.instructions, workflow: parseJson(form.workflow, "Workflow") }); setSelected(s.id); }, list.reload); }}>
            <h4>New skill</h4>
            <label>Name<input required minLength={3} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label>Description<input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
            <label>Instructions<textarea rows={4} value={form.instructions} onChange={(e) => setForm({ ...form, instructions: e.target.value })} /></label>
            <label>Workflow (capability steps)<textarea rows={2} value={form.workflow} onChange={(e) => setForm({ ...form, workflow: e.target.value })} /></label>
            <button className="btn" disabled={act.busy}>Create</button>
          </form>
          <form className="form" onSubmit={(e) => { e.preventDefault(); act.run(async () => { const s = await engine.importSkill(md, "owner upload"); setSelected(s.id); setMd(""); }, list.reload); }}>
            <h4>Import SKILL.md</h4>
            <label>SKILL.md content<textarea rows={8} value={md} onChange={(e) => setMd(e.target.value)} spellCheck={false} /></label>
            <button className="btn" disabled={act.busy || md.length < 10}>Import (untrusted)</button>
          </form>
        </div>
      )}
      <ActionError error={act.error} />
      {selected && <SkillDetail id={selected} agentId={agentId} onChange={list.reload} />}
    </Panel>
  );
}

function SkillDetail({ id, agentId, onChange }: { id: string; agentId: string; onChange: () => void }) {
  const { can } = useAuth();
  const s = useAsync(() => engine.skill(id), [id]);
  const act = useAction();
  const [result, setResult] = useState<{ ok: boolean; issues: string[]; warnings: string[] }>();
  const refresh = () => { s.reload(); onChange(); };
  if (s.error) return <ErrorNote error={s.error} />;
  if (!s.data) return <p className="hint">Loading…</p>;
  const d: Skill = s.data;
  const current = d.versions?.find((v) => v.version === d.current_version);
  return (
    <div className="subpanel">
      <h3>{d.name} <S s={d.status} /> <S s={d.trust} /></h3>
      <div className="row-actions">
        {can("skills:write") && <button className="btn" disabled={act.busy} onClick={() => act.run(async () => setResult(await engine.validateSkill(d.id)), refresh)}>Validate</button>}
        {can("skills:write") && agentId && d.status === "validated" && (
          d.assigned_agents?.includes(agentId)
            ? <button className="btn" onClick={() => act.run(() => engine.unassignSkill(d.id, agentId), refresh)}>Unassign from agent</button>
            : <button className="btn primary" onClick={() => act.run(() => engine.assignSkill(d.id, agentId), refresh)}>Assign to agent</button>
        )}
        {can("skills:trust") && d.trust === "untrusted" && <button className="btn" onClick={() => act.run(() => engine.trustSkill(d.id, "reviewed"), refresh)}>Mark reviewed</button>}
        {can("skills:write") && d.status !== "disabled" && <button className="btn danger" onClick={() => act.run(() => engine.skillStatus(d.id, "disabled"), refresh)}>Disable</button>}
        <button className="btn ghost" onClick={() => act.run(() => engine.exportSkill(d))}>Export SKILL.md</button>
      </div>
      <ActionError error={act.error} />
      {result && (
        <ul className="truth-list">
          {result.issues.map((i) => <li key={i}><Badge tone="bad">issue</Badge> {i}</li>)}
          {result.warnings.map((w) => <li key={w}><Badge tone="warn">warning</Badge> {w}</li>)}
          {result.ok && !result.warnings.length && <li><Badge tone="ok">valid</Badge></li>}
        </ul>
      )}
      <Pre>{current?.instructions ?? ""}</Pre>
      <h4>Versions</h4>
      <ul className="truth-list">
        {(d.versions ?? []).map((v) => (
          <li key={v.version}>v{v.version} — {v.change_note}
            {can("skills:write") && v.version !== d.current_version && <button className="btn small" onClick={() => act.run(() => engine.rollbackSkill(d.id, v.version), refresh)}>Roll back</button>}
          </li>
        ))}
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------ container

export function CapabilityLab() {
  const [section, setSection] = useState<LabSection>("tool-fabricator");
  const [agentId, setAgentId] = useState("");
  return (
    <div className="grid">
      <Panel title="Capability laboratory" className="span-2">
        <EngineStatusBar />
        <div className="config-grid"><AgentPicker value={agentId} onChange={setAgentId} label="Agent (lead / scope)" /></div>
        <div className="row-actions" role="tablist" aria-label="lab sections">
          {LAB_SECTIONS.map(([id, label]) => (
            <button key={id} role="tab" aria-selected={section === id} className={`btn small ${section === id ? "primary" : "ghost"}`} onClick={() => setSection(id)}>
              {label}
            </button>
          ))}
        </div>
      </Panel>
      {section === "tool-fabricator" && <ToolFabricator agentId={agentId} />}
      {section === "technology-scanner" && <TechnologyScanner agentId={agentId} />}
      {section === "api-connector" && <ApiConnector agentId={agentId} />}
      {section === "research-reactor" && <ResearchReactor agentId={agentId} />}
      {section === "neural-architect" && <NeuralArchitect agentId={agentId} />}
      {section === "invention-engine" && <InventionEngine />}
      {section === "universal-archive" && <UniversalArchive agentId={agentId} />}
      {section === "skill-injector" && <SkillInjector agentId={agentId} />}
    </div>
  );
}
