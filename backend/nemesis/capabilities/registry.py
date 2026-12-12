"""Capability registry contract.

A capability is a versioned, permission-aware adapter (LLM provider, tool,
integration). Phase 01 ships only the in-memory registry contract and an
empty registry — no capability is installed or executable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class AdapterKind(StrEnum):
    LLM_PROVIDER = "llm_provider"
    TOOL = "tool"
    INTEGRATION = "integration"
    MEDIA_GENERATION = "media_generation"
    DEV_ENVIRONMENT = "dev_environment"


class ValidationState(StrEnum):
    UNVALIDATED = "unvalidated"
    SECURITY_REVIEWED = "security_reviewed"
    TESTED = "tested"
    APPROVED = "approved"
    REJECTED = "rejected"


@dataclass(frozen=True)
class CapabilityDescriptor:
    key: str  # e.g. "llm.local.ollama", "tool.web_search"
    version: str
    kind: AdapterKind
    description: str
    is_paid: bool = False
    requires_network: bool = False
    risk_level: str = "low"
    validation: ValidationState = ValidationState.UNVALIDATED
    tags: frozenset[str] = field(default_factory=frozenset)


class CapabilityRegistry:
    """In-memory registry. Only APPROVED capabilities are usable."""

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], CapabilityDescriptor] = {}

    def register(self, descriptor: CapabilityDescriptor) -> None:
        key = (descriptor.key, descriptor.version)
        if key in self._items:
            raise ValueError(f"Capability {descriptor.key}@{descriptor.version} already registered")
        self._items[key] = descriptor

    def usable(self, key: str, version: str) -> bool:
        item = self._items.get((key, version))
        return item is not None and item.validation is ValidationState.APPROVED

    def list(self) -> list[CapabilityDescriptor]:
        return sorted(self._items.values(), key=lambda d: (d.key, d.version))


registry = CapabilityRegistry()
