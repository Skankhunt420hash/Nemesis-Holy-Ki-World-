"""Owner ↔ agent conversations.

Every agent reply is produced by the agent's configured model. If no model is
available the request fails with ``no_ai_provider``; there is no scripted
fallback. Task proposals in a reply become AgentTask rows with status
``proposed``; they are never executed without owner approval.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.brain import service as brain_service
from nemesis.brain.adapters import Message
from nemesis.cognition import goals as goal_service
from nemesis.cognition import prompts
from nemesis.cognition.modes import resolve as resolve_mode
from nemesis.cognition.schemas import ChatReply
from nemesis.core.errors import AppError, NotFoundError
from nemesis.domain.enums import GoalStatus, MemoryKind, MemoryTrust, TaskStatus
from nemesis.domain.models import Agent, AgentTask, Conversation, ConversationMessage
from nemesis.events.service import record_event
from nemesis.genesis.dna import current_dna
from nemesis.memory import service as memory

HISTORY_MESSAGES = 8
CHAT_RULES = """You are talking with your owner (the human operator of the platform).
Answer honestly and in character. You cannot perform actions during a conversation; you may
propose up to 3 tasks in task_proposals and the owner decides whether to approve them.
Never claim abilities you do not have."""


def create_conversation(session: Session, agent: Agent, *, user_id: uuid.UUID, title: str) -> Conversation:
    conv = Conversation(agent_id=agent.id, user_id=user_id, title=title or "Conversation")
    session.add(conv)
    session.flush()
    audit(session, action="conversation.create", actor_user_id=user_id, target_type="agent", target_id=agent.id,
          details={"conversation_id": str(conv.id)})
    return conv


def get_conversation(session: Session, agent_id: uuid.UUID, conversation_id: uuid.UUID) -> Conversation:
    conv = session.get(Conversation, conversation_id)
    if conv is None or conv.agent_id != agent_id:
        raise NotFoundError("Conversation not found")
    return conv


def list_conversations(session: Session, agent_id: uuid.UUID) -> list[Conversation]:
    return list(session.scalars(select(Conversation).where(Conversation.agent_id == agent_id)
                                .order_by(Conversation.updated_at.desc())))


def messages(session: Session, conversation_id: uuid.UUID, limit: int = 200) -> list[ConversationMessage]:
    rows = session.scalars(select(ConversationMessage).where(ConversationMessage.conversation_id == conversation_id)
                           .order_by(ConversationMessage.created_at.desc(), ConversationMessage.id.desc()).limit(limit))
    return list(reversed(list(rows)))


def _history(session: Session, conv: Conversation) -> list[Message]:
    out: list[Message] = []
    for m in messages(session, conv.id, HISTORY_MESSAGES):
        if m.status != "ok" or m.role == "system":
            continue
        out.append(Message("user" if m.role == "owner" else "assistant", m.content[:2000]))
    return out


def send_owner_message(session: Session, agent: Agent, conv: Conversation, text: str, *,
                       user_id: uuid.UUID) -> tuple[ConversationMessage, ConversationMessage]:
    """Store the owner's message, ask the model, store the reply.

    The owner message is committed first so it survives a model failure.
    Errors (no provider, budget, provider failure) propagate to the caller
    after an error marker is stored.
    """
    text = text.strip()
    if not text:
        raise AppError("Message must not be empty", code="invalid_message")
    brain = brain_service.resolve_brain(session, agent)  # raises no_ai_provider before anything is stored
    history = _history(session, conv)
    owner_msg = ConversationMessage(conversation_id=conv.id, role="owner", content=text)
    session.add(owner_msg)
    session.commit()

    profile = resolve_mode(agent.performance_mode, agent.custom_limits)
    configured = (agent.memory_config or {}).get("retrieval_limit")
    mem_limit = min(int(configured if configured is not None else profile.memory_retrieval_limit), 8)
    recalled = memory.search(session, agent.id, text, limit=mem_limit) if mem_limit else []
    goals = goal_service.list_goals(session, agent.id, [GoalStatus.ACTIVE.value])
    dna = current_dna(session, agent.id)
    ident = agent.identity
    agent_info = {
        "name": agent.name, "species": agent.species, "specialization": agent.specialization,
        "personality": ident.personality if ident else {}, "communication_style": ident.communication_style if ident else "",
        "interests": ident.interests if ident else [], "motivations": ident.motivations if ident else [],
    }
    data = {
        "relevant_memories": [{"kind": m.kind, "trust": m.trust, "content": m.content[:400]} for m in recalled],
        "active_goals": [{"title": g.title, "progress": g.progress} for g in goals[:5]],
    }
    msgs = [Message("system", prompts.system_prompt(agent_info, dna.traits if dna else None, CHAT_RULES)),
            Message("system", prompts.data_block(data, 3000) + "\n" + prompts.schema_hint(ChatReply)),
            *history, Message("user", text[:4000])]
    stats = brain_service.CallStats()
    try:
        reply = brain_service.generate_structured(session, brain, ChatReply, msgs, agent_id=agent.id, stats=stats,
                                                  max_model_calls=3, max_tokens=700, temperature=0.5)
    except AppError as exc:
        session.rollback()
        session.add(ConversationMessage(conversation_id=conv.id, role="system", status="error",
                                        content=f"No reply: {exc.message}"[:2000]))
        audit(session, action="conversation.reply_failed", actor_user_id=user_id, target_type="agent",
              target_id=agent.id, details={"code": exc.code})
        session.commit()
        raise

    proposals: list[dict[str, Any]] = []
    for p in reply.task_proposals:
        task = AgentTask(agent_id=agent.id, title=p.title, description=p.description, status=TaskStatus.PROPOSED.value,
                         requires_approval=True, proposed_by="agent")
        session.add(task)
        session.flush()
        proposals.append({"task_id": str(task.id), "title": p.title})
    agent_msg = ConversationMessage(
        conversation_id=conv.id, role="agent", content=reply.reply, model_name=brain.model,
        input_tokens=stats.input_tokens, output_tokens=stats.output_tokens, latency_ms=stats.latency_ms,
        structured={"task_proposals": proposals},
    )
    session.add(agent_msg)
    conv.updated_at = agent_msg.created_at or conv.updated_at
    if (agent.memory_config or {}).get("store_conversations", True):
        memory.remember(session, agent.id, kind=MemoryKind.SOCIAL, content=f"My owner told me: {text[:600]}",
                        source=f"conversation:{conv.id}", importance=0.5, confidence=1.0,
                        trust=MemoryTrust.OWNER_PROVIDED)
    audit(session, action="conversation.reply", actor_user_id=user_id, target_type="agent", target_id=agent.id,
          details={"conversation_id": str(conv.id), "model_calls": stats.model_calls,
                   "tokens": stats.input_tokens + stats.output_tokens, "task_proposals": len(proposals)})
    record_event(session, "agent.conversation_reply", agent_id=agent.id, actor_user_id=user_id,
                 payload={"conversation_id": str(conv.id), "task_proposals": len(proposals)})
    session.flush()
    return owner_msg, agent_msg


def decide_task(session: Session, agent: Agent, task_id: uuid.UUID, approve: bool, *, user_id: uuid.UUID) -> AgentTask:
    task = session.get(AgentTask, task_id)
    if task is None or task.agent_id != agent.id:
        raise NotFoundError("Task not found")
    if task.status != TaskStatus.PROPOSED.value:
        raise AppError("Only proposed tasks can be approved or rejected", code="invalid_task_state")
    task.status = TaskStatus.PENDING.value if approve else TaskStatus.CANCELLED.value
    task.requires_approval = False
    audit(session, action="task.approve" if approve else "task.reject", actor_user_id=user_id, target_type="agent",
          target_id=agent.id, details={"task_id": str(task.id)})
    record_event(session, "agent.task_decided", agent_id=agent.id, actor_user_id=user_id,
                 payload={"task_id": str(task.id), "approved": approve})
    return task
