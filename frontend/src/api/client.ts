import type {
  Agent,
  AgentMetrics,
  AgentTask,
  Budget,
  CapabilityInfo,
  CapabilityRequestItem,
  ChatMessage,
  Conversation,
  Cycle,
  DNA,
  DNAVersion,
  Goal,
  ImprovementProposal,
  Lineage,
  Memory,
  Provider,
  ProviderTest,
  Reasoning,
  SchedulerStatus,
  Health,
  LoginResponse,
  MeResponse,
  Portal,
  Readiness,
  SystemEvent,
  SystemSettings,
  VersionInfo,
  World,
  WorldConfig,
  WorldSummary,
} from "./types";

const TOKEN_KEY = "nemesis.session";
const BASE = "/api/v1";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export const tokenStore = {
  get: (): string | null => sessionStorage.getItem(TOKEN_KEY),
  set: (token: string) => sessionStorage.setItem(TOKEN_KEY, token),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

type UnauthorizedHandler = () => void;
let onUnauthorized: UnauthorizedHandler | null = null;
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null) {
  onUnauthorized = handler;
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body !== undefined) headers.set("Content-Type", "application/json");
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "network_error", "Backend unreachable");
  }

  if (response.status === 204) return undefined as T;

  let body: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
  }

  if (!response.ok) {
    const err = (body as { error?: { code?: string; message?: string; details?: unknown } } | null)?.error;
    if (response.status === 401 && token) {
      tokenStore.clear();
      onUnauthorized?.();
    }
    throw new ApiError(response.status, err?.code ?? "http_error", err?.message ?? `HTTP ${response.status}`, err?.details);
  }
  return body as T;
}

const json = (data: unknown) => JSON.stringify(data);
const a = (id: string) => `/agents/${encodeURIComponent(id)}`;

