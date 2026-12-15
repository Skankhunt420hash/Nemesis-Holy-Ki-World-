"""Versioned Skill Library.

A skill is reusable *know-how* (instructions, an ordered workflow of
capability ids, resource requirements). Skills never grant permissions: a
workflow step can only be executed through the capability broker with the
agent's own permissions.

Imported skills (e.g. OpenClaw ``SKILL.md``) are **untrusted** until an owner
reviews them; their instructions are only ever shown to models as data.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.core.errors import AppError, ConflictError, NotFoundError
from nemesis.domain.enums import SkillKind
from nemesis.domain.models import Agent, AgentSkill, CapabilityDefinitionRecord, Skill, SkillVersion
from nemesis.events.service import record_event
from nemesis.research.extract import INJECTION_PATTERNS

SLUG_RE = re.compile(r"[^a-z0-9-]+")
FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)
MAX_INSTRUCTIONS = 40_000


def slugify(name: str) -> str:
    slug = SLUG_RE.sub("-", name.lower()).strip("-")[:60]
    if not slug:
        raise AppError("Skill name must contain letters or digits", code="invalid_name")
    return slug


def _actor(user_id: uuid.UUID | None) -> dict[str, Any]:
    return {"actor_user_id": user_id, "actor_type": "user" if user_id else "agent"}


def get(session: Session, skill_id: uuid.UUID) -> Skill:
    s = session.get(Skill, skill_id)
    if s is None:
        raise NotFoundError("Skill not found")
    return s


def version(session: Session, skill: Skill, number: int | None = None) -> SkillVersion:
    n = number or skill.current_version
    v = session.scalar(select(SkillVersion).where(SkillVersion.skill_id == skill.id, SkillVersion.version == n))
    if v is None:
        raise NotFoundError("Skill version not found")
    return v


def create(session: Session, *, name: str, kind: str = SkillKind.INSTRUCTION.value, description: str = "",
           instructions: str = "", required_capabilities: list[str] | None = None,
           workflow: list[dict[str, Any]] | None = None, resource_requirements: dict[str, Any] | None = None,
           author: str = "", source: str = "", license: str = "", trust: str = "owner",
           actor_user_id: uuid.UUID | None = None, agent_id: uuid.UUID | None = None) -> Skill:
    kind = SkillKind(kind).value
    slug = slugify(name)
    if session.scalar(select(Skill.id).where(Skill.slug == slug)):
        raise ConflictError(f"A skill named '{slug}' already exists", code="skill_duplicate")
    if len(instructions) > MAX_INSTRUCTIONS:
        raise AppError("Instructions are too long", code="too_long")
    skill = Skill(slug=slug, name=name[:160], kind=kind, description=description[:4000], trust=trust,
                  author=author[:160], source=source[:500], license=license[:120], created_by_user_id=actor_user_id,
                  created_by_agent_id=agent_id, status="draft")
    session.add(skill)
    session.flush()
    session.add(SkillVersion(skill_id=skill.id, version=1, instructions=instructions,
                             required_capabilities=list(required_capabilities or []), workflow=list(workflow or []),
                             resource_requirements=dict(resource_requirements or {}), change_note="initial version"))
    session.flush()
    audit(session, action="skill.create", target_type="skill", target_id=skill.id,
          details={"slug": slug, "kind": kind, "trust": trust, "source": source[:200]}, **_actor(actor_user_id))
    record_event(session, "skill.created", agent_id=agent_id, actor_user_id=actor_user_id,
                 payload={"skill_id": str(skill.id), "slug": slug, "trust": trust})
    return skill


def add_version(session: Session, skill: Skill, *, instructions: str, required_capabilities: list[str],
                workflow: list[dict[str, Any]], resource_requirements: dict[str, Any], change_note: str,
                actor_user_id: uuid.UUID | None) -> SkillVersion:
    if len(instructions) > MAX_INSTRUCTIONS:
        raise AppError("Instructions are too long", code="too_long")
    n = (session.scalar(select(SkillVersion.version).where(SkillVersion.skill_id == skill.id)
                        .order_by(SkillVersion.version.desc()).limit(1)) or 0) + 1
    v = SkillVersion(skill_id=skill.id, version=n, instructions=instructions, required_capabilities=required_capabilities,
                     workflow=workflow, resource_requirements=resource_requirements, change_note=change_note[:500])
    session.add(v)
    skill.current_version = n
    skill.status = "draft"  # every new version must be validated again
    session.flush()
    audit(session, action="skill.version_add", target_type="skill", target_id=skill.id,
          details={"version": n, "change_note": change_note[:200]}, **_actor(actor_user_id))
    record_event(session, "skill.version_added", actor_user_id=actor_user_id,
                 payload={"skill_id": str(skill.id), "version": n})
    return v


def validate(session: Session, skill: Skill, *, actor_user_id: uuid.UUID | None) -> dict[str, Any]:
    """Deterministic checks: referenced capabilities exist, workflow shape, injection markers."""
    v = version(session, skill)
    issues: list[str] = []
    warnings: list[str] = []
    from nemesis.capabilities import catalog

    catalog.sync_catalog(session)
    known = set(session.scalars(select(CapabilityDefinitionRecord.key)))
    for cap in v.required_capabilities:
        if cap not in known:
            issues.append(f"required capability '{cap}' is not in the catalogue")
    for i, step in enumerate(v.workflow):
        if not isinstance(step, dict) or "capability" not in step:
            issues.append(f"workflow step {i} needs a 'capability'")
        elif step["capability"] not in known:
            issues.append(f"workflow step {i}: capability '{step['capability']}' is not in the catalogue")
    for pat in INJECTION_PATTERNS:
        m = pat.search(v.instructions)
        if m:
            warnings.append(f"possible prompt-injection marker: '{v.instructions[max(0, m.start() - 20): m.end() + 20]}'")
    for req in (v.resource_requirements.get("bins") or []):
        warnings.append(f"requires host binary '{req}' — NEMESIS agents have no host access; only sandbox tools exist")
    for req in (v.resource_requirements.get("env") or []):
        warnings.append(f"requires environment variable '{req}' — never exposed to agents")
    result = {"ok": not issues, "issues": issues, "warnings": warnings[:20], "version": v.version}
    v.validation = result
    skill.status = "validated" if not issues else "draft"
    audit(session, action="skill.validate", target_type="skill", target_id=skill.id,
          outcome="success" if not issues else "failure", details={"version": v.version, "issues": len(issues)},
          **_actor(actor_user_id))
    record_event(session, "skill.validated", actor_user_id=actor_user_id,
                 payload={"skill_id": str(skill.id), "ok": not issues, "warnings": len(warnings)})
    return result


def set_trust(session: Session, skill: Skill, trust: str, *, actor_user_id: uuid.UUID) -> Skill:
    if trust not in ("untrusted", "reviewed", "owner"):
        raise AppError("trust must be untrusted, reviewed or owner", code="invalid_trust")
    previous = skill.trust
    skill.trust = trust
    audit(session, action="skill.trust", actor_user_id=actor_user_id, target_type="skill", target_id=skill.id,
          details={"from": previous, "to": trust})
    record_event(session, "skill.trust_changed", actor_user_id=actor_user_id,
                 payload={"skill_id": str(skill.id), "trust": trust})
    return skill


def set_status(session: Session, skill: Skill, status: str, *, actor_user_id: uuid.UUID) -> Skill:
    if status not in ("draft", "disabled"):
        raise AppError("status can only be set to draft or disabled (validation sets 'validated')", code="invalid_status")
    skill.status = status
    audit(session, action="skill.status", actor_user_id=actor_user_id, target_type="skill", target_id=skill.id,
          details={"status": status})
    record_event(session, "skill.status_changed", actor_user_id=actor_user_id,
                 payload={"skill_id": str(skill.id), "status": status})
    return skill


def rollback(session: Session, skill: Skill, number: int, *, actor_user_id: uuid.UUID) -> Skill:
    v = version(session, skill, number)
    previous = skill.current_version
    skill.current_version = v.version
    skill.status = "validated" if (v.validation or {}).get("ok") else "draft"
    audit(session, action="skill.rollback", actor_user_id=actor_user_id, target_type="skill", target_id=skill.id,
          details={"from": previous, "to": number})
    record_event(session, "skill.rolled_back", actor_user_id=actor_user_id,
                 payload={"skill_id": str(skill.id), "from": previous, "to": number})
    return skill


def assign(session: Session, skill: Skill, agent_id: uuid.UUID, *, pinned_version: int | None,
           actor_user_id: uuid.UUID) -> AgentSkill:
    if session.get(Agent, agent_id) is None:
        raise NotFoundError("Agent not found")
    if skill.status != "validated":
        raise AppError("Only validated skills can be assigned", code="skill_not_validated")
    if pinned_version is not None:
        version(session, skill, pinned_version)
    row = session.scalar(select(AgentSkill).where(AgentSkill.agent_id == agent_id, AgentSkill.skill_id == skill.id))
    if row is None:
        row = AgentSkill(agent_id=agent_id, skill_id=skill.id, pinned_version=pinned_version,
                         assigned_by_user_id=actor_user_id)
        session.add(row)
    else:
        row.pinned_version = pinned_version
    session.flush()
    audit(session, action="skill.assign", actor_user_id=actor_user_id, target_type="agent", target_id=agent_id,
          details={"skill": skill.slug, "pinned_version": pinned_version})
    record_event(session, "skill.assigned", agent_id=agent_id, actor_user_id=actor_user_id,
                 payload={"skill_id": str(skill.id), "slug": skill.slug})
    return row


def unassign(session: Session, skill: Skill, agent_id: uuid.UUID, *, actor_user_id: uuid.UUID) -> None:
    row = session.scalar(select(AgentSkill).where(AgentSkill.agent_id == agent_id, AgentSkill.skill_id == skill.id))
    if row is None:
        raise NotFoundError("Skill is not assigned to this agent")
    session.delete(row)
    audit(session, action="skill.unassign", actor_user_id=actor_user_id, target_type="agent", target_id=agent_id,
          details={"skill": skill.slug})
    record_event(session, "skill.unassigned", agent_id=agent_id, actor_user_id=actor_user_id,
                 payload={"skill_id": str(skill.id)})


def assigned(session: Session, agent_id: uuid.UUID) -> list[tuple[AgentSkill, Skill]]:
    rows = session.execute(select(AgentSkill, Skill).join(Skill, Skill.id == AgentSkill.skill_id)
                           .where(AgentSkill.agent_id == agent_id).order_by(Skill.slug))
    return [(a, s) for a, s in rows]


def list_skills(session: Session) -> list[Skill]:
    return list(session.scalars(select(Skill).order_by(Skill.slug)))


# ----------------------------------------------------------------- SKILL.md import / export


def parse_skill_md(text: str) -> dict[str, Any]:
    """Parse an OpenClaw/AgentSkills-style SKILL.md (YAML frontmatter + markdown body)."""
    if len(text) > MAX_INSTRUCTIONS + 10_000:
        raise AppError("SKILL.md is too large", code="too_long")
    m = FRONTMATTER_RE.match(text.lstrip("﻿"))
    if not m:
        raise AppError("SKILL.md must start with YAML frontmatter (--- ... ---)", code="invalid_skill_md")
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as exc:
        raise AppError(f"Invalid YAML frontmatter: {exc}"[:300], code="invalid_skill_md") from exc
    if not isinstance(meta, dict) or not meta.get("name"):
        raise AppError("Frontmatter needs at least 'name'", code="invalid_skill_md")
    oc = ((meta.get("metadata") or {}).get("openclaw") or {}) if isinstance(meta.get("metadata"), dict) else {}
    requires = oc.get("requires") or {}
    return {
        "name": str(meta["name"])[:160], "description": str(meta.get("description") or "")[:4000],
        "instructions": m.group(2).strip(), "license": str(meta.get("license") or "")[:120],
        "resource_requirements": {"bins": list(requires.get("bins") or [])[:20],
                                  "env": list(requires.get("env") or [])[:20],
                                  "config": list(requires.get("config") or [])[:20]},
        "frontmatter": {k: v for k, v in meta.items() if k in ("name", "description", "license", "metadata", "homepage")},
    }


def import_skill_md(session: Session, text: str, *, source: str, actor_user_id: uuid.UUID) -> Skill:
    data = parse_skill_md(text)
    skill = create(session, name=data["name"], kind=SkillKind.INSTRUCTION.value, description=data["description"],
                   instructions=data["instructions"], resource_requirements=data["resource_requirements"],
                   author="imported", source=source or "SKILL.md upload", license=data["license"], trust="untrusted",
                   actor_user_id=actor_user_id)
    audit(session, action="skill.import", actor_user_id=actor_user_id, target_type="skill", target_id=skill.id,
          details={"format": "SKILL.md", "source": source[:200]})
    return skill


def export_skill_md(session: Session, skill: Skill) -> str:
    v = version(session, skill)
    front = {"name": skill.slug, "description": skill.description or skill.name,
             "metadata": {"nemesis": {"version": v.version, "kind": skill.kind, "trust": skill.trust,
                                      "required_capabilities": v.required_capabilities, "workflow": v.workflow}}}
    if skill.license:
        front["license"] = skill.license
    return "---\n" + yaml.safe_dump(front, sort_keys=False).strip() + "\n---\n\n" + v.instructions.strip() + "\n"


def serialize(skill: Skill, session: Session | None = None, detail: bool = False) -> dict[str, Any]:
    out = {"id": str(skill.id), "slug": skill.slug, "name": skill.name, "kind": skill.kind,
           "description": skill.description, "current_version": skill.current_version, "status": skill.status,
           "trust": skill.trust, "author": skill.author, "source": skill.source, "license": skill.license,
           "usage_count": skill.usage_count, "created_at": skill.created_at.isoformat() if skill.created_at else None}
    if detail and session is not None:
        out["versions"] = [{"version": v.version, "instructions": v.instructions,
                            "required_capabilities": v.required_capabilities, "workflow": v.workflow,
                            "resource_requirements": v.resource_requirements, "validation": v.validation,
                            "change_note": v.change_note, "created_at": v.created_at.isoformat()}
                           for v in session.scalars(select(SkillVersion).where(SkillVersion.skill_id == skill.id)
                                                    .order_by(SkillVersion.version))]
        out["assigned_agents"] = [str(a) for a in session.scalars(
            select(AgentSkill.agent_id).where(AgentSkill.skill_id == skill.id))]
    return out
