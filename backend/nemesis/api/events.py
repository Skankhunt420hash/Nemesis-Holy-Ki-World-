from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from nemesis.core.database import get_db
from nemesis.events.service import list_events, serialize
from nemesis.security.deps import Principal, require
from nemesis.security.permissions import Permission

router = APIRouter(prefix="/events", tags=["events"])


@router.get("")
def get_events(
    after_id: int | None = Query(None, ge=0, description="Cursor: return events with id > after_id, ascending"),
    event_type: str | None = Query(None, max_length=64),
    world_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    limit: int = Query(100, ge=1, le=500),
    _: Principal = Depends(require(Permission.EVENTS_READ)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Recorded system events. Without ``after_id`` returns the newest first.

    The cursor form is the polling interface the 3D frontend can use until a
    push transport (WebSocket/SSE) is added.
    """
    events = list_events(db, after_id=after_id, event_type=event_type, world_id=world_id, agent_id=agent_id, limit=limit)
    items = [serialize(e) for e in events]
    next_cursor = max((e.id for e in events), default=after_id)
    return {"items": items, "next_after_id": next_cursor}
