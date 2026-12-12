export type UserRole = "owner" | "admin" | "operator" | "viewer";

export interface User {
  id: string;
  username: string;
  email: string | null;
  role: UserRole;
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_at: string;
  user: User;
  permissions: string[];
}

export interface MeResponse {
  user: User;
  permissions: string[];
}

export interface Health {
  status: string;
}

export interface Readiness {
  status: "ready" | "not_ready";
  checks: Record<string, { ok: boolean; revision?: string | null; expected?: string }>;
}

export interface VersionInfo {
  name: string;
  version: string;
  phase: string;
  phase_name: string;
}

export interface SystemSettings {
  environment: string;
  external_execution_enabled: boolean;
  paid_services_enabled: boolean;
  max_worlds: number;
  max_portals_per_world: number;
  session_ttl_minutes: number;
  agent_runtime_available: boolean;
  realtime_transport_available: boolean;
}

export const CLIMATES = ["temperate", "arid", "tropical", "arctic", "volcanic", "custom"] as const;
export const TERRAINS = ["continental", "archipelago", "oceanic", "desert", "mountainous", "flat", "custom"] as const;
export const ATMOSPHERES = ["breathable", "thin", "toxic", "none"] as const;
export const WORLD_STATUSES = ["draft", "active", "archived"] as const;

export interface WorldConfig {
  seed: number;
  gravity: number;
  day_length_hours: number;
  time_scale: number;
  climate: (typeof CLIMATES)[number];
  terrain: (typeof TERRAINS)[number];
  atmosphere: (typeof ATMOSPHERES)[number];
  technology_level: number;
  max_population: number;
}

export interface Dimension {
  id: string;
  designation: string;
  name: string;
  is_primary: boolean;
  coordinates: { x: number; y: number; z: number; w: number };
  created_at: string;
}

export interface WorldSummary {
  id: string;
  slug: string;
  name: string;
  status: (typeof WORLD_STATUSES)[number];
  is_dev_fixture: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface World extends WorldSummary {
  description: string;
  config: WorldConfig;
  owner_user_id: string | null;
  dimensions: Dimension[];
}

export interface Portal {
  id: string;
  source_world_id: string;
  target_world_id: string;
  name: string;
  bidirectional: boolean;
  status: "active" | "disabled";
  created_by_user_id: string | null;
  created_at: string;
}

export type AgentState =
  | "created"
  | "idle"
  | "queued"
  | "thinking"
  | "executing"
  | "waiting_for_approval"
  | "paused"
  | "failed"
  | "completed"
  | "archived";

export interface Agent {
  id: string;
  name: string;
  species: string;
  is_intelligent: boolean;
  lifecycle_state: AgentState;
  home_world_id: string | null;
  created_at: string;
  updated_at: string;
  identity: { display_name: string; biography: string } | null;
}

export interface SystemEvent {
  id: number;
  event_type: string;
  severity: "info" | "warning" | "error" | "critical";
  world_id: string | null;
  agent_id: string | null;
  actor_user_id: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}