export const api = {
  health: () => request<Health>("/system/health"),
  ready: () => request<Readiness>("/system/ready"),
  version: () => request<VersionInfo>("/system/version"),
  settings: () => request<SystemSettings>("/system/settings"),

  login: (username: string, password: string) =>
    request<LoginResponse>("/auth/login", { method: "POST", body: json({ username, password }) }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  me: () => request<MeResponse>("/auth/me"),

  listWorlds: () => request<WorldSummary[]>("/worlds"),
  getWorld: (id: string) => request<World>(`/worlds/${encodeURIComponent(id)}`),
  createWorld: (data: {
    name: string;
    slug?: string;
    description?: string;
    config?: Partial<WorldConfig>;
    primary_dimension?: { designation?: string; coordinates?: { x: number; y: number; z: number; w: number } };
  }) => request<World>("/worlds", { method: "POST", body: json(data) }),
  updateWorld: (
    id: string,
    data: { name?: string; description?: string; status?: string; config?: Partial<WorldConfig>; expected_version?: number },
  ) => request<World>(`/worlds/${encodeURIComponent(id)}`, { method: "PATCH", body: json(data) }),

  listPortals: () => request<Portal[]>("/portals"),
  createPortal: (data: { source_world_id: string; target_world_id: string; name?: string; bidirectional: boolean }) =>
    request<Portal>("/portals", { method: "POST", body: json(data) }),

  listAgents: (params: Record<string, string> = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "")).toString();
    return request<Agent[]>(`/agents${q ? `?${q}` : ""}`);
  },
  getAgent: (id: string) => request<Agent>(a(id)),
  createAgent: (data: Record<string, unknown>) => request<Agent>("/agents", { method: "POST", body: json(data) }),
  updateAgent: (id: string, data: Record<string, unknown>) => request<Agent>(a(id), { method: "PATCH", body: json(data) }),
  transitionAgent: (id: string, to_state: string, reason: string) =>
    request<unknown>(`${a(id)}/transitions`, { method: "POST", body: json({ to_state, reason }) }),
  control: (id: string, action: "start" | "pause" | "resume" | "stop" | "suspend" | "archive") =>
    request<Agent>(`${a(id)}/${action}`, { method: "POST" }),
  runCycle: (id: string, goal_id?: string) =>
    request<{ job: { id: string; status: string } }>(`${a(id)}/cycles`, { method: "POST", body: json({ goal_id: goal_id ?? null }) }),
  cycles: (id: string) => request<Cycle[]>(`${a(id)}/cycles`),
  cycle: (id: string, cycleId: string) => request<Cycle>(`${a(id)}/cycles/${encodeURIComponent(cycleId)}`),
  reasoning: (id: string) => request<Reasoning>(`${a(id)}/reasoning`),
  metrics: (id: string) => request<AgentMetrics>(`${a(id)}/metrics`),
  budget: (id: string) => request<Budget>(`${a(id)}/budget`),
  setBudget: (id: string, data: { daily_model_calls: number; daily_tokens: number; daily_capability_calls: number }) =>
    request<Budget>(`${a(id)}/budget`, { method: "PUT", body: json(data) }),

  dna: (id: string) => request<DNAVersion>(`${a(id)}/dna`),
  dnaHistory: (id: string) => request<DNAVersion[]>(`${a(id)}/dna/history`),
  saveDna: (id: string, dna: DNA, note: string) => request<DNAVersion>(`${a(id)}/dna`, { method: "PUT", body: json({ dna, note }) }),
  exportDna: (id: string) => request<Record<string, unknown>>(`${a(id)}/dna/export`),
  importDna: (id: string, doc: unknown) => request<DNAVersion>(`${a(id)}/dna/import`, { method: "POST", body: json(doc) }),
  dnaSchema: () => request<{ schema: { properties: Record<string, { type?: string; enum?: string[]; items?: { enum?: string[] } }> }; default: DNA }>("/genesis/dna-schema"),
  species: () => request<{ presets: Record<string, string> }>("/genesis/species"),
  modes: () => request<{ modes: Record<string, Record<string, unknown>>; note: string }>("/genesis/modes"),

  goals: (id: string) => request<Goal[]>(`${a(id)}/goals`),
  createGoal: (id: string, data: { title: string; category: string; priority?: number; description?: string }) =>
    request<Goal>(`${a(id)}/goals`, { method: "POST", body: json(data) }),
  setGoalStatus: (id: string, goalId: string, status: string) =>
    request<Goal>(`${a(id)}/goals/${encodeURIComponent(goalId)}/status`, { method: "POST", body: json({ status }) }),
  tasks: (id: string) => request<AgentTask[]>(`${a(id)}/tasks`),
  decideTask: (id: string, taskId: string, approve: boolean) =>
    request<AgentTask>(`${a(id)}/tasks/${encodeURIComponent(taskId)}/decision`, { method: "POST", body: json({ approve }) }),

  memories: (id: string, kind = "") => request<Memory[]>(`${a(id)}/memories${kind ? `?kind=${kind}` : ""}`),
  searchMemories: (id: string, q: string) => request<Memory[]>(`${a(id)}/memories/search?q=${encodeURIComponent(q)}`),
  addMemory: (id: string, data: { kind: string; content: string; importance?: number; confidential?: boolean }) =>
    request<Memory>(`${a(id)}/memories`, { method: "POST", body: json(data) }),
  deleteMemory: (id: string, memId: string) => request<void>(`${a(id)}/memories/${encodeURIComponent(memId)}`, { method: "DELETE" }),
  exportMemories: (id: string) => request<Record<string, unknown>>(`${a(id)}/memories/export`),

  capabilities: (id: string) => request<CapabilityInfo[]>(`${a(id)}/capabilities`),
  capabilityRequests: (id: string) => request<CapabilityRequestItem[]>(`${a(id)}/capability-requests`),
  proposals: (id: string) => request<ImprovementProposal[]>(`${a(id)}/improvement-proposals`),
  setProposal: (id: string, pid: string, status: string) =>
    request<ImprovementProposal>(`${a(id)}/improvement-proposals/${encodeURIComponent(pid)}`, { method: "PATCH", body: json({ status }) }),

  clone: (id: string, data: Record<string, unknown>) => request<Agent>(`${a(id)}/clone`, { method: "POST", body: json(data) }),
  lineage: (id: string) => request<Lineage>(`${a(id)}/lineage`),
  setLocation: (id: string, world_id: string, reason: string) =>
    request<{ migration_id: string }>(`${a(id)}/location`, { method: "PUT", body: json({ world_id, reason }) }),

  conversations: (id: string) => request<Conversation[]>(`${a(id)}/conversations`),
  newConversation: (id: string, title: string) => request<Conversation>(`${a(id)}/conversations`, { method: "POST", body: json({ title }) }),
  messages: (id: string, cid: string) => request<ChatMessage[]>(`${a(id)}/conversations/${encodeURIComponent(cid)}/messages`),
  sendMessage: (id: string, cid: string, content: string) =>
    request<{ owner_message: ChatMessage; agent_message: ChatMessage }>(`${a(id)}/conversations/${encodeURIComponent(cid)}/messages`, {
      method: "POST",
      body: json({ content }),
    }),

  providers: () => request<Provider[]>("/providers"),
  createProvider: (data: Record<string, unknown>) => request<Provider>("/providers", { method: "POST", body: json(data) }),
  updateProvider: (pid: string, data: Record<string, unknown>) =>
    request<Provider>(`/providers/${encodeURIComponent(pid)}`, { method: "PATCH", body: json(data) }),
  testProvider: (pid: string) => request<ProviderTest>(`/providers/${encodeURIComponent(pid)}/test`, { method: "POST", body: json({}) }),

  scheduler: () => request<SchedulerStatus>("/scheduler"),
  updateScheduler: (data: { autonomy_enabled?: boolean; max_concurrent?: number }) =>
    request<SchedulerStatus>("/scheduler", { method: "PATCH", body: json(data) }),
  emergencyStop: (reason: string) =>
    request<{ paused_agent_ids: string[]; cancelled_jobs: number }>("/admin/emergency-stop", { method: "POST", body: json({ reason }) }),
  releaseEmergencyStop: () => request<{ emergency_stop: boolean }>("/admin/emergency-stop/release", { method: "POST" }),

  events: (limit = 20) => request<{ items: SystemEvent[]; next_after_id: number | null }>(`/events?limit=${limit}`),
};
