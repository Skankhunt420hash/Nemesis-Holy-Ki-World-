"""World management service (foundation for the future World Builder)."""

from __future__ import annotations

import re
import secrets
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from nemesis.audit.service import audit
from nemesis.core.config import get_settings
from nemesis.core.errors import AppError, ConflictError, LimitExceededError, NotFoundError
from nemesis.domain.models import Dimension, PortalConnection, World
from nemesis.events.service import EventType, record_event
from nemesis.worlds.schemas import PortalCreate, WorldConfig, WorldCreate, WorldUpdate


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:60] or "world"


def _unique_slug(session: Session, base: str) -> str:
    candidate = base
    while session.scalar(select(World.id).where(World.slug == candidate)) is not None:
        candidate = f"{base[:60]}-{secrets.token_hex(3)}"
    return candidate


def _new_designation(session: Session) -> str:
    while True:
        candidate = f"D-{secrets.token_hex(3).upper()}"
        if session.scalar(select(Dimension.id).where(Dimension.designation == candidate)) is None:
            return candidate


def get_world(session: Session, world_id: uuid.UUID) -> World:
    world = session.scalar(select(World).options(selectinload(World.dimensions)).where(World.id == world_id))
    if world is None:
        raise NotFoundError("World not found")
    return world


def list_worlds(session: Session, *, limit: int = 100, offset: int = 0) -> tuple[list[World], int]:
    total = session.scalar(select(func.count()).select_from(World)) or 0
    worlds = list(session.scalars(select(World).order_by(World.created_at.asc()).limit(limit).offset(offset)))
    return worlds, total


def create_world(
    session: Session, data: WorldCreate, *, actor_user_id: uuid.UUID | None, is_dev_fixture: bool = False
) -> World:
    count = session.scalar(select(func.count()).select_from(World)) or 0
    if count >= get_settings().max_worlds:
        raise LimitExceededError("Configured maximum number of worlds reached")

    if data.slug:
        if session.scalar(select(World.id).where(World.slug == data.slug)) is not None:
            raise ConflictError("A world with this slug already exists")
        slug = data.slug
    else:
        slug = _unique_slug(session, _slugify(data.name))

    dim = data.primary_dimension
    designation = dim.designation or _new_designation(session)
    if session.scalar(select(Dimension.id).where(Dimension.designation == designation)) is not None:
        raise ConflictError("A dimension with this designation already exists")

    world = World(
        slug=slug,
        name=data.name,
        description=data.description,
        status=data.status.value,
        config=data.config.model_dump(mode="json"),
        is_dev_fixture=is_dev_fixture,
        owner_user_id=actor_user_id,
        version=1,
    )
    world.dimensions.append(
        Dimension(
            designation=designation,
            name=dim.name or f"{data.name} Prime",
            is_primary=True,
            coordinates=dim.coordinates.model_dump(),
            config={},
        )
    )
    session.add(world)
    try:
        session.flush()
    except IntegrityError as exc:
        raise ConflictError("World conflicts with an existing record") from exc

    audit(
        session,
        action="world.create",
        actor_user_id=actor_user_id,
        actor_type="user" if actor_user_id else "system",
        target_type="world",
        target_id=world.id,
        details={"dev_fixture": is_dev_fixture},
    )
    record_event(
        session,
        EventType.WORLD_CREATED,
        world_id=world.id,
        actor_user_id=actor_user_id,
        payload={"slug": world.slug, "name": world.name, "designation": designation, "dev_fixture": is_dev_fixture},
    )
    return world


