"""Digital DNA: versioned configuration of identity and behavioural preferences.

DNA describes *orientation and preference* (what an agent gravitates to),
never ability. There are deliberately no fields for intelligence, competence
or weaknesses (constitution §A). Not biological DNA.
"""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.core.errors import AppError, NotFoundError
from nemesis.domain.models import AgentDNA
from nemesis.events.service import record_event

DNA_SCHEMA_VERSION = "1"
DNA_EXPORT_FORMAT = "nemesis.digital-dna"

Item = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Orientation = Annotated[float, Field(ge=0.0, le=1.0)]


class CommunicationStyle(StrEnum):
    CONCISE = "concise"
    DETAILED = "detailed"
    FORMAL = "formal"
    CASUAL = "casual"
    VISIONARY = "visionary"
    TECHNICAL = "technical"


class CollaborationPreference(StrEnum):
    INDEPENDENT = "independent"
    COLLABORATIVE = "collaborative"
    MENTOR = "mentor"
    TEAM_LEAD = "team_lead"


class ProblemSolving(StrEnum):
    FIRST_PRINCIPLES = "first_principles"
    EXPERIMENTAL = "experimental"
    RESEARCH_DRIVEN = "research_driven"
    ITERATIVE = "iterative"
    SYSTEMATIC = "systematic"
    CREATIVE_EXPLORATION = "creative_exploration"


class DigitalDNA(BaseModel):
    """Schema version 1."""

    model_config = ConfigDict(extra="forbid")

    curiosity: Orientation = 0.5
    creativity: Orientation = 0.5
    analytical_orientation: Orientation = 0.5
    research_orientation: Orientation = 0.5
    entrepreneurial_orientation: Orientation = 0.5
    leadership_orientation: Orientation = 0.5
    communication_preference: CommunicationStyle = CommunicationStyle.CONCISE
    collaboration_preference: CollaborationPreference = CollaborationPreference.COLLABORATIVE
    learning_priorities: list[Item] = Field(default_factory=list, max_length=20)
    problem_solving_methods: list[ProblemSolving] = Field(default_factory=lambda: [ProblemSolving.SYSTEMATIC], max_length=6)
    professional_interests: list[Item] = Field(default_factory=list, max_length=20)
    exploration_interests: list[Item] = Field(default_factory=list, max_length=20)
    initial_knowledge_categories: list[Item] = Field(default_factory=list, max_length=20)
    long_term_ambitions: list[Item] = Field(default_factory=list, max_length=10)


class DNAExport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: str = DNA_EXPORT_FORMAT
    schema_version: str = DNA_SCHEMA_VERSION
    dna: DigitalDNA


def current_dna(session: Session, agent_id: uuid.UUID) -> AgentDNA | None:
    return session.scalar(
        select(AgentDNA).where(AgentDNA.agent_id == agent_id).order_by(AgentDNA.version.desc()).limit(1)
    )


def require_dna(session: Session, agent_id: uuid.UUID) -> AgentDNA:
    dna = current_dna(session, agent_id)
    if dna is None:
        raise NotFoundError("Agent has no digital DNA")
    return dna


def dna_history(session: Session, agent_id: uuid.UUID) -> list[AgentDNA]:
    return list(session.scalars(select(AgentDNA).where(AgentDNA.agent_id == agent_id).order_by(AgentDNA.version)))


def write_dna(
    session: Session,
    agent_id: uuid.UUID,
    dna: DigitalDNA,
    *,
    source: str,
    note: str = "",
    actor_user_id: uuid.UUID | None = None,
) -> AgentDNA:
    """Append a new immutable DNA version (no-op if identical to current)."""
    traits = dna.model_dump(mode="json")
    latest = current_dna(session, agent_id)
    if latest is not None and latest.traits == traits:
        return latest
    version = (session.scalar(select(func.max(AgentDNA.version)).where(AgentDNA.agent_id == agent_id)) or 0) + 1
    row = AgentDNA(agent_id=agent_id, version=version, schema_version=DNA_SCHEMA_VERSION, traits=traits,
                   change_note=note[:300], source=source, created_by_user_id=actor_user_id)
    session.add(row)
    session.flush()
    if version > 1:
        changed = sorted(k for k in traits if latest is None or latest.traits.get(k) != traits[k])
        audit(session, action="agent.dna_update", actor_user_id=actor_user_id, target_type="agent", target_id=agent_id,
              details={"version": version, "source": source, "changed": changed})
        record_event(session, "agent.dna_updated", agent_id=agent_id, actor_user_id=actor_user_id,
                     payload={"version": version, "source": source, "changed": changed})
    return row


def export_dna(row: AgentDNA) -> dict[str, Any]:
    return DNAExport(dna=DigitalDNA.model_validate(row.traits)).model_dump(mode="json")


def parse_import(document: dict[str, Any]) -> DigitalDNA:
    if document.get("format") != DNA_EXPORT_FORMAT:
        raise AppError("Not a NEMESIS digital DNA document", code="invalid_dna_document")
    if str(document.get("schema_version")) != DNA_SCHEMA_VERSION:
        raise AppError("Unsupported DNA schema version", code="unsupported_dna_version")
    try:
        return DNAExport.model_validate(document).dna
    except ValidationError as exc:
        raise AppError("DNA document failed validation", code="invalid_dna_document",
                       details=[{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]) from exc
