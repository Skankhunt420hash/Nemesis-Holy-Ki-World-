import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api/client";
import { GOAL_CATEGORIES, MEMORY_KINDS, PERFORMANCE_MODES, type DNA, type ProviderTest } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { ActionError, AgentControls, AgentPicker, formatAge, KeyValues, StateBadge, useAction } from "../components/agent";
import { Badge, Empty, ErrorNote, Panel } from "../components/ui";
import { useAsync } from "../useAsync";
import { Evolution, Memories } from "./Agents";

/** Lab machines that exist in the roadmap but have no backend capability yet. */
const PLANNED_MACHINES = [
  ["Holographic body sculptor", "Phase 13-15 (3D world)"],
  ["Capability forge", "Phase 03+ (new real capabilities)"],
  ["Knowledge injector (web research)", "Phase 03+"],
  ["Mass incubation array", "Phase 21"],
];

const ORIENTATIONS = [
  "curiosity",
  "creativity",
  "analytical_orientation",
  "research_orientation",
  "entrepreneurial_orientation",
  "leadership_orientation",
];

export function GenesisLab() {
  const [agentId, setAgentId] = useState("");
  const [tick, setTick] = useState(0);
  const bump = () => setTick((t) => t + 1);
  return (
    <div className="grid">
      <Panel title="Genesis Laboratory" className="span-2">
        <p className="hint">
          Every machine below is bound to a real backend operation. Agents reason only through a configured AI model; without one, they
          are stored but cannot think. Nothing here simulates intelligence.
        </p>
        <div className="config-grid">
          <AgentPicker key={tick} value={agentId} onChange={setAgentId} label="Agent on the lab table" />
        </div>
      </Panel>
      <GenesisTank onCreated={(id) => { bump(); setAgentId(id); }} />
      <NeuralBrainConsole />
      {agentId ? (
        <>
          <DNAEditor agentId={agentId} />
          <CloneChamber agentId={agentId} onCloned={(id) => { bump(); setAgentId(id); }} />
          <IntelligenceScanner agentId={agentId} />
          <LifeSupport agentId={agentId} />
          <MemoryScanner agentId={agentId} />
          <EvolutionMonitor agentId={agentId} />
        </>
      ) : (
        <Panel title="Agent machines">
          <Empty>Select an agent above to use the DNA Editor, Clone Chamber, scanners, Evolution Monitor and Life Support.</Empty>
        </Panel>
      )}
      <Panel title="Other lab machines" className="span-2">
        <ul className="truth-list">
          {PLANNED_MACHINES.map(([name, phase]) => (
            <li key={name}>
              <Badge tone="violet">Planned</Badge> {name} <span className="hint">— {phase}</span>
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  );
}

// ------------------------------------------------------------------ Genesis Tank

function GenesisTank({ onCreated }: { onCreated: (id: string) => void }) {
  const { can } = useAuth();
  const species = useAsync(() => api.species());
  const providers = useAsync(() => api.providers());
  const worlds = useAsync(() => api.listWorlds());
  const act = useAction();
  const [form, setForm] = useState({
    name: "", species: "human", intelligent: true, world: "", specialization: "generalist", provider: "", model: "",
    mode: "eco", goal: "", category: "research", biography: "", interests: "",
  });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  if (!can("agents:write")) return <Panel title="Genesis Tank"><p className="hint">Requires operator role.</p></Panel>;

  async function create(e: FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = {
      name: form.name.trim() || null,
      species: form.species,
      is_intelligent: form.intelligent,
      home_world_id: form.world || null,
      identity: { biography: form.biography, interests: form.interests.split(",").map((s) => s.trim()).filter(Boolean) },
    };
    if (form.intelligent) {
      Object.assign(body, {
        specialization: form.specialization || "generalist",
        provider_id: form.provider || null,
        model_name: form.model || null,
        performance_mode: form.mode,
        goals: form.goal.trim() ? [{ title: form.goal.trim(), category: form.category }] : [],
      });
    }
    await act.run(async () => {
      const agent = await api.createAgent(body);
      onCreated(agent.id);
      setForm({ ...form, name: "", goal: "" });
    });
  }

  return (
    <Panel title="Genesis Tank — create agent">
      <form className="form" onSubmit={create}>
        <label>
          Name <span className="hint">(empty = generated)</span>
          <input value={form.name} maxLength={120} onChange={set("name")} />
        </label>
        <label>
          Species
          <select value={form.species} onChange={set("species")}>
            {Object.entries(species.data?.presets ?? { human: "Human" }).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label>
          Kind
          <select value={form.intelligent ? "agent" : "creature"}
            onChange={(e) => setForm({ ...form, intelligent: e.target.value === "agent" })}>
            <option value="agent">Intelligent agent (AI runtime)</option>
            <option value="creature">Ordinary simulated creature (no AI)</option>
          </select>
        </label>
        <label>
          World <span className="hint">(primary dimension)</span>
          <select value={form.world} onChange={set("world")}>
            <option value="">none</option>
            {worlds.data?.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>
        </label>
        {form.intelligent && (
          <>
            <label>
              Specialization
              <input value={form.specialization} maxLength={120} onChange={set("specialization")} />
            </label>
            <label>
              AI provider
              <select value={form.provider} onChange={set("provider")}>
                <option value="">none — agent cannot reason yet</option>
                {providers.data?.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.status})
                  </option>
                ))}
              </select>
            </label>
            <label>
              Model <span className="hint">(empty = provider default)</span>
              <input value={form.model} maxLength={200} onChange={set("model")} />
            </label>
            <label>
              Performance mode
              <select value={form.mode} onChange={set("mode")}>
                {PERFORMANCE_MODES.filter((m) => m !== "custom").map((m) => (
                  <option key={m}>{m}</option>
                ))}
              </select>
            </label>
            <label>
              Initial goal
              <input value={form.goal} maxLength={200} onChange={set("goal")} placeholder="optional" />
            </label>
            <label>
              Goal category
              <select value={form.category} onChange={set("category")}>
                {GOAL_CATEGORIES.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            </label>
          </>
        )}
        <label>
          Biography
          <textarea value={form.biography} maxLength={10000} rows={2} onChange={set("biography")} />
        </label>
        <label>
          Interests <span className="hint">(comma separated)</span>
          <input value={form.interests} onChange={set("interests")} />
        </label>
        <button className="btn primary" disabled={act.busy}>Create agent</button>
      </form>
      <ActionError error={act.error} />
    </Panel>
  );
}

// ------------------------------------------------------------------ Neural Brain Console

function NeuralBrainConsole() {
  const { can } = useAuth();
  const providers = useAsync(() => api.providers());
  const act = useAction();
  const [tests, setTests] = useState<Record<string, ProviderTest>>({});
  const [form, setForm] = useState({
    name: "local-llm", kind: "openai_compatible", base_url: "http://127.0.0.1:8081/v1", default_model: "",
    structured_output: "json_schema", api_key_env: "",
  });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  if (!can("providers:read")) return <Panel title="Neural Brain Console"><p className="hint">Requires operator role.</p></Panel>;

  return (
    <Panel title="Neural Brain Console — AI providers">
      <ErrorNote error={providers.error} />
      {providers.data?.length === 0 && <Empty>No AI provider configured. Agents cannot reason until one is added.</Empty>}
      <ul className="truth-list">
        {providers.data?.map((p) => (
          <li key={p.id}>
            <Badge tone={p.status === "available" ? "ok" : p.status === "unknown" ? "neutral" : "bad"}>{p.status}</Badge>{" "}
            <strong>{p.name}</strong> <span className="hint">{p.kind} · {p.base_url} · model {p.default_model ?? "—"}</span>
            {p.is_paid && <Badge tone="warn">paid</Badge>}
            <div className="hint">
              {p.total_requests} requests · {p.total_input_tokens + p.total_output_tokens} tokens
              {p.last_latency_ms != null && ` · last ${p.last_latency_ms} ms`}
              {p.last_error && ` · last error: ${p.last_error}`}
            </div>
            {can("providers:write") && (
              <button className="btn ghost small" disabled={act.busy}
                onClick={() => act.run(async () => {
                  const r = await api.testProvider(p.id);
                  setTests((t) => ({ ...t, [p.id]: r }));
                }, providers.reload)}>
                Test connection
              </button>
            )}
            {tests[p.id] && (
              <div className={tests[p.id].completion_ok ? "ok-note" : "error-note"}>
                {tests[p.id].completion_ok
                  ? `OK · ${tests[p.id].model} answered "${tests[p.id].sample}" in ${tests[p.id].latency_ms} ms · models: ${tests[p.id].models.join(", ")}`
                  : `Failed: ${tests[p.id].error_code} ${tests[p.id].error ?? ""}`}
              </div>
            )}
          </li>
        ))}
      </ul>
      {can("providers:write") && (
        <form className="form" onSubmit={(e) => {
          e.preventDefault();
          act.run(() => api.createProvider({ ...form, default_model: form.default_model || null, api_key_env: form.api_key_env || null }),
            providers.reload);
        }}>
          <label>
            Name
            <input value={form.name} onChange={set("name")} required maxLength={80} />
          </label>
          <label>
            Kind
            <select value={form.kind} onChange={set("kind")}>
              <option value="openai_compatible">OpenAI-compatible (llama.cpp, vLLM, LM Studio…)</option>
              <option value="ollama">Ollama</option>
            </select>
          </label>
          <label>
            Base URL
            <input value={form.base_url} onChange={set("base_url")} required maxLength={500} />
          </label>
          <label>
            Default model
            <input value={form.default_model} onChange={set("default_model")} maxLength={200} />
          </label>
          <label>
            Structured output
            <select value={form.structured_output} onChange={set("structured_output")}>
              <option value="json_schema">json_schema (OpenAI style)</option>
              <option value="json_object_schema">json_object + schema (llama-cpp-python)</option>
              <option value="prompt_only">prompt only (validated)</option>
            </select>
          </label>
          <label>
            API key env var <span className="hint">(name only, must start with NEMESIS_PROVIDER_)</span>
            <input value={form.api_key_env} onChange={set("api_key_env")} pattern="NEMESIS_PROVIDER_[A-Z0-9_]+" />
          </label>
          <button className="btn primary small" disabled={act.busy}>Add provider</button>
        </form>
      )}
      <ActionError error={act.error} />
    </Panel>
  );
}

// ------------------------------------------------------------------ DNA Editor

function DNAEditor({ agentId }: { agentId: string }) {
  const { can } = useAuth();
  const current = useAsync(() => api.dna(agentId), [agentId]);
  const history = useAsync(() => api.dnaHistory(agentId), [agentId]);
  const [draft, setDraft] = useState<DNA>({});
  const [note, setNote] = useState("");
  const [doc, setDoc] = useState("");
  const act = useAction();
  useEffect(() => {
    if (current.data) setDraft(current.data.traits);
  }, [current.data]);
  const reload = () => {
    current.reload();
    history.reload();
  };
  return (
    <Panel title="DNA Editor">
      <ErrorNote error={current.error} />
      {current.data && (
        <form className="form" onSubmit={(e) => { e.preventDefault(); act.run(() => api.saveDna(agentId, draft, note), reload); }}>
          <p className="hint">
            Version {current.data.version} ({current.data.source}). Orientations are preferences that shape prompts — never artificial
            weaknesses.
          </p>
          {ORIENTATIONS.map((k) => (
            <label key={k}>
              {k.replace(/_/g, " ")}: {Number(draft[k] ?? 0.5).toFixed(2)}
              <input type="range" min={0} max={1} step={0.05} value={Number(draft[k] ?? 0.5)} disabled={!can("agents:write")}
                onChange={(e) => setDraft({ ...draft, [k]: Number(e.target.value) })} />
            </label>
          ))}
          <label>
            Professional interests <span className="hint">(comma separated)</span>
            <input value={((draft.professional_interests as string[]) ?? []).join(", ")} disabled={!can("agents:write")}
              onChange={(e) => setDraft({ ...draft, professional_interests: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })} />
          </label>
          <label>
            Long-term ambitions <span className="hint">(comma separated)</span>
            <input value={((draft.long_term_ambitions as string[]) ?? []).join(", ")} disabled={!can("agents:write")}
              onChange={(e) => setDraft({ ...draft, long_term_ambitions: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })} />
          </label>
          {can("agents:write") && (
            <>
              <label>
                Change note
                <input value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} />
              </label>
              <button className="btn primary small" disabled={act.busy}>Save new DNA version</button>
            </>
          )}
        </form>
      )}
      <p className="hint">History: {history.data?.map((h) => `v${h.version} (${h.source})`).join(" → ")}</p>
      <div className="row-actions">
        <button className="btn ghost small" onClick={() => act.run(async () => setDoc(JSON.stringify(await api.exportDna(agentId), null, 2)))}>
          Export
        </button>
        {can("agents:write") && (
          <button className="btn ghost small" disabled={!doc.trim()}
            onClick={() => act.run(async () => api.importDna(agentId, JSON.parse(doc)), reload)}>
            Import JSON below
          </button>
        )}
      </div>
      <textarea aria-label="DNA document" rows={4} value={doc} onChange={(e) => setDoc(e.target.value)} />
      <ActionError error={act.error} />
    </Panel>
  );
}

// ------------------------------------------------------------------ Clone Chamber

function CloneChamber({ agentId, onCloned }: { agentId: string; onCloned: (id: string) => void }) {
  const { can } = useAuth();
  const act = useAction();
  const [name, setName] = useState("");
  const [kinds, setKinds] = useState<string[]>(["semantic", "procedural"]);
  const [opts, setOpts] = useState({ include_dna: true, include_personality: true, include_appearance: true, include_goals: false });
  if (!can("agents:control")) return <Panel title="Clone Chamber"><p className="hint">Requires operator role.</p></Panel>;
  const toggle = (k: string) => setKinds(kinds.includes(k) ? kinds.filter((x) => x !== k) : [...kinds, k]);
  return (
    <Panel title="Clone Chamber">
      <form className="form" onSubmit={(e) => {
        e.preventDefault();
        act.run(async () => onCloned((await api.clone(agentId, { name: name || null, memory_kinds: kinds, ...opts })).id));
      }}>
        <label>
          Clone name <span className="hint">(optional)</span>
          <input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
        </label>
        <fieldset>
          <legend>Inherit</legend>
          {(Object.keys(opts) as (keyof typeof opts)[]).map((k) => (
            <label key={k}>
              <input type="checkbox" checked={opts[k]} onChange={() => setOpts({ ...opts, [k]: !opts[k] })} /> {k.replace("include_", "")}
            </label>
          ))}
        </fieldset>
        <fieldset>
          <legend>Memory kinds to copy (confidential memories are never copied)</legend>
          {MEMORY_KINDS.map((k) => (
            <label key={k}>
              <input type="checkbox" checked={kinds.includes(k)} onChange={() => toggle(k)} /> {k}
            </label>
          ))}
        </fieldset>
        <button className="btn primary small" disabled={act.busy}>Clone agent</button>
      </form>
      <p className="hint">
        Clones get a new identity, a fresh budget and autonomy off. Secrets and elevated permissions are never copied; generation and
        per-agent clone limits apply.
      </p>
      <ActionError error={act.error} />
    </Panel>
  );
}

// ------------------------------------------------------------------ Scanners & life support

function IntelligenceScanner({ agentId }: { agentId: string }) {
  const agent = useAsync(() => api.getAgent(agentId), [agentId]);
  const reasoning = useAsync(() => api.reasoning(agentId), [agentId]);
  const metrics = useAsync(() => api.metrics(agentId), [agentId]);
  const cycles = useAsync(() => api.cycles(agentId), [agentId]);
  const last = cycles.data?.[0];
  return (
    <Panel title="Intelligence Scanner" actions={<button className="btn ghost small" onClick={() => { cycles.reload(); metrics.reload(); agent.reload(); }}>Scan</button>}>
      {agent.data && metrics.data && (
        <KeyValues
          items={[
            ["Agent", `${agent.data.name} · ${agent.data.species} · ${agent.data.specialization}`],
            ["State", <StateBadge key="s" state={agent.data.lifecycle_state} />],
            ["Reasoning", reasoning.data?.can_reason ? `${reasoning.data.provider} · ${reasoning.data.model}` : reasoning.data?.reason ?? "…"],
            ["Digital age", formatAge(metrics.data.digital_age_seconds)],
            ["Cycles", `${metrics.data.cycles_completed} completed · ${metrics.data.cycles_failed} failed`],
            ["Avg cycle", `${metrics.data.avg_cycle_ms} ms (measured)`],
            ["Model usage", `${metrics.data.model_calls_total} calls · ${metrics.data.tokens_total} tokens`],
            ["Last cycle", last ? `${last.status}: ${last.summary || last.error}` : "none"],
          ]}
        />
      )}
      <p className="hint">Figures are measured from recorded cycles; no intelligence score is invented.</p>
    </Panel>
  );
}

function LifeSupport({ agentId }: { agentId: string }) {
  const { can } = useAuth();
  const agent = useAsync(() => api.getAgent(agentId), [agentId]);
  const budget = useAsync(() => api.budget(agentId), [agentId]);
  const act = useAction();
  const [limits, setLimits] = useState({ daily_model_calls: 0, daily_tokens: 0, daily_capability_calls: 0 });
  useEffect(() => {
    if (budget.data)
      setLimits({ daily_model_calls: budget.data.max_model_calls, daily_tokens: budget.data.max_tokens,
        daily_capability_calls: budget.data.max_capability_calls });
  }, [budget.data]);
  const reload = () => {
    agent.reload();
    budget.reload();
  };
  return (
    <Panel title="Life Support Console">
      {agent.data && <AgentControls agent={agent.data} onChange={reload} />}
      {budget.data && (
        <p className="hint">
          Used this period: {budget.data.used_model_calls} calls · {budget.data.used_tokens} tokens · {budget.data.used_capability_calls}{" "}
          capability calls · {budget.data.used_runtime_seconds}s runtime
        </p>
      )}
      {can("agents:control") && (
        <form className="config-grid" onSubmit={(e) => { e.preventDefault(); act.run(() => api.setBudget(agentId, limits), reload); }}>
          {(Object.keys(limits) as (keyof typeof limits)[]).map((k) => (
            <label key={k}>
              {k.replace(/_/g, " ")}
              <input type="number" min={0} value={limits[k]} onChange={(e) => setLimits({ ...limits, [k]: Number(e.target.value) })} />
            </label>
          ))}
          <button className="btn ghost small" disabled={act.busy}>Set budget</button>
        </form>
      )}
      <ActionError error={act.error} />
    </Panel>
  );
}

function MemoryScanner({ agentId }: { agentId: string }) {
  const agent = useAsync(() => api.getAgent(agentId), [agentId]);
  return <Panel title="Memory Scanner">{agent.data && <Memories agent={agent.data} />}</Panel>;
}

function EvolutionMonitor({ agentId }: { agentId: string }) {
  const agent = useAsync(() => api.getAgent(agentId), [agentId]);
  return <Panel title="Evolution Monitor">{agent.data && <Evolution agent={agent.data} />}</Panel>;
}