def update_world(session: Session, world_id: uuid.UUID, data: WorldUpdate, *, actor_user_id: uuid.UUID) -> World:
    world = get_world(session, world_id)
    if data.expected_version is not None and data.expected_version != world.version:
        raise ConflictError(
            "World was modified by someone else", details={"current_version": world.version}, code="version_conflict"
        )

    changes: dict[str, object] = {}
    if data.name is not None and data.name.strip() != world.name:
        if not data.name.strip():
            raise AppError("name must not be blank", code="validation_error")
        changes["name"] = [world.name, data.name.strip()]
        world.name = data.name.strip()
    if data.description is not None and data.description != world.description:
        changes["description"] = True
        world.description = data.description
    if data.status is not None and data.status.value != world.status:
        changes["status"] = [world.status, data.status.value]
        world.status = data.status.value
    if data.config is not None:
        patch = data.config.model_dump(exclude_none=True, mode="json")
        merged = WorldConfig.model_validate({**world.config, **patch}).model_dump(mode="json")
        diff = {k: [world.config.get(k), v] for k, v in merged.items() if world.config.get(k) != v}
        if diff:
            changes["config"] = diff
            world.config = merged

    if not changes:
        return world

    world.version += 1
    session.flush()
    audit(
        session,
        action="world.update",
        actor_user_id=actor_user_id,
        target_type="world",
        target_id=world.id,
        details={"changes": changes, "version": world.version},
    )
    record_event(
        session,
        EventType.WORLD_UPDATED,
        world_id=world.id,
        actor_user_id=actor_user_id,
        payload={"changes": changes, "version": world.version},
    )
    return world


def register_portal(session: Session, data: PortalCreate, *, actor_user_id: uuid.UUID) -> PortalConnection:
    source = session.get(World, data.source_world_id)
    target = session.get(World, data.target_world_id)
    missing = [str(w_id) for w_id, w in ((data.source_world_id, source), (data.target_world_id, target)) if w is None]
    if missing:
        raise NotFoundError("Portal endpoint world does not exist", details={"missing_world_ids": missing})
    assert source is not None and target is not None

    existing = session.scalar(
        select(PortalConnection).where(
            or_(
                (PortalConnection.source_world_id == source.id) & (PortalConnection.target_world_id == target.id),
                (PortalConnection.source_world_id == target.id)
                & (PortalConnection.target_world_id == source.id)
                & PortalConnection.bidirectional.is_(True),
            )
        )
    )
    if existing is not None:
        raise ConflictError("A portal between these worlds already exists", details={"portal_id": str(existing.id)})

    limit = get_settings().max_portals_per_world
    for world in (source, target):
        n = session.scalar(
            select(func.count())
            .select_from(PortalConnection)
            .where(or_(PortalConnection.source_world_id == world.id, PortalConnection.target_world_id == world.id))
        )
        if (n or 0) >= limit:
            raise LimitExceededError(f"World {world.slug} reached the configured portal limit")

    portal = PortalConnection(
        source_world_id=source.id,
        target_world_id=target.id,
        name=data.name or f"{source.name} {'<->' if data.bidirectional else '->'} {target.name}"[:120],
        bidirectional=data.bidirectional,
        created_by_user_id=actor_user_id,
    )
    session.add(portal)
    try:
        session.flush()
    except IntegrityError as exc:
        raise ConflictError("A portal between these worlds already exists") from exc

    audit(
        session,
        action="portal.register",
        actor_user_id=actor_user_id,
        target_type="portal",
        target_id=portal.id,
        details={"source": str(source.id), "target": str(target.id)},
    )
    for world_id in {source.id, target.id}:
        record_event(
            session,
            EventType.PORTAL_REGISTERED,
            world_id=world_id,
            actor_user_id=actor_user_id,
            payload={
                "portal_id": str(portal.id),
                "source_world_id": str(source.id),
                "target_world_id": str(target.id),
                "bidirectional": portal.bidirectional,
            },
        )
    return portal


def list_portals(session: Session, *, world_id: uuid.UUID | None = None) -> list[PortalConnection]:
    stmt = select(PortalConnection).order_by(PortalConnection.created_at.asc())
    if world_id is not None:
        stmt = stmt.where(
            or_(PortalConnection.source_world_id == world_id, PortalConnection.target_world_id == world_id)
        )
    return list(session.scalars(stmt))
