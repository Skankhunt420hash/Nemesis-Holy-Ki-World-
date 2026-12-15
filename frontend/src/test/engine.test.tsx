import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App } from "../App";

const AGENT = {
  id: "a1a1a1a1-0000-0000-0000-000000000001",
  name: "ORION C-63",
  name_generated: false,
  species: "human",
  is_intelligent: true,
  lifecycle_state: "idle",
  schedule_status: "inactive",
  home_world_id: null,
  dimension_id: null,
  workspace_ref: "workspace/a1",
  specialization: "entrepreneur",
  potential_specializations: [],
  provider_id: null,
  model_name: null,
  performance_mode: "eco",
  custom_limits: {},
  autonomy_enabled: false,
  autonomy_interval_seconds: null,
  next_run_at: null,
  parent_agent_id: null,
  generation: 0,
  cycles_completed: 0,
  cycles_failed: 0,
  created_at: "",
  updated_at: "",
  digital_age_seconds: 3700,
  identity: null,
};

const SCHEDULER = {
  settings: { autonomy_enabled: false, max_concurrent: 1, emergency_stop: false },
  limits: { global_max_concurrent_cycles: 2, tick_seconds: 5 },
  jobs: {},
  autonomous_agents: 0,
  global_budget: { max_model_calls: 1000, used_model_calls: 0, max_tokens: 1, used_tokens: 0 },
  worker_note: "Cycles execute only while a scheduler worker process is running.",
};

type Handler = (url: string, init?: RequestInit) => unknown;

function backend(permissions: string[], extra: Record<string, unknown | Handler> = {}) {
  sessionStorage.setItem("nemesis.session", "tok");
  const routes: Record<string, unknown | Handler> = {
    "/api/v1/system/health": { status: "ok" },
    "/api/v1/auth/me": {
      user: { id: "u1", username: "elij", email: null, role: "owner", is_active: true, created_at: "", last_login_at: null },
      permissions,
    },
    "/api/v1/scheduler": SCHEDULER,
    [`/api/v1/agents/${AGENT.id}/reasoning`]: { can_reason: false, reason: "No AI provider is assigned" },
    [`/api/v1/agents/${AGENT.id}/metrics`]: {
      cycles_completed: 0, cycles_failed: 0, cycles_total: 0, model_calls_total: 0, tokens_total: 0, avg_cycle_ms: 0,
      memories: 1, goals_active: 0, goals_completed: 0, capability_requests_open: 0, improvement_proposals: 0, digital_age_seconds: 3700,
    },
    [`/api/v1/agents/${AGENT.id}/budget`]: {
      max_model_calls: 60, used_model_calls: 0, max_tokens: 150000, used_tokens: 0, max_capability_calls: 200,
      used_capability_calls: 0, used_runtime_seconds: 0, period_started_at: "",
    },
    [`/api/v1/agents/${AGENT.id}`]: AGENT,
    "/api/v1/agents": [AGENT],
    "/api/v1/providers": [],
    "/api/v1/worlds": [],
    "/api/v1/genesis/species": { presets: { human: "Human", robot: "Robot", cow: "Intelligent cow" } },
    ...extra,
  };
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const path = url.split("?")[0];
    const key = Object.keys(routes).sort((a, b) => b.length - a.length).find((k) => path === k || path.startsWith(`${k}?`))
      ?? Object.keys(routes).sort((a, b) => b.length - a.length).find((k) => path.startsWith(k));
    if (!key) return new Response(JSON.stringify({ error: { code: "not_found", message: "nf" } }), { status: 404 });
    const value = routes[key];
    const body = typeof value === "function" ? (value as Handler)(url, init) : value;
    return new Response(JSON.stringify(body), { status: 200 });
  });
}


const STATUS = {
  sandbox: { ok: false, reason: "Sandbox execution is disabled (NEMESIS_SANDBOX_ENABLED=false)" },
  web_research: { enabled: false, providers: [], configured_providers: [] },
  integrations: [{ kind: "openhands", configured: false, enabled: false, verification_status: "not_configured", detail: "" }],
  plugins: { core: "0.3.0" },
  limits: {},
};

