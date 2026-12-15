"""AI provider configuration (Neural Brain Console)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.brain import service
from nemesis.core.config import get_settings
from nemesis.core.database import get_db
from nemesis.domain.enums import CostClass, ProviderKind
from nemesis.domain.models import AIProvider
from nemesis.security.deps import Principal, require
from nemesis.security.permissions import Permission

router = APIRouter(prefix="/providers", tags=["providers"])

# Only variables in this namespace may be referenced, so a provider can never
# be pointed at the application's own secrets (e.g. NEMESIS_SECRET_KEY).
API_KEY_ENV_PATTERN = r"^NEMESIS_PROVIDER_[A-Z0-9_]{1,80}$"
STRUCTURED = r"^(json_schema|json_object_schema|prompt_only)$"


class ProviderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    kind: ProviderKind
    base_url: str = Field(min_length=8, max_length=500, pattern=r"^https?://[^\s]+$")
    api_key_env: str | None = Field(default=None, pattern=API_KEY_ENV_PATTERN)
    default_model: str | None = Field(default=None, max_length=200)
    is_paid: bool = False
    enabled: bool = True
    timeout_seconds: float | None = Field(default=None, ge=1, le=900)  # None → NEMESIS_PROVIDER_DEFAULT_TIMEOUT_SECONDS
    max_retries: int = Field(default=1, ge=0, le=5)
    context_limit_tokens: int = Field(default=8192, ge=512, le=2_000_000)
    structured_output: str = Field(default="json_schema", pattern=STRUCTURED)
    cost_class: CostClass | None = None  # default: local for localhost/mock, paid if is_paid, else unknown


class ProviderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_url: str | None = Field(default=None, min_length=8, max_length=500, pattern=r"^https?://[^\s]+$")
    api_key_env: str | None = Field(default=None, pattern=API_KEY_ENV_PATTERN)
    default_model: str | None = Field(default=None, max_length=200)
    is_paid: bool | None = None
    enabled: bool | None = None
    timeout_seconds: float | None = Field(default=None, ge=1, le=900)
    max_retries: int | None = Field(default=None, ge=0, le=5)
    context_limit_tokens: int | None = Field(default=None, ge=512, le=2_000_000)
    structured_output: str | None = Field(default=None, pattern=STRUCTURED)
    cost_class: CostClass | None = None


class ProviderOut(BaseModel):
    """Never contains a secret: only the *name* of the env var holding the key."""

    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    kind: str
    base_url: str
    api_key_env: str | None
    default_model: str | None
    is_paid: bool
    enabled: bool
    timeout_seconds: float
    max_retries: int
    context_limit_tokens: int
    structured_output: str
    status: str
    last_checked_at: datetime | None
    last_error: str | None
    last_latency_ms: int | None
    consecutive_failures: int
    cost_class: str
    capability_metadata: dict[str, Any]
    rate_limited_until: datetime | None
    discovered_models: list[Any]
    total_requests: int
    total_input_tokens: int
    total_output_tokens: int
    created_at: datetime


class TestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = Field(default=None, max_length=200)


@router.get("", response_model=list[ProviderOut])
def list_providers(_: Principal = Depends(require(Permission.PROVIDERS_READ)), db: Session = Depends(get_db)) -> list[AIProvider]:
    return service.list_providers(db)


@router.post("", response_model=ProviderOut, status_code=201)
def create_provider(body: ProviderCreate, principal: Principal = Depends(require(Permission.PROVIDERS_WRITE)),
                    db: Session = Depends(get_db)) -> AIProvider:
    data = body.model_dump(mode="json")
    if data["timeout_seconds"] is None:
        data["timeout_seconds"] = get_settings().provider_default_timeout_seconds
    provider = service.create_provider(db, data, actor_user_id=principal.user.id)
    db.commit()
    return provider


@router.get("/{provider_id}", response_model=ProviderOut)
def get_provider(provider_id: uuid.UUID, _: Principal = Depends(require(Permission.PROVIDERS_READ)),
                 db: Session = Depends(get_db)) -> AIProvider:
    return service.get_provider(db, provider_id)


@router.patch("/{provider_id}", response_model=ProviderOut)
def update_provider(provider_id: uuid.UUID, body: ProviderUpdate,
                    principal: Principal = Depends(require(Permission.PROVIDERS_WRITE)),
                    db: Session = Depends(get_db)) -> AIProvider:
    provider = service.update_provider(db, provider_id, body.model_dump(exclude_unset=True, mode="json"),
                                       actor_user_id=principal.user.id)
    db.commit()
    return provider


@router.post("/{provider_id}/test")
def test_provider(provider_id: uuid.UUID, body: TestRequest | None = None,
                  principal: Principal = Depends(require(Permission.PROVIDERS_WRITE)),
                  db: Session = Depends(get_db)) -> dict:
    provider = service.get_provider(db, provider_id)
    result = service.test_connection(db, provider, body.model if body else None)
    audit(db, action="provider.test", actor_user_id=principal.user.id, target_type="ai_provider", target_id=provider.id,
          outcome="success" if result.get("completion_ok") else "error", details={"error_code": result.get("error_code")})
    db.commit()
    return result


@router.get("/{provider_id}/models")
def provider_models(provider_id: uuid.UUID, principal: Principal = Depends(require(Permission.PROVIDERS_WRITE)),
                    db: Session = Depends(get_db)) -> dict:
    provider = service.get_provider(db, provider_id)
    try:
        models = service.discover_models(db, provider)
    finally:
        db.commit()  # persist provider status either way
    return {"models": models}
