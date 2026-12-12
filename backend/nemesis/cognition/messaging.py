"""Internal agent-to-agent messaging (never e-mail, social media or customers).

Loop protection:
* per-sender hourly limit (NEMESIS_AGENT_MESSAGES_PER_HOUR),
* per-thread message cap (NEMESIS_AGENT_THREAD_MAX_MESSAGES),
* receiving a message NEVER triggers a cycle; recipients read their inbox
  on their own next scheduled cycle.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from nemesis.core.config import get_settings
from nemesis.core.errors import AppError, NotFoundError
from nemesis.core.time import utcnow
from nemesis.domain.enums import AgentLifecycleState, MemoryKind, MemoryTrust, MessageStatus
from nemesis.domain.models import Agent, AgentMessage
from nemesis.events.service import record_event
from nemesis.memory import service as memory


def send(
    session: Session,
    sender_id: uuid.UUID,
    recipient_id: uuid.UUID,
    content: str,
    *,
    thread_id: uuid.UUID | None = None,
    task_id: uuid.UUID | None = None,
    cycle_id: uuid.UUID | None = None,
) -> AgentMessage:
    s = get_settings()
    if sender_id == recipient_id:
        raise AppError("Agents cannot message themselves", code="invalid_recipient")
    recipient = session.get(Agent, recipient_id)
    if recipient is None or recipient.lifecycle_state == AgentLifecycleState.ARCHIVED.value:
        raise NotFoundError("Recipient agent not found")
    if not recipient.is_intelligent:
        raise AppError("Recipient is a simulated creature and cannot read messages", code="invalid_recipient")
    sent_last_hour = session.scalar(
        select(func.count()).select_from(AgentMessage).where(
            AgentMessage.sender_agent_id == sender_id, AgentMessage.created_at >= utcnow() - timedelta(hours=1)
        )
    ) or 0
    if sent_last_hour >= s.agent_messages_per_hour:
        raise AppError("Hourly agent message limit reached", code="message_rate_limited")
    if thread_id is not None:
        in_thread = session.scalar(select(func.count()).select_from(AgentMessage).where(AgentMessage.thread_id == thread_id)) or 0
        if in_thread >= s.agent_thread_max_messages:
            raise AppError("Thread message limit reached (loop protection)", code="thread_limit")
        participants = session.execute(
            select(AgentMessage.sender_agent_id, AgentMessage.recipient_agent_id).where(AgentMessage.thread_id == thread_id).limit(1)
        ).first()
        if participants and {sender_id, recipient_id} != set(participants):
            raise AppError("Thread belongs to other agents", code="invalid_thread")
    msg = AgentMessage(sender_agent_id=sender_id, recipient_agent_id=recipient_id, thread_id=thread_id or uuid.uuid4(),
                       content=content.strip()[:4000], task_id=task_id, cycle_id=cycle_id, status=MessageStatus.QUEUED.value)
    session.add(msg)
    session.flush()
    memory.remember(session, sender_id, kind=MemoryKind.SOCIAL, content=f"Sent message to {recipient.name}: {msg.content[:500]}",
                    source=f"agent_message:{msg.id}", importance=0.4, confidence=1.0, trust=MemoryTrust.SYSTEM_OBSERVED)
    record_event(session, "agent.message_sent", agent_id=sender_id,
                 payload={"message_id": str(msg.id), "recipient_agent_id": str(recipient_id), "thread_id": str(msg.thread_id)})
    return msg


def deliver_inbox(session: Session, agent_id: uuid.UUID, limit: int = 5) -> list[AgentMessage]:
    """Hand queued messages to the recipient (marks them delivered)."""
    msgs = list(session.scalars(
        select(AgentMessage).where(AgentMessage.recipient_agent_id == agent_id, AgentMessage.status == MessageStatus.QUEUED.value)
        .order_by(AgentMessage.created_at).limit(limit)
    ))
    now = utcnow()
    for m in msgs:
        m.status = MessageStatus.DELIVERED.value
        m.delivered_at = now
        sender = session.get(Agent, m.sender_agent_id)
        memory.remember(session, agent_id, kind=MemoryKind.SOCIAL,
                        content=f"Received message from {sender.name if sender else 'unknown agent'}: {m.content[:500]}",
                        source=f"agent_message:{m.id}", importance=0.5, confidence=0.5, trust=MemoryTrust.AGENT_CLAIM)
    return msgs


def list_for_agent(session: Session, agent_id: uuid.UUID, limit: int = 100) -> list[AgentMessage]:
    return list(session.scalars(
        select(AgentMessage).where(or_(AgentMessage.sender_agent_id == agent_id, AgentMessage.recipient_agent_id == agent_id))
        .order_by(AgentMessage.created_at.desc()).limit(limit)
    ))