const CAP = {
  id: "web.search", name: "Web search", description: "Real web search", version: "0.3.0", category: "web_research",
  availability: "unavailable", availability_reason: "Web research is disabled", required_permissions: ["web.read_public"],
  risk_level: "low", requires_network: true, requires_sandbox: false, requires_owner_authorization: false, is_paid: false,
  source: "core", trust_status: "internal", license: "Apache-2.0", timeout_seconds: 60, supports_cancellation: true,
  usage_count: 0, error_count: 0, admin_suspended: false, last_error: null, input_schema: {}, provenance: {},
};

const LAB = {
  "/api/v1/system/capability-engine": STATUS,
  "/api/v1/forge/projects": [],
  "/api/v1/capabilities": { plugins: { core: "0.3.0" }, categories: ["web_research"], capabilities: [CAP] },
  "/api/v1/model-routes": { routes: [], task_kinds: ["planning", "coding"] },
  "/api/v1/model-benchmarks": { suite: "nb-1", cases: [{ id: "x", dimension: "safety" }], runs: [] },
  "/api/v1/skills": [],
  "/api/v1/acquisitions": [],
  "/api/v1/integrations": { integrations: [], matrix: [] },
  "/api/v1/research": [],
  "/api/v1/artifacts": { total: 0, items: [], usage_bytes: 0 },
};

const OWNER = ["agents:read", "agents:write", "providers:read", "providers:write", "capabilities:read", "capabilities:run",
  "capabilities:manage", "forge:write", "forge:register", "skills:write", "skills:trust", "acquisition:write",
  "integrations:read", "integrations:write", "artifacts:read", "artifacts:manage", "authorizations:decide", "policies:write", "workspaces:write"];

async function openLab(section?: string) {
  window.location.hash = "/laboratory";
  render(<App />);
  const tabs = await screen.findByRole("tablist", { name: "lab sections" });
  if (section) fireEvent.click(within(tabs).getByRole("tab", { name: section }));
  return tabs;
}

