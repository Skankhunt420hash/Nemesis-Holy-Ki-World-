"""Agent lifecycle state machine."""

from __future__ import annotations

from enum import StrEnum

from nemesis.domain.enums import AgentLifecycleState as S


class TransitionActor(StrEnum):
    USER = "user"  # an authenticated human operator via the API
    RUNTIME = "runtime"  # the (future) agent runtime / scheduler
    SYSTEM = "system"  # platform safety mechanisms (emergency stop, budgets)


TRANSITIONS: dict[S, frozenset[S]] = {
    S.CREATED: frozenset({S.IDLE, S.ARCHIVED}),
    S.IDLE: frozenset({S.QUEUED, S.PAUSED, S.ARCHIVED}),
    S.QUEUED: frozenset({S.THINKING, S.EXECUTING, S.IDLE, S.PAUSED, S.FAILED}),
    S.THINKING: frozenset({S.EXECUTING, S.WAITING_FOR_APPROVAL, S.COMPLETED, S.FAILED, S.PAUSED}),
    S.EXECUTING: frozenset({S.THINKING, S.WAITING_FOR_APPROVAL, S.COMPLETED, S.FAILED, S.PAUSED}),
    S.WAITING_FOR_APPROVAL: frozenset({S.EXECUTING, S.IDLE, S.PAUSED, S.FAILED}),
    S.PAUSED: frozenset({S.IDLE, S.QUEUED, S.ARCHIVED}),
    S.FAILED: frozenset({S.IDLE, S.ARCHIVED}),
    S.COMPLETED: frozenset({S.IDLE, S.ARCHIVED}),
    S.ARCHIVED: frozenset(),
}

# States that represent real work being done. Only the runtime may enter them;
# a human setting an agent to "thinking" would fabricate activity.
RUNTIME_ONLY_TARGETS: frozenset[S] = frozenset(
    {S.QUEUED, S.THINKING, S.EXECUTING, S.WAITING_FOR_APPROVAL, S.COMPLETED, S.FAILED}
)

# States considered "active" for emergency stop purposes.
ACTIVE_STATES: frozenset[S] = frozenset({S.QUEUED, S.THINKING, S.EXECUTING, S.WAITING_FOR_APPROVAL})

SYSTEM_ALLOWED_TARGETS: frozenset[S] = frozenset({S.PAUSED, S.FAILED})


def can_transition(current: S, target: S) -> bool:
    return target in TRANSITIONS[current]


def actor_may_enter(actor: TransitionActor, target: S) -> bool:
    if actor is TransitionActor.RUNTIME:
        return True
    if actor is TransitionActor.SYSTEM:
        return target in SYSTEM_ALLOWED_TARGETS
    return target not in RUNTIME_ONLY_TARGETS


def is_terminal(state: S) -> bool:
    return not TRANSITIONS[state]
