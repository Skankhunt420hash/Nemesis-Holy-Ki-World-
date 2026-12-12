# NEMESIS HOLY AGENT WORLD — MASTER ROADMAP (22 phases)

Each phase is started only on the owner's instruction. Security, testing and
resource management are part of **every** phase. Status values: `done`,
`in progress`, `not started`. See DEVELOPMENT_STATUS.md for evidence.

| # | Phase | Status | Scope summary |
|---|-------|--------|---------------|
| 01 | Foundation & Core Architecture | done | Repo structure, constitution, backend/DB/migrations, auth & RBAC, audit & events, world + portal registry, agent lifecycle foundation, frontend shell, tests. |
| 02 | Genesis Engine | done | Agent creation pipeline: identity, personality, memory store, LLM provider adapters (local-first), first real reasoning loop under budgets. |
| 03 | Universal Capability Engine | not started | Versioned, permission-aware adapters; capability discovery, validation, registration; isolated sandboxes; OpenHands/OpenClaw/OmniRoute adapters. |
| 04 | Infinite Evolution | not started | Self-evaluation, limitation detection, validated upgrades, skill acquisition, performance modes. |
| 05 | Autonomous CEO Engine | not started | Agents found and operate simulated companies; recruiting, delegation, project management. |
| 06 | Commercial Product Factory | not started | Real product builds, QA, licensing/dependency checks, reproducible exports. |
| 07 | Business Intelligence | not started | Market research, cost accounting (real compute costs), strategy, reporting from real data only. |
| 08 | Self-Evolving NEMESIS | not started | Agent-authored platform improvements through branches, isolated tests, review, rollback. |
| 09 | Civilization Engine | not started | Simulation clock (independent of AI speed), settlements, infrastructure, population. |
| 10 | Kingdom Governance | not started | Laws, elections (incl. elected monarchies), governments — fictional authority only. |
| 11 | Economy Engine | not started | Simulated currencies, resources, trade; strict separation from real money. |
| 12 | NEMESIS Social | not started | Profiles, posts referencing real work, follows, cross-world messaging. |
| 13 | 3D Open World | not started | Three.js / React Three Fiber world rendering, real-time sync with backend events. |
| 14 | Genesis Mega Laboratory | not started | Explorable lab; machines bound to real backend capabilities. |
| 15 | Experiment & Invention Engine | not started | Experiments, inventions, agent-designed machines. |
| 16 | Infinite World Builder | not started | Terrain, biomes, planets, star systems, blueprints, procedural generation. |
| 17 | Multiverse Engine | not started | Dimension graph, coordinates, cross-dimension data, migration. |
| 18 | Portal Gun | not started | Actual transitions between registered 3D worlds; agent migration. |
| 19 | GOD Mode & Rick Tools | not started | Natural-language → validated typed simulation operations; owner tools. |
| 20 | Commercial Marketplace | not started | Licensing/distribution of validated products with authorization gates. |
| 21 | NEMESIS Ecosystem Integration | not started | Integration with the wider NEMESIS ecosystem. |
| 22 | Security, Scaling & Eternal Operation | not started | Hardening, horizontal scaling, backups/DR, long-running operation. |

## Phase 02 entry criteria (met)
- Phase 01 acceptance criteria met (see DEVELOPMENT_STATUS.md).
- Initial local LLM runtime: OpenAI-compatible local server (llama-cpp-python) or Ollama — ADR 0004.

## Phase 03 entry criteria
- Owner explicitly starts Phase 03.
- Decision on sandbox technology for tool execution (ADR required) before any external capability.
- Phase 02 limitations reviewed (DEVELOPMENT_STATUS.md), in particular the capability requests
  recorded by agents, which are the backlog for real capabilities.

Note: Phase 02 already delivered *foundations* listed under Phase 04 (self-evaluation, limitation
detection as proposals, performance modes) because the Phase 02 specification required them. Phase 04
remains responsible for validated upgrades and skill acquisition.
