from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from nemesis.agents import service
from nemesis.agents.lifecycle import TransitionActor
from nemesis.agents.schemas import TransitionOut, TransitionRequest
from nemesis.core.database import get_db
from nemesis.domain.enums import AgentLifecycleState, PerformanceMode
from nemesis.domain.models import Agent, AgentStateTransition
from nemesis.genesis import service as genesis
from nemesis.genesis.schemas import AgentCreate, AgentOut
from nemesis.security.deps import Principal, require
from nemesis.security.permissions import Permission

router = APIRouter(prefix="/agents", tags=["agents"])


def agent_out(agent: Agent) -> AgentOut:
    out = AgentOut.model_validate(agent)
    out.digital_age_seconds = genesis.digital_age_seconds(agent)
    return out


@router.get("", response_model=list[AgentOut])
def list_agents(
    response: Response,
    q: str | None = Query(None, max_length=120),
    species: str | None = Query(None, max_length=64),
    state: AgentLifecycleState | None = None,
    world_id: uuid.UUID | None = None,
    dimension_id: uuid.UUID | None = None,
    intelligent: bool | None = None,
    mode: PerformanceMode | None = None,
    specialization: str | None = Query(None, max_length=120),
    include_archived: bool = True,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: Principal = Depends(require(Permission.AGENTS_READ)),
    db: Session = Depends(get_db),
) -> list[AgentOut]:
    rows, total = genesis.search_agents(
        db, q=q, species=species, state=state.value if state else None, world_id=world_id, dimension_id=dimension_id,
        intelligent=intelligent, mode=mode.value if mode else None, specialization=specialization,
        include_archived=include_archived, limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(total)
    return [agent_out(a) for a in rows]


@router.post("", response_model=AgentOut, status_code=201)
def create_agent(
    body: AgentCreate, principal: Principal = Depends(require(Permission.AGENTS_WRITE)), db: Session = Depends(get_db)
) -> AgentOut:
    agent = genesis.create_agent(db, body, actor_user_id=principal.user.id)
    db.commit()
    return agent_out(service.get_agent(db, agent.id))


@router.get("/{agent_id}", response_model=AgentOut)
def get_agent(
    agent_id: uuid.UUID, _: Principal = Depends(require(Permission.AGENTS_READ)), db: Session = Depends(get_db)
) -> AgentOut:
    return agent_out(service.get_agent(db, agent_id))


@router.post("/{agent_id}/transitions", response_model=TransitionOut, status_code=201)
def transition(
    agent_id: uuid.UUID,
    body: TransitionRequest,
    principal: Principal = Depends(require(Permission.AGENTS_LIFECYCLE)),
    db: Session = Depends(get_db),
) -> AgentStateTransition:
    """Administrative transition by a human operator.

    Only administrative states (idle, paused, archived) can be entered here;
    work states are reserved for the agent runtime.
    """
    agent = service.get_agent(db, agent_id)
    record = service.transition_agent(
        db, agent, body.to_state, actor=TransitionActor.USER, actor_user_id=principal.user.id, reason=body.reason
    )
    db.commit()
    return record


@router.get("/{agent_id}/transitions", response_model=list[TransitionOut])
def transitions(
    agent_id: uuid.UUID, _: Principal = Depends(require(Permission.AGENTS_READ)), db: Session = Depends(get_db)
) -> list[AgentStateTransition]:
    service.get_agent(db, agent_id)
    return service.list_transitions(db, agent_id)
