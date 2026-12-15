/**
 * Main navigation architecture.
 *
 * `status: "available"` modules have working, backend-connected views.
 * `status: "planned"` modules show only their roadmap entry — no fake UI.
 */
export type ModuleStatus = "available" | "planned";

export interface NavModule {
  id: string;
  label: string;
  glyph: string;
  status: ModuleStatus;
  phase: string;
  summary: string;
}

export const MODULES: NavModule[] = [
  {
    id: "command-center",
    label: "Command Center",
    glyph: "◈",
    status: "available",
    phase: "01",
    summary: "System health, backend connection, version and recorded system events.",
  },
  {
    id: "agents",
    label: "Agents",
    glyph: "◉",
    status: "available",
    phase: "02",
    summary: "Agent Management Center: profiles, cognitive cycles, memory, goals, conversations and life-support controls.",
  },
  {
    id: "companies",
    label: "Companies",
    glyph: "▣",
    status: "planned",
    phase: "05",
    summary: "Autonomous CEO Engine: agents found and run simulated companies.",
  },
  {
    id: "products",
    label: "Products",
    glyph: "◆",
    status: "planned",
    phase: "06",
    summary: "Commercial Product Factory: real builds, QA, licensing and dependency checks.",
  },
  {
    id: "laboratory",
    label: "Genesis Laboratory",
    glyph: "⬢",
    status: "available",
    phase: "02-03 → 14-15",
    summary: "Genesis Laboratory: create agents, edit Digital DNA, configure AI providers, clone, scan and sustain agents; Tool Forge, technology scanner, connectors, deep research, model routing, capability catalogue, artifact archive and skill library.",
  },
  {
    id: "multiverse",
    label: "Multiverse",
    glyph: "✦",
    status: "available",
    phase: "01 → 17",
    summary: "Registered worlds and portal connections. 3D traversal arrives in Phases 13, 17 and 18.",
  },
  {
    id: "world-builder",
    label: "World Builder",
    glyph: "⛰",
    status: "available",
    phase: "01 → 16",
    summary: "Create worlds and configure basic parameters. Terrain and 3D tools arrive in Phase 16.",
  },
  {
    id: "social",
    label: "NEMESIS Social",
    glyph: "◎",
    status: "planned",
    phase: "12",
    summary: "Internal social network where posts reference real work results.",
  },
  {
    id: "god-mode",
    label: "GOD Mode",
    glyph: "✶",
    status: "planned",
    phase: "19",
    summary: "Natural-language commands translated into validated, permission-controlled simulation operations.",
  },
  {
    id: "settings",
    label: "System Settings",
    glyph: "⚙",
    status: "available",
    phase: "01",
    summary: "Session, permissions and safety configuration.",
  },
];

export const DEFAULT_MODULE = "command-center";

export function findModule(id: string): NavModule | undefined {
  return MODULES.find((m) => m.id === id);
}
