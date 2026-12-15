/** Phase 03 — Universal Capability Engine API (catalogue, forge, research, skills, integrations ...). */
import { ApiError, request, tokenStore } from "./client";

export type Json = Record<string, unknown>;

export interface CapabilityRecord {
  id: string;
  name: string;
  description: string;
  version: string;
  category: string;
  availability: string;
  availability_reason: string;
  required_permissions: string[];
  risk_level: string;
  requires_network: boolean;
  requires_sandbox: boolean;
  requires_owner_authorization: boolean;
  is_paid: boolean;
  source: string;
  trust_status: string;
  license: string;
  timeout_seconds: number;
  supports_cancellation: boolean;
  usage_count: number;
  error_count: number;
  admin_suspended: boolean;
  last_error: string | null;
  input_schema: Json;
  provenance: Json;
}

export interface AgentCapabilityStatus {
  id: string;
  name: string;
  category: string;
  status: "usable" | "not_permitted" | "unavailable" | "suspended" | "requires_authorization";
  detail: string;
  source: string;
  risk_level: string;
}

export interface Execution {
  id: string;
  capability: string;
  version: string;
  agent_id: string | null;
  actor: string;
  status: string;
  error_code: string | null;
  error: string | null;
  duration_ms: number | null;
  output: unknown;
  created_at: string;
  [k: string]: unknown;
}

export interface Policy {
  id: string;
  name: string;
  profile: string;
  description: string;
  allowed_permissions: string[];
  denied_capabilities: string[];
  auto_activate_goal_categories: string[];
  max_executions_per_day: number;
  max_research_runs_per_day: number;
  max_sandbox_seconds_per_day: number;
  is_builtin: boolean;
}

export interface AuthorizationItem {
  id: string;
  agent_id: string;
  capability_key: string;
  arguments: Json;
  reason: string;
  restricted_scope: string;
  status: string;
  decision_note: string;
  execution_id: string | null;
  created_at: string;
}

export interface ArtifactItem {
  id: string;
  name: string;
  kind: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  agent_id: string | null;
  creator_type: string;
  provenance: Json;
  validation_status: string;
  access: string;
  created_at: string;
  text?: string;
  [k: string]: unknown;
}

export interface Workspace {
  id: string;
  name: string;
  slug: string;
  used_bytes: number;
  quota_bytes: number;
  status: string;
  [k: string]: unknown;
}

export interface WorkspaceFile {
  path: string;
  bytes: number;
  [k: string]: unknown;
}

export interface ResearchTask {
  id: string;
  agent_id: string;
  objective: string;
  mode: string;
  status: string;
  summary: string;
  findings: { statement: string; source_ids: number[]; confidence: string; status: string }[];
  conflicts: { description: string; source_ids: number[] }[];
  sources?: { id: number; url: string; title: string; provider: string; retrieved_at?: string; [k: string]: unknown }[];
  steps?: { step: number; name: string; model_directed: boolean; [k: string]: unknown }[];
  stats: Json;
  report_artifact_id: string | null;
  error: string | null;
  created_at?: string;
  source_count?: number;
  [k: string]: unknown;
}

export interface ForgeVersion {
  version: number;
  generation_method: string;
  generated_by: string;
  status: string;
  static_check: { ok: boolean; issues: string[] };
  test_report: { passed?: number; total?: number; cases?: { name: string; passed: boolean; problems: string[] }[]; load_error?: string };
  sha256: string;
  source_code?: string;
  created_at: string | null;
}

export interface ForgeProject {
  id: string;
  kind: "tool" | "connector";
  slug: string;
  name: string;
  objective: string;
  agent_id: string | null;
  status: string;
  active_version: number | null;
  capability_key: string | null;
  attempts: number;
  test_cases_author: string;
  test_case_count: number;
  history?: { at: string; step: string; model_directed: boolean; [k: string]: unknown }[];
  versions?: ForgeVersion[];
  input_schema?: Json;
  output_schema?: Json;
  test_cases?: Json[];
  spec?: Json;
}

export interface Acquisition {
  id: string;
  capability_name: string;
  normalized_name: string;
  description: string;
  status: string;
  lead_agent_id: string | null;
  collaborator_agent_ids: string[];
  capability_request_ids: string[];
  research_task_id: string | null;
  forge_project_id: string | null;
  proposal_artifact_id: string | null;
  selected_technology: string | null;
  attempts: number;
  max_attempts: number;
  proposal?: Json;
  failed_approaches?: { approach: string; at: string }[];
  history?: { at: string; event: string; [k: string]: unknown }[];
}

