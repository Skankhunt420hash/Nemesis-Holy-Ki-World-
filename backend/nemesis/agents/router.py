from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from nemesis.agents import service
from nemesis.agents.lifecycle import TransitionActor
from nemesis.agents.schemas import AgentCreate, AgentOut, TransitionOut, TransitionRequest
from nemesis.core.database import get_db
from nemesis.domain.models import Agent, AgentStateTransition
from nemesis.security.deps import Principal, require
from nemesis.security.permissions import Permission

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("", response_model=list[AgentOut])
def list_agents(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: Principal = Depends(require(Permission.AGENTS_READ)),
    db: Session = Depends(get_db),
) -> list[Agent]:
    return service.list_agents(db, limit=limit, offset=offset)


@router.post("", response_model=AgentOut, status_code=201)
def create_agent(
    body: AgentCreate, principal: Principal = Depends(require(Permission.AGENTS_WRITE)), db: Session = Depends(get_db)
) -> Agent:
    agent = service.create_agent(db, body, actor_user_id=principal.user.id)
    db.commit()
    return service.get_agent(db, agent.id)


@router.get("/{agent_id}", response_model=AgentOut)
def get_agent(
    agent_id: uuid.UUID, _: Principal = Depends(require(Permission.AGENTS_READ)), db: Session = Depends(get_db)
) -> Agent:
    return service.get_agent(db, agent_id)


@router.post("/{agent_id}/transitions", response_model=TransitionOut, status_code=201)
def transition(
    agent_id: uuid.UUID,
    body: TransitionRequest,
    principal: Principal = Depends(require(Permission.AGENTS_LIFECYCLE)),
    db: Session = Depends(get_db),
) -> AgentStateTransition:
    """Administrative transition by a human operator.

    Only administrative states (idle, paused, archived) can be entered here;
    work states are reserved for the future agent runtime.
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
