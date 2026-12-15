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

export type PerformanceMode = "eco" | "normal" | "ultra_speed" | "deep_thinking" | "evolution" | "custom";
export const PERFORMANCE_MODES: PerformanceMode[] = ["eco", "normal", "ultra_speed", "deep_thinking", "evolution", "custom"];
export const AGENT_STATES: AgentState[] = [
  "created", "idle", "queued", "thinking", "waiting_for_approval", "executing", "paused", "failed", "completed", "archived",
];
export const GOAL_CATEGORIES = [
  "learning", "research", "technology_acquisition", "software_development", "business_development",
  "civilization_development", "scientific_exploration", "collaboration", "personal_specialization", "platform_improvement",
] as const;
export const MEMORY_KINDS = ["episodic", "semantic", "procedural", "social", "goal", "failure"] as const;

export interface AgentIdentity {
  display_name: string;
  personality: Record<string, unknown>;
  appearance: Record<string, unknown>;
  biography: string;
  communication_style: string;
  interests: string[];
  motivations: string[];
}

export interface Agent {
  id: string;
  name: string;
  name_generated: boolean;
  species: string;
  is_intelligent: boolean;
  lifecycle_state: AgentState;
  schedule_status: string;
  home_world_id: string | null;
  dimension_id: string | null;
  workspace_ref: string | null;
  specialization: string;
  potential_specializations: string[];
  provider_id: string | null;
  model_name: string | null;
  performance_mode: PerformanceMode;
  custom_limits: Record<string, unknown>;
  autonomy_enabled: boolean;
  autonomy_interval_seconds: number | null;
  next_run_at: string | null;
  parent_agent_id: string | null;
  generation: number;
  cycles_completed: number;
  cycles_failed: number;
  created_at: string;
  updated_at: string;
  digital_age_seconds: number;
  identity: AgentIdentity | null;
}

export interface Provider {
  id: string;
  name: string;
  kind: "openai_compatible" | "ollama" | "omniroute" | "mock_test";
  base_url: string;
  api_key_env: string | null;
  default_model: string | null;
  is_paid: boolean;
  enabled: boolean;
  timeout_seconds: number;
  max_retries: number;
  context_limit_tokens: number;
  structured_output: string;
  status: string;
  last_checked_at: string | null;
  last_error: string | null;
  last_latency_ms: number | null;
  discovered_models: string[];
  total_requests: number;
  total_input_tokens: number;
  total_output_tokens: number;
}

export interface ProviderTest {
  completion_ok: boolean;
  models: string[];
  model?: string;
  latency_ms?: number;
  sample?: string;
  error_code?: string;
  error?: string;
}

export type DNA = Record<string, number | string | string[]>;

export interface DNAVersion {
  id: string;
  version: number;
  traits: DNA;
  source: string;
  change_note: string;
  created_at: string;
}

export interface Goal {
  id: string;
  title: string;
  description: string;
  category: string;
  priority: number;
  status: string;
  source: string;
  progress: number;
  parent_goal_id: string | null;
  latest_plan: { objective: string; steps: { description: string; capability?: string | null }[] } | null;
}

export interface Memory {
  id: string;
  kind: string;
  content: string;
  source: string;
  importance: number;
  confidence: number;
  trust: string;
  confidential: boolean;
  created_at: string;
}

export interface Cycle {
  id: string;
  status: string;
  mode: string;
  model_name: string | null;
  started_at: string;
  duration_ms: number | null;
  model_calls: number;
  input_tokens: number;
  output_tokens: number;
  operations_attempted: number;
  operations_succeeded: number;
  summary: string;
  error: string | null;
  decision?: { plan: { objective: string; steps: { description: string; capability?: string | null }[] } } | null;
  evaluation?: { outcome: string; summary: string; lessons: string[]; system_findings: { type: string; description: string }[] } | null;
  operations?: { capability: string; ok: boolean; error_code: string | null; error: string | null }[];
}

export interface CapabilityInfo {
  id: string;
  name: string;
  description: string;
  version: string;
  trust_status: string;
  availability: string;
  granted?: boolean;
}

export interface CapabilityRequestItem {
  id: string;
  capability_name: string;
  description: string;
  justification: string;
  status: string;
  created_at: string;
}

export interface ImprovementProposal {
  id: string;
  limitation_type: string;
  limitation: string;
  evidence: string[];
  proposed_improvement: string;
  required_capabilities: string[];
  expected_benefit: string;
  required_resources: string;
  risks: string;
  validation_criteria: string[];
  status: string;
}

export interface Budget {
  max_model_calls: number;
  used_model_calls: number;
  max_tokens: number;
  used_tokens: number;
  max_capability_calls: number;
  used_capability_calls: number;
  used_runtime_seconds: number;
  period_started_at: string;
}

export interface AgentMetrics {
  cycles_completed: number;
  cycles_failed: number;
  cycles_total: number;
  model_calls_total: number;
  tokens_total: number;
  avg_cycle_ms: number;
  memories: number;
  goals_active: number;
  goals_completed: number;
  capability_requests_open: number;
  improvement_proposals: number;
  digital_age_seconds: number;
}

export interface Reasoning {
  can_reason: boolean;
  reason?: string;
  provider?: string;
  model?: string;
}

export interface SchedulerStatus {
  settings: { autonomy_enabled: boolean; max_concurrent: number; emergency_stop: boolean };
  limits: { global_max_concurrent_cycles: number; tick_seconds: number };
  jobs: Record<string, number>;
  autonomous_agents: number;
  global_budget: { max_model_calls: number; used_model_calls: number; max_tokens: number; used_tokens: number };
  worker_note: string;
}

export interface Conversation {
  id: string;
  title: string;
  updated_at: string;
}

export interface ChatMessage {
  id: string;
  role: "owner" | "agent" | "system";
  content: string;
  status: string;
  model_name: string | null;
  latency_ms: number | null;
  structured: { task_proposals?: { task_id: string; title: string }[] } | null;
  created_at: string | null;
}

export interface AgentTask {
  id: string;
  title: string;
  description: string;
  status: string;
  proposed_by: string;
}

export interface Lineage {
  ancestors: { id: string; name: string; generation: number }[];
  children: { id: string; name: string; generation: number }[];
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
