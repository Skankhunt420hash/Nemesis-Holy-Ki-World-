from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from nemesis.core.database import get_db
from nemesis.domain.models import PortalConnection, World
from nemesis.security.deps import Principal, require
from nemesis.security.permissions import Permission
from nemesis.worlds import service
from nemesis.worlds.schemas import PortalCreate, PortalOut, WorldCreate, WorldOut, WorldSummary, WorldUpdate

router = APIRouter(tags=["worlds"])


@router.get("/worlds", response_model=list[WorldSummary])
def list_worlds(
    response: Response,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: Principal = Depends(require(Permission.WORLDS_READ)),
    db: Session = Depends(get_db),
) -> list[World]:
    worlds, total = service.list_worlds(db, limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(total)
    return worlds


@router.post("/worlds", response_model=WorldOut, status_code=201)
def create_world(
    body: WorldCreate, principal: Principal = Depends(require(Permission.WORLDS_WRITE)), db: Session = Depends(get_db)
) -> World:
    world = service.create_world(db, body, actor_user_id=principal.user.id)
    db.commit()
    return service.get_world(db, world.id)


@router.get("/worlds/{world_id}", response_model=WorldOut)
def get_world(
    world_id: uuid.UUID, _: Principal = Depends(require(Permission.WORLDS_READ)), db: Session = Depends(get_db)
) -> World:
    return service.get_world(db, world_id)


@router.patch("/worlds/{world_id}", response_model=WorldOut)
def update_world(
    world_id: uuid.UUID,
    body: WorldUpdate,
    principal: Principal = Depends(require(Permission.WORLDS_WRITE)),
    db: Session = Depends(get_db),
) -> World:
    world = service.update_world(db, world_id, body, actor_user_id=principal.user.id)
    db.commit()
    return service.get_world(db, world.id)


@router.get("/worlds/{world_id}/portals", response_model=list[PortalOut])
def world_portals(
    world_id: uuid.UUID, _: Principal = Depends(require(Permission.PORTALS_READ)), db: Session = Depends(get_db)
) -> list[PortalConnection]:
    service.get_world(db, world_id)
    return service.list_portals(db, world_id=world_id)


@router.get("/portals", response_model=list[PortalOut])
def list_portals(
    _: Principal = Depends(require(Permission.PORTALS_READ)), db: Session = Depends(get_db)
) -> list[PortalConnection]:
    return service.list_portals(db)


@router.post("/portals", response_model=PortalOut, status_code=201)
def register_portal(
    body: PortalCreate, principal: Principal = Depends(require(Permission.PORTALS_WRITE)), db: Session = Depends(get_db)
) -> PortalConnection:
    portal = service.register_portal(db, body, actor_user_id=principal.user.id)
    db.commit()
    return portal
