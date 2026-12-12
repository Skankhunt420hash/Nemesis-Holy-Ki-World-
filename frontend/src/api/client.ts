import type {
  Agent,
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

  listAgents: () => request<Agent[]>("/agents"),
  createAgent: (data: { name: string; species: string; home_world_id?: string | null }) =>
    request<Agent>("/agents", { method: "POST", body: json(data) }),
  transitionAgent: (id: string, to_state: string, reason: string) =>
    request<unknown>(`/agents/${encodeURIComponent(id)}/transitions`, { method: "POST", body: json({ to_state, reason }) }),

  events: (limit = 20) => request<{ items: SystemEvent[]; next_after_id: number | null }>(`/events?limit=${limit}`),
};