export interface Skill {
  id: string;
  slug: string;
  name: string;
  kind: string;
  description: string;
  current_version: number;
  status: string;
  trust: string;
  source: string;
  usage_count: number;
  versions?: { version: number; instructions: string; workflow: Json[]; validation: Json; change_note: string; resource_requirements: Json }[];
  assigned_agents?: string[];
  pinned_version?: number | null;
}

export interface Integration {
  id: string;
  kind: string;
  name: string;
  base_url: string;
  api_key_env: string | null;
  api_key_configured: boolean;
  enabled: boolean;
  status: string;
  verification_status: string;
  version_info: Json;
  compatibility: Json;
  last_error: string | null;
  last_latency_ms: number | null;
}

export interface ModelRoute {
  id: string;
  task_kind: string;
  agent_id: string | null;
  provider_id: string;
  model: string;
  priority: number;
  enabled: boolean;
  allow_fallback: boolean;
}

export interface BenchmarkRun {
  id: string;
  provider_id: string;
  model: string;
  suite_version: string;
  status: string;
  results: { id: string; dimension: string; status: string; detail?: string; wall_ms?: number }[];
  metrics: { overall_pass_rate?: number | null; by_dimension?: Record<string, number | null>; latency_ms?: Json; error_rate?: number | null; structured_validity?: number | null };
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface EngineStatus {
  sandbox: { ok: boolean; reason?: string; image?: string; docker_version?: string };
  web_research: { enabled: boolean; providers: string[]; configured_providers: string[] };
  integrations: { kind: string; configured: boolean; enabled: boolean; verification_status: string; detail: string }[];
  plugins: Record<string, string>;
  limits: Json;
}

const json = (data: unknown) => JSON.stringify(data);
const e = encodeURIComponent;
const a = (id: string) => `/agents/${e(id)}`;
const qs = (params: Record<string, string | undefined>) => {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]).toString();
  return q ? `?${q}` : "";
};

