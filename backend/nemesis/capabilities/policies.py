"""Autonomy policies: permission templates for autonomous capability use.

An agent may invoke a capability when EITHER it holds an explicit grant for
it (``AgentCapability``) OR every agent-scope permission the capability needs
is allowed by the agent's autonomy policy. Restricted scopes can never be
placed in a policy: they always require a per-use owner authorization.

Agents have no capability that reads or writes policies, and the policy API
requires the ``policies:manage`` user permission, so an agent can never widen
its own permission boundary.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.core.errors import AppError, NotFoundError
from nemesis.core.time import utcnow
from nemesis.domain.enums import AutonomyProfile, CapabilityStatus, ExecutionStatus, GoalCategory
from nemesis.domain.models import Agent, AgentCapability, AutonomyPolicy, CapabilityExecution, ResearchTask
from nemesis.events.service import record_event

if TYPE_CHECKING:  # pragma: no cover
    from nemesis.capabilities.runtime import CapabilityDefinition

# Agent-scope permission vocabulary (documented in SECURITY_POLICY.md).
AGENT_PERMISSIONS: dict[str, str] = {
    "internal.self": "Own profile, memories, goals, task proposals, internal messages, requests and proposals",
    "web.read_public": "Search and read public web sources (SSRF-guarded, robots.txt respected)",
    "research.run": "Run bounded multi-step research with model calls",
    "artifact.read_own": "Read own artifacts",
    "artifact.write_own": "Store artifacts (quota enforced)",
    "workspace.files": "Create/read/edit files in own isolated workspace",
    "sandbox.execute": "Run code, tests and builds inside the isolated sandbox (no network)",
    "git.local": "Local git operations inside own workspace",
    "forge.develop": "Create, generate and test Tool Forge / connector projects",
    "forge.register_internal": "Register validated, network-free internal tools",
    "acquisition.manage": "Create and advance capability acquisition projects",
    "skill.use": "Read and apply assigned skills",
    "media.generate": "Submit jobs to an owner-configured local media integration",
}

# Never allowed in a policy: these always need a per-use owner authorization.
RESTRICTED_SCOPES: dict[str, str] = {
    "finance.transaction": "Real financial transactions",
    "paid.provider": "Paid provider usage",
    "private.customer_data": "Access to private customer information",
    "commercial.release": "Public commercial releases",
    "confidential.access": "Access to new confidential resources",
    "deps.install_unreviewed": "Installation of unreviewed dependencies",
    "infrastructure.production": "Production infrastructure changes",
    "security.policy": "Security policy changes",
    "external.execution": "Task execution on an external agent/tool service",
}

_BASE = ["internal.self", "artifact.read_own", "skill.use"]
_RESEARCH = _BASE + ["web.read_public", "research.run", "artifact.write_own"]
_G = GoalCategory

BUILTIN: dict[AutonomyProfile, dict[str, Any]] = {
    AutonomyProfile.OBSERVER: {
        "description": "Reads and reflects; no network, no execution.",
        "allowed_permissions": _BASE, "auto_activate_goal_categories": [],
        "max_executions_per_day": 100, "max_research_runs_per_day": 0, "max_sandbox_seconds_per_day": 0,
    },
    AutonomyProfile.RESEARCHER: {
        "description": "Public web research and cited reports.",
        "allowed_permissions": _RESEARCH, "auto_activate_goal_categories": [_G.RESEARCH, _G.LEARNING],
        "max_executions_per_day": 200, "max_research_runs_per_day": 6, "max_sandbox_seconds_per_day": 0,
    },
    AutonomyProfile.DEVELOPER: {
        "description": "Research plus isolated workspaces, sandboxed code execution and the Tool Forge.",
        "allowed_permissions": _RESEARCH + ["workspace.files", "sandbox.execute", "git.local", "forge.develop",
                                            "forge.register_internal", "acquisition.manage"],
        "auto_activate_goal_categories": [_G.RESEARCH, _G.LEARNING, _G.SOFTWARE_DEVELOPMENT, _G.TECHNOLOGY_ACQUISITION],
        "max_executions_per_day": 400, "max_research_runs_per_day": 6, "max_sandbox_seconds_per_day": 1800,
    },
    AutonomyProfile.ENTREPRENEUR: {
        "description": "Research, planning workspaces, technology acquisition and local media generation. "
                       "No financial or commercial actions (those are restricted).",
        "allowed_permissions": _RESEARCH + ["workspace.files", "acquisition.manage", "media.generate"],
        "auto_activate_goal_categories": [_G.RESEARCH, _G.LEARNING, _G.BUSINESS_DEVELOPMENT, _G.TECHNOLOGY_ACQUISITION],
        "max_executions_per_day": 300, "max_research_runs_per_day": 6, "max_sandbox_seconds_per_day": 0,
    },
    AutonomyProfile.SCIENTIST: {
        "description": "Research plus sandboxed experiments and tool development.",
        "allowed_permissions": _RESEARCH + ["workspace.files", "sandbox.execute", "forge.develop"],
        "auto_activate_goal_categories": [_G.RESEARCH, _G.LEARNING, _G.SCIENTIFIC_EXPLORATION],
        "max_executions_per_day": 300, "max_research_runs_per_day": 8, "max_sandbox_seconds_per_day": 1200,
    },
}


def builtin_name(profile: AutonomyProfile) -> str:
    return f"builtin-{profile.value}"


def ensure_builtin(session: Session) -> None:
    for profile, spec in BUILTIN.items():
        name = builtin_name(profile)
        row = session.scalar(select(AutonomyPolicy).where(AutonomyPolicy.name == name))
        values = {**spec, "auto_activate_goal_categories": [c.value for c in spec["auto_activate_goal_categories"]]}
        if row is None:
            session.add(AutonomyPolicy(name=name, profile=profile.value, is_builtin=True, **values))
        else:  # built-ins are read-only templates kept in sync with the code
            for k, v in values.items():
                setattr(row, k, v)
    session.flush()


def validate_permissions(permissions: list[str]) -> list[str]:
    out: list[str] = []
    for p in permissions:
        if p in RESTRICTED_SCOPES:
            raise AppError(f"'{p}' is a restricted scope and can never be pre-authorized by a policy",
                           code="restricted_scope_not_allowed")
        if p not in AGENT_PERMISSIONS:
            raise AppError(f"Unknown agent permission '{p}'", code="unknown_permission")
        if p not in out:
            out.append(p)
    return out


def serialize(p: AutonomyPolicy) -> dict[str, Any]:
    return {
        "id": str(p.id), "name": p.name, "profile": p.profile, "description": p.description,
        "allowed_permissions": p.allowed_permissions, "denied_capabilities": p.denied_capabilities,
        "auto_activate_goal_categories": p.auto_activate_goal_categories,
        "max_executions_per_day": p.max_executions_per_day, "max_research_runs_per_day": p.max_research_runs_per_day,
        "max_sandbox_seconds_per_day": p.max_sandbox_seconds_per_day, "is_builtin": p.is_builtin,
    }


def get_policy(session: Session, policy_id: uuid.UUID) -> AutonomyPolicy:
    p = session.get(AutonomyPolicy, policy_id)
    if p is None:
        raise NotFoundError("Autonomy policy not found")
    return p


def create_policy(session: Session, data: dict[str, Any], *, actor_user_id: uuid.UUID) -> AutonomyPolicy:
    if session.scalar(select(AutonomyPolicy.id).where(AutonomyPolicy.name == data["name"])):
        raise AppError("A policy with this name already exists", code="duplicate_name")
    p = AutonomyPolicy(
        name=data["name"], profile=AutonomyProfile.CUSTOM.value, description=data.get("description", ""),
        allowed_permissions=validate_permissions(data.get("allowed_permissions", [])),
        denied_capabilities=list(dict.fromkeys(data.get("denied_capabilities", []))),
        auto_activate_goal_categories=[GoalCategory(c).value for c in data.get("auto_activate_goal_categories", [])],
        max_executions_per_day=data.get("max_executions_per_day", 200),
        max_research_runs_per_day=data.get("max_research_runs_per_day", 5),
        max_sandbox_seconds_per_day=data.get("max_sandbox_seconds_per_day", 900), is_builtin=False)
    session.add(p)
    session.flush()
    audit(session, action="policy.create", actor_user_id=actor_user_id, target_type="autonomy_policy", target_id=p.id,
          details={"allowed_permissions": p.allowed_permissions})
    record_event(session, "security.policy_created", actor_user_id=actor_user_id, payload={"policy_id": str(p.id), "name": p.name})
    return p


def update_policy(session: Session, p: AutonomyPolicy, changes: dict[str, Any], *, actor_user_id: uuid.UUID) -> AutonomyPolicy:
    if p.is_builtin:
        raise AppError("Built-in policies are read-only templates; create a custom policy instead", code="builtin_readonly")
    if "allowed_permissions" in changes:
        changes["allowed_permissions"] = validate_permissions(changes["allowed_permissions"])
    if "auto_activate_goal_categories" in changes:
        changes["auto_activate_goal_categories"] = [GoalCategory(c).value for c in changes["auto_activate_goal_categories"]]
    for k, v in changes.items():
        setattr(p, k, v)
    audit(session, action="policy.update", actor_user_id=actor_user_id, target_type="autonomy_policy", target_id=p.id,
          details={"changes": sorted(changes)})
    record_event(session, "security.permission_changed", actor_user_id=actor_user_id,
                 payload={"policy_id": str(p.id), "changes": sorted(changes)})
    return p


def assign(session: Session, agent: Agent, policy_id: uuid.UUID | None, *, actor_user_id: uuid.UUID) -> None:
    if policy_id is not None:
        get_policy(session, policy_id)
    previous = agent.autonomy_policy_id
    agent.autonomy_policy_id = policy_id
    audit(session, action="policy.assign", actor_user_id=actor_user_id, target_type="agent", target_id=agent.id,
          details={"from": str(previous) if previous else None, "to": str(policy_id) if policy_id else None})
    record_event(session, "security.permission_changed", agent_id=agent.id, actor_user_id=actor_user_id,
                 payload={"autonomy_policy_id": str(policy_id) if policy_id else None})


def policy_for(session: Session, agent: Agent) -> AutonomyPolicy | None:
    return session.get(AutonomyPolicy, agent.autonomy_policy_id) if agent.autonomy_policy_id else None


def explicitly_granted(session: Session, agent_id: uuid.UUID, capability_id: str) -> bool:
    return session.scalar(select(AgentCapability.id).where(
        AgentCapability.agent_id == agent_id, AgentCapability.capability_key == capability_id,
        AgentCapability.status == CapabilityStatus.GRANTED.value)) is not None


def permits(session: Session, agent: Agent, defn: CapabilityDefinition) -> tuple[bool, str]:
    """Return (allowed, how) — how is 'grant', 'policy:<name>' or a denial reason."""
    policy = policy_for(session, agent)
    if policy is not None and defn.id in policy.denied_capabilities:
        return False, f"denied by policy '{policy.name}'"
    if explicitly_granted(session, agent.id, defn.id):
        return True, "grant"
    if policy is None:
        return False, "no explicit grant and no autonomy policy assigned"
    missing = [p for p in defn.agent_permissions if p not in policy.allowed_permissions]
    if missing:
        return False, f"policy '{policy.name}' does not allow {', '.join(missing)}"
    return True, f"policy:{policy.name}"


def check_daily_limits(session: Session, agent: Agent, defn: CapabilityDefinition) -> str | None:
    """Return a reason string when the agent's policy daily limits are exhausted."""
    policy = policy_for(session, agent)
    if policy is None:
        return None
    since = utcnow() - timedelta(days=1)
    executions = session.scalar(select(func.count()).select_from(CapabilityExecution).where(
        CapabilityExecution.agent_id == agent.id, CapabilityExecution.created_at >= since,
        CapabilityExecution.actor == "agent",
        CapabilityExecution.status.notin_([ExecutionStatus.DENIED.value, ExecutionStatus.AWAITING_AUTHORIZATION.value]))) or 0
    if executions >= policy.max_executions_per_day:
        return f"policy daily execution limit ({policy.max_executions_per_day}) reached"
    if defn.id == "web.research":
        runs = session.scalar(select(func.count()).select_from(ResearchTask).where(
            ResearchTask.agent_id == agent.id, ResearchTask.created_at >= since)) or 0
        if runs >= policy.max_research_runs_per_day:
            return f"policy daily research limit ({policy.max_research_runs_per_day}) reached"
    if defn.requires_sandbox:
        used_ms = session.scalar(select(func.coalesce(func.sum(CapabilityExecution.duration_ms), 0)).where(
            CapabilityExecution.agent_id == agent.id, CapabilityExecution.created_at >= since,
            CapabilityExecution.sandbox.is_not(None))) or 0
        if used_ms / 1000 >= policy.max_sandbox_seconds_per_day:
            return f"policy daily sandbox time ({policy.max_sandbox_seconds_per_day}s) reached"
    return None


def auto_activates_goal(session: Session, agent_id: uuid.UUID, category: str) -> str | None:
    """Return the policy name if an agent-created goal of this category may become active automatically."""
    agent = session.get(Agent, agent_id)
    policy = policy_for(session, agent) if agent else None
    if policy is not None and category in policy.auto_activate_goal_categories:
        return policy.name
    return None