describe("capability laboratory", () => {
  it("shows all eight machines and the real sandbox status", async () => {
    backend(OWNER, LAB);
    const tabs = await openLab();
    for (const name of ["Tool Fabricator", "Technology Scanner", "API Connector", "Research Reactor", "Neural Architect",
      "Invention Engine", "Universal Archive", "Skill Injector"]) {
      expect(within(tabs).getByRole("tab", { name })).toBeTruthy();
    }
    expect(await screen.findByText(/NEMESIS_SANDBOX_ENABLED=false/)).toBeTruthy();
  });

  it("tool fabricator posts parsed schemas and owner test cases", async () => {
    let posted: Record<string, unknown> | undefined;
    backend(OWNER, {
      ...LAB,
      "/api/v1/forge/projects": (_u: string, init?: RequestInit) => {
        if (init?.method === "POST") { posted = JSON.parse(String(init.body)); return { id: "p1", kind: "tool", name: "csv stats", status: "draft" }; }
        return [];
      },
    });
    await openLab();
    const summary = await screen.findByText(/New tool project/);
    fireEvent.click(summary);
    const form = within(summary.closest("details") as HTMLElement);
    fireEvent.change(form.getByLabelText("Name"), { target: { value: "csv stats" } });
    fireEvent.change(form.getByLabelText("Objective"), { target: { value: "Compute statistics for CSV columns" } });
    fireEvent.click(form.getByRole("button", { name: "Create project" }));
    await waitFor(() => expect(posted).toBeTruthy());
    expect((posted!.input_schema as { type: string }).type).toBe("object");
    expect(Array.isArray(posted!.test_cases)).toBe(true);
    expect(posted!.kind).toBe("tool");
  });

  it("rejects invalid JSON instead of sending it", async () => {
    const post = vi.fn(() => ({}));
    backend(OWNER, { ...LAB, "/api/v1/forge/projects": (_u: string, init?: RequestInit) => (init?.method === "POST" ? post() : []) });
    await openLab();
    const summary = await screen.findByText(/New tool project/);
    fireEvent.click(summary);
    const form = within(summary.closest("details") as HTMLElement);
    fireEvent.change(form.getByLabelText("Name"), { target: { value: "bad" } });
    fireEvent.change(form.getByLabelText("Objective"), { target: { value: "Something long enough" } });
    fireEvent.change(form.getByLabelText("Test cases (owner-written)"), { target: { value: "{not json" } });
    fireEvent.click(form.getByRole("button", { name: "Create project" }));
    expect(await screen.findByText(/Test cases is not valid JSON/)).toBeTruthy();
    expect(post).not.toHaveBeenCalled();
  });

  it("invention engine shows why a capability is unavailable and suspends it", async () => {
    const suspend = vi.fn((_u: string, init?: RequestInit) => ({ ...CAP, admin_suspended: JSON.parse(String(init?.body)).suspended }));
    backend(OWNER, { ...LAB, "/api/v1/capabilities/web.search/suspend": suspend });
    await openLab("Invention Engine");
    fireEvent.click(await screen.findByRole("button", { name: "web.search" }));
    expect(await screen.findByText(/Web research is disabled/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Suspend" }));
    await waitFor(() => expect(suspend).toHaveBeenCalled());
  });

  it("neural architect never shows scores without a real run", async () => {
    backend(OWNER, LAB);
    await openLab("Neural Architect");
    expect(await screen.findByText(/No benchmark has been run/)).toBeTruthy();
  });

  it("skill injector imports SKILL.md as untrusted", async () => {
    let body: Record<string, unknown> | undefined;
    backend(OWNER, {
      ...LAB,
      "/api/v1/skills/import": (_u: string, init?: RequestInit) => {
        body = JSON.parse(String(init?.body));
        return { id: "s1", slug: "x", name: "x", status: "draft", trust: "untrusted", current_version: 1, usage_count: 0 };
      },
    });
    await openLab("Skill Injector");
    fireEvent.change(await screen.findByLabelText("SKILL.md content"), { target: { value: "---\nname: x\n---\nDo things" } });
    fireEvent.click(screen.getByRole("button", { name: "Import (untrusted)" }));
    await waitFor(() => expect(body?.skill_md).toContain("name: x"));
  });

  it("viewers see no write controls", async () => {
    backend(["agents:read", "providers:read", "capabilities:read", "integrations:read", "artifacts:read"], LAB);
    await openLab();
    await screen.findByText(/No tool projects yet/);
    expect(screen.queryByText(/New tool project/)).toBeNull();
  });
});

describe("agent capability profile", () => {
  it("approves a restricted authorization request once", async () => {
    const decide = vi.fn((_u: string, init?: RequestInit) => ({ ...JSON.parse(String(init?.body)), id: "r1", status: "approved", job_id: "job12345" }));
    backend(OWNER, {
      ...LAB,
      [`/api/v1/agents/${AGENT.id}/capability-status`]: [{ id: "web.search", name: "Web search", category: "web_research", status: "unavailable", detail: "Web research is disabled", source: "core", risk_level: "low" }],
      [`/api/v1/agents/${AGENT.id}/autonomy-policy`]: { policy: null },
      "/api/v1/autonomy-policies": { policies: [], agent_permissions: {}, restricted_scopes: {} },
      "/api/v1/authorizations/r1/decision": decide,
      "/api/v1/authorizations": [{ id: "r1", agent_id: AGENT.id, capability_key: "openhands.submit_task", arguments: { task: "x" }, reason: "build", restricted_scope: "external.execution", status: "pending", decision_note: "", execution_id: null, created_at: "" }],
    });
    window.location.hash = "/agents";
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "ORION C-63" }));
    fireEvent.click(await screen.findByRole("tab", { name: "capabilities" }));
    expect(await screen.findByText(/none — agent may not use capabilities/)).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: "Approve & execute once" }));
    await waitFor(() => expect(decide).toHaveBeenCalled());
    expect(await screen.findByText(/queued as job job12345/)).toBeTruthy();
  });
});