/** Authenticated file download (attachment responses). */
export async function download(path: string, filename: string, init: RequestInit = {}): Promise<void> {
  const headers = new Headers(init.headers);
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body !== undefined) headers.set("Content-Type", "application/json");
  const res = await fetch(`/api/v1${path}`, { ...init, headers });
  if (!res.ok) throw new ApiError(res.status, "download_failed", `Download failed (HTTP ${res.status})`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export const engine = {
  status: () => request<EngineStatus>("/system/capability-engine"),
  catalogue: (category = "") =>
    request<{ plugins: Record<string, string>; categories: string[]; capabilities: CapabilityRecord[] }>(`/capabilities${qs({ category })}`),
  suspend: (key: string, suspended: boolean) =>
    request<CapabilityRecord>(`/capabilities/${e(key)}/suspend`, { method: "POST", body: json({ suspended }) }),
  agentStatus: (id: string) => request<AgentCapabilityStatus[]>(`${a(id)}/capability-status`),
  executions: (params: { agent_id?: string; capability?: string; status?: string } = {}) =>
    request<Execution[]>(`/capability-executions${qs(params)}`),
  cancelExecution: (id: string) => request<Execution>(`/capability-executions/${e(id)}/cancel`, { method: "POST" }),
  execute: (agentId: string, capability: string, args: Json) =>
    request<{ ok: boolean; output: unknown; error: string | null; error_code: string | null; status: string | null; execution_id: string | null }>(
      `${a(agentId)}/capabilities/${e(capability)}/execute`, { method: "POST", body: json({ arguments: args }) }),
  startRun: (agentId: string, capability: string, args: Json) =>
    request<{ job_id: string }>(`${a(agentId)}/capability-runs`, { method: "POST", body: json({ capability, arguments: args }) }),

  policies: () => request<{ policies: Policy[]; agent_permissions: Record<string, string>; restricted_scopes: Record<string, string> }>("/autonomy-policies"),
  createPolicy: (data: Json) => request<Policy>("/autonomy-policies", { method: "POST", body: json(data) }),
  agentPolicy: (id: string) => request<{ policy: Policy | null }>(`${a(id)}/autonomy-policy`),
  assignPolicy: (id: string, policy_id: string | null) =>
    request<{ policy: Policy | null }>(`${a(id)}/autonomy-policy`, { method: "PUT", body: json({ policy_id }) }),

  authorizations: (status = "", agent_id = "") => request<AuthorizationItem[]>(`/authorizations${qs({ status, agent_id })}`),
  decide: (id: string, approve: boolean, note: string) =>
    request<AuthorizationItem & { job_id: string | null }>(`/authorizations/${e(id)}/decision`, { method: "POST", body: json({ approve, note }) }),

  artifacts: (params: { agent_id?: string; kind?: string; project_id?: string } = {}) =>
    request<{ total: number; items: ArtifactItem[]; usage_bytes: number }>(`/artifacts${qs(params)}`),
  artifact: (id: string) => request<ArtifactItem>(`/artifacts/${e(id)}`),
  downloadArtifact: (item: ArtifactItem) => download(`/artifacts/${e(item.id)}/download`, item.name),
  exportArtifacts: (ids: string[]) => download("/artifacts/export", "nemesis-artifacts.zip", { method: "POST", body: json({ artifact_ids: ids }) }),
  deleteArtifact: (id: string) => request<void>(`/artifacts/${e(id)}`, { method: "DELETE" }),
  setArtifactAccess: (id: string, access: "private" | "shared") =>
    request<ArtifactItem>(`/artifacts/${e(id)}/access`, { method: "POST", body: json({ access }) }),

  workspaces: (agentId: string) => request<Workspace[]>(`${a(agentId)}/workspaces`),
  createWorkspace: (agentId: string, name: string) =>
    request<Workspace>(`${a(agentId)}/workspaces`, { method: "POST", body: json({ name }) }),
  files: (agentId: string, wsId: string, path = "") =>
    request<{ files: WorkspaceFile[]; workspace: Workspace }>(`${a(agentId)}/workspaces/${e(wsId)}/files${qs({ path })}`),
  file: (agentId: string, wsId: string, path: string) =>
    request<{ path: string; content: string; truncated?: boolean; [k: string]: unknown }>(`${a(agentId)}/workspaces/${e(wsId)}/file${qs({ path })}`),
  writeFile: (agentId: string, wsId: string, path: string, content: string) =>
    request<Json>(`${a(agentId)}/workspaces/${e(wsId)}/file`, { method: "PUT", body: json({ path, content }) }),
  exportWorkspace: (agentId: string, ws: Workspace) => download(`${a(agentId)}/workspaces/${e(ws.id)}/export`, `${ws.slug}.zip`),

  research: (agent_id = "") => request<ResearchTask[]>(`/research${qs({ agent_id })}`),
  researchTask: (id: string) => request<ResearchTask>(`/research/${e(id)}`),
  startResearch: (agentId: string, objective: string) =>
    request<{ research_task_id: string; job_id: string }>(`${a(agentId)}/research`, { method: "POST", body: json({ objective }) }),

  forgeProjects: (agent_id = "") => request<ForgeProject[]>(`/forge/projects${qs({ agent_id })}`),
  forgeProject: (id: string) => request<ForgeProject>(`/forge/projects/${e(id)}`),
  createForge: (data: Json) => request<ForgeProject>("/forge/projects", { method: "POST", body: json(data) }),
  addVersion: (id: string, source_code: string, notes = "") =>
    request<ForgeVersion>(`/forge/projects/${e(id)}/versions`, { method: "POST", body: json({ source_code, notes }) }),
  testVersion: (id: string, version: number) =>
    request<{ status: string; report?: ForgeVersion["test_report"] }>(`/forge/projects/${e(id)}/versions/${version}/test`, { method: "POST" }),
  develop: (id: string) => request<{ job_id: string }>(`/forge/projects/${e(id)}/develop`, { method: "POST" }),
  register: (id: string, version?: number) =>
    request<{ capability: string }>(`/forge/projects/${e(id)}/register`, { method: "POST", body: json({ version: version ?? null }) }),
  rollback: (id: string, version: number) =>
    request<ForgeProject>(`/forge/projects/${e(id)}/rollback`, { method: "POST", body: json({ version }) }),
  disableForge: (id: string) => request<ForgeProject>(`/forge/projects/${e(id)}/disable`, { method: "POST" }),
  verifyConnector: (id: string, args: Json) =>
    request<{ ok: boolean; error?: string }>(`/forge/projects/${e(id)}/verify-live`, { method: "POST", body: json({ arguments: args }) }),
  exportForge: (p: ForgeProject) => download(`/forge/projects/${e(p.id)}/export`, `forge-${p.slug}.zip`),

  acquisitions: (status = "") => request<Acquisition[]>(`/acquisitions${qs({ status })}`),
  acquisition: (id: string) => request<Acquisition>(`/acquisitions/${e(id)}`),
  createAcquisition: (data: Json) => request<Acquisition>("/acquisitions", { method: "POST", body: json(data) }),
  transitionAcquisition: (id: string, status: string, note: string) =>
    request<Acquisition>(`/acquisitions/${e(id)}/transition`, { method: "POST", body: json({ status, note }) }),
  acquisitionResearch: (id: string, agent_id?: string) =>
    request<{ job_id: string }>(`/acquisitions/${e(id)}/research`, { method: "POST", body: json({ agent_id: agent_id || null }) }),
  hunt: (id: string, agent_id?: string) =>
    request<{ job_id: string }>(`/acquisitions/${e(id)}/hunt`, { method: "POST", body: json({ agent_id: agent_id || null }) }),
  evaluateAcquisition: (id: string, outcome: string, useful: boolean) =>
    request<Acquisition>(`/acquisitions/${e(id)}/evaluate`, { method: "POST", body: json({ outcome, useful }) }),

  skills: () => request<Skill[]>("/skills"),
  skill: (id: string) => request<Skill>(`/skills/${e(id)}`),
  createSkill: (data: Json) => request<Skill>("/skills", { method: "POST", body: json(data) }),
  skillVersion: (id: string, data: Json) => request<Skill>(`/skills/${e(id)}/versions`, { method: "POST", body: json(data) }),
  validateSkill: (id: string) => request<{ ok: boolean; issues: string[]; warnings: string[] }>(`/skills/${e(id)}/validate`, { method: "POST" }),
  trustSkill: (id: string, trust: string) => request<Skill>(`/skills/${e(id)}/trust`, { method: "POST", body: json({ trust }) }),
  skillStatus: (id: string, status: string) => request<Skill>(`/skills/${e(id)}/status`, { method: "POST", body: json({ status }) }),
  rollbackSkill: (id: string, version: number) => request<Skill>(`/skills/${e(id)}/rollback`, { method: "POST", body: json({ version }) }),
  assignSkill: (id: string, agent_id: string) => request<Skill>(`/skills/${e(id)}/assign`, { method: "POST", body: json({ agent_id }) }),
  unassignSkill: (id: string, agentId: string) => request<Skill>(`/skills/${e(id)}/assign/${e(agentId)}`, { method: "DELETE" }),
  agentSkills: (agentId: string) => request<Skill[]>(`${a(agentId)}/skills`),
  importSkill: (skill_md: string, source: string) => request<Skill>("/skills/import", { method: "POST", body: json({ skill_md, source }) }),
  exportSkill: (s: Skill) => download(`/skills/${e(s.id)}/export`, `${s.slug}-SKILL.md`),

  integrations: () => request<{ integrations: Integration[]; matrix: EngineStatus["integrations"] }>("/integrations"),
  createIntegration: (data: Json) => request<Integration>("/integrations", { method: "POST", body: json(data) }),
  updateIntegration: (id: string, data: Json) => request<Integration>(`/integrations/${e(id)}`, { method: "PATCH", body: json(data) }),
  testIntegration: (id: string) => request<{ ok: boolean; error?: string | null; integration: Integration }>(`/integrations/${e(id)}/test`, { method: "POST" }),
  deleteIntegration: (id: string) => request<void>(`/integrations/${e(id)}`, { method: "DELETE" }),

  routes: (agent_id = "") => request<{ routes: ModelRoute[]; task_kinds: string[]; explain?: Json }>(`/model-routes${qs({ agent_id })}`),
  createRoute: (data: Json) => request<ModelRoute>("/model-routes", { method: "POST", body: json(data) }),
  deleteRoute: (id: string) => request<void>(`/model-routes/${e(id)}`, { method: "DELETE" }),
  benchmarks: () => request<{ suite: string; cases: { id: string; dimension: string }[]; runs: BenchmarkRun[] }>("/model-benchmarks"),
  startBenchmark: (provider_id: string, model?: string) =>
    request<BenchmarkRun>("/model-benchmarks", { method: "POST", body: json({ provider_id, model: model || null }) }),
};

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
