import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { api } from "../api/client";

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

describe("agent management center", () => {
  it("lists agents and opens a profile that states when the agent cannot reason", async () => {
    backend(["agents:read", "agents:control", "agents:chat", "memories:read"]);
    window.location.hash = "/agents";
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "ORION C-63" }));
    expect(await screen.findByText("No AI provider is assigned")).toBeTruthy();
    expect(screen.getAllByText("1h 1m").length).toBe(2); // table + profile
    expect(screen.getByRole("button", { name: "Run one cycle" })).toBeTruthy();
  });

  it("run cycle calls the real endpoint", async () => {
    const calls: string[] = [];
    backend(["agents:read", "agents:control"], {
      [`/api/v1/agents/${AGENT.id}/cycles`]: (url: string, init?: RequestInit) => {
        calls.push(`${init?.method ?? "GET"} ${url}`);
        return init?.method === "POST" ? { job: { id: "j1", status: "queued" } } : [];
      },
    });
    window.location.hash = "/agents";
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "ORION C-63" }));
    fireEvent.click(await screen.findByRole("button", { name: "Run one cycle" }));
    await waitFor(() => expect(calls.some((c) => c.startsWith("POST") && c.endsWith("/cycles"))).toBe(true));
  });

  it("emergency stop requires a reason and permission", async () => {
    const stop = vi.fn(() => ({ paused_agent_ids: [], cancelled_jobs: 0 }));
    backend(["agents:read", "system:emergency_stop"], { "/api/v1/admin/emergency-stop": stop });
    window.location.hash = "/agents";
    render(<App />);
    const button = await screen.findByRole("button", { name: "GLOBAL EMERGENCY STOP" });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Emergency stop reason"), { target: { value: "test" } });
    fireEvent.click(button);
    await waitFor(() => expect(stop).toHaveBeenCalled());
  });

  it("viewers get no control buttons", async () => {
    backend(["agents:read"]);
    window.location.hash = "/agents";
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "ORION C-63" }));
    expect(await screen.findByText(/do not have permission to control/i)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "GLOBAL EMERGENCY STOP" })).toBeNull();
  });
});

describe("genesis laboratory", () => {
  it("is available and states plainly when no AI provider exists", async () => {
    backend(["agents:read", "agents:write", "providers:read", "providers:write"]);
    window.location.hash = "/laboratory";
    render(<App />);
    expect(await screen.findByText("Genesis Tank — create agent")).toBeTruthy();
    expect(await screen.findByText(/No AI provider configured/)).toBeTruthy();
    expect(screen.getAllByText("Planned").length).toBeGreaterThan(0);
  });

  it("genesis tank creates an agent with a generated name when left empty", async () => {
    let posted: Record<string, unknown> | undefined;
    backend(["agents:read", "agents:write", "providers:read"], {
      "/api/v1/agents": (_url: string, init?: RequestInit) => {
        if (init?.method === "POST") {
          posted = JSON.parse(String(init.body));
          return AGENT;
        }
        return [AGENT];
      },
    });
    window.location.hash = "/laboratory";
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Create agent" }));
    await waitFor(() => expect(posted).toBeTruthy());
    expect(posted!.name).toBeNull();
    expect(posted!.is_intelligent).toBe(true);
    expect(posted!.provider_id).toBeNull();
  });
});

describe("client", () => {
  it("builds agent filter queries and skips empty values", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("[]", { status: 200 }));
    await api.listAgents({ q: "orion", species: "", state: "idle" });
    expect(String(spy.mock.calls[0][0])).toBe("/api/v1/agents?q=orion&state=idle");
  });
});
