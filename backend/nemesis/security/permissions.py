"""Role-based permission model for human users.

Simulated authority (kings, CEOs, elected leaders) is *never* mapped to these
permissions. Agents will receive their own capability-scoped permissions in
later phases; they can never be granted user roles.
"""

from __future__ import annotations

from enum import StrEnum

from nemesis.domain.enums import UserRole


class Permission(StrEnum):
    WORLDS_READ = "worlds:read"
    WORLDS_WRITE = "worlds:write"
    PORTALS_READ = "portals:read"
    PORTALS_WRITE = "portals:write"
    AGENTS_READ = "agents:read"
    AGENTS_WRITE = "agents:write"
    AGENTS_LIFECYCLE = "agents:lifecycle"
    EVENTS_READ = "events:read"
    AUDIT_READ = "audit:read"
    USERS_READ = "users:read"
    USERS_WRITE = "users:write"
    USERS_MANAGE_ROLES = "users:manage_roles"
    SYSTEM_EMERGENCY_STOP = "system:emergency_stop"
    # Phase 02 — Genesis Engine
    AGENTS_CONTROL = "agents:control"  # run cycles, start/pause/resume/stop, clone, migrate
    AGENTS_CHAT = "agents:chat"
    MEMORIES_READ = "memories:read"
    MEMORIES_WRITE = "memories:write"  # create/edit/delete memories, edit DNA
    CAPABILITIES_MANAGE = "capabilities:manage"  # grant/revoke agent capabilities
    PROVIDERS_READ = "providers:read"
    PROVIDERS_WRITE = "providers:write"
    SCHEDULER_CONTROL = "scheduler:control"
    # Phase 03 — Universal Capability Engine
    CAPABILITIES_READ = "capabilities:read"  # catalogue, executions, policies, research, workspaces (read)
    CAPABILITIES_RUN = "capabilities:run"  # owner-started capability runs on behalf of an agent, cancel
    AUTHORIZATIONS_DECIDE = "authorizations:decide"  # approve/reject restricted agent actions
    POLICIES_WRITE = "policies:write"  # autonomy policies + assignment
    ARTIFACTS_READ = "artifacts:read"
    ARTIFACTS_MANAGE = "artifacts:manage"  # delete, change access
    WORKSPACES_WRITE = "workspaces:write"
    FORGE_WRITE = "forge:write"  # projects, owner code, tests, development runs
    FORGE_REGISTER = "forge:register"  # register / rollback / disable capabilities
    SKILLS_WRITE = "skills:write"
    SKILLS_TRUST = "skills:trust"
    ACQUISITION_WRITE = "acquisition:write"
    INTEGRATIONS_READ = "integrations:read"
    INTEGRATIONS_WRITE = "integrations:write"


_VIEWER = {
    Permission.WORLDS_READ,
    Permission.PORTALS_READ,
    Permission.AGENTS_READ,
    Permission.EVENTS_READ,
}
_OPERATOR = _VIEWER | {
    Permission.WORLDS_WRITE,
    Permission.PORTALS_WRITE,
    Permission.AGENTS_WRITE,
    Permission.AGENTS_LIFECYCLE,
    Permission.AGENTS_CONTROL,
    Permission.AGENTS_CHAT,
    Permission.MEMORIES_READ,
    Permission.MEMORIES_WRITE,
    Permission.PROVIDERS_READ,
    Permission.CAPABILITIES_READ,
    Permission.CAPABILITIES_RUN,
    Permission.ARTIFACTS_READ,
    Permission.WORKSPACES_WRITE,
    Permission.FORGE_WRITE,
    Permission.SKILLS_WRITE,
    Permission.ACQUISITION_WRITE,
    Permission.INTEGRATIONS_READ,
}
_ADMIN = _OPERATOR | {
    Permission.AUDIT_READ,
    Permission.USERS_READ,
    Permission.USERS_WRITE,
    Permission.SYSTEM_EMERGENCY_STOP,
    Permission.CAPABILITIES_MANAGE,
    Permission.PROVIDERS_WRITE,
    Permission.SCHEDULER_CONTROL,
    Permission.AUTHORIZATIONS_DECIDE,
    Permission.POLICIES_WRITE,
    Permission.ARTIFACTS_MANAGE,
    Permission.FORGE_REGISTER,
    Permission.SKILLS_TRUST,
    Permission.INTEGRATIONS_WRITE,
}
_OWNER = _ADMIN | {Permission.USERS_MANAGE_ROLES}

ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.VIEWER: frozenset(_VIEWER),
    UserRole.OPERATOR: frozenset(_OPERATOR),
    UserRole.ADMIN: frozenset(_ADMIN),
    UserRole.OWNER: frozenset(_OWNER),
}


def permissions_for(role: str) -> frozenset[Permission]:
    try:
        return ROLE_PERMISSIONS[UserRole(role)]
    except ValueError:
        return frozenset()


def has_permission(role: str, permission: Permission) -> bool:
    return permission in permissions_for(role)
