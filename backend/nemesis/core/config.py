"""Environment-based configuration.

All settings are read from environment variables prefixed with ``NEMESIS_``
(or from a ``.env`` file). There are deliberately no insecure defaults for
secrets: the application refuses to start without ``NEMESIS_SECRET_KEY``.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Annotated

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NEMESIS_",
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Environment = Environment.DEVELOPMENT
    database_url: str = Field(..., description="SQLAlchemy URL, e.g. postgresql+psycopg://...")
    secret_key: SecretStr = Field(..., description="Server-side key used to hash session tokens.")

    log_level: str = "INFO"
    log_json: bool = True

    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:5173"])

    session_ttl_minutes: int = Field(default=720, ge=5, le=60 * 24 * 30)
    login_rate_limit_per_minute: int = Field(default=10, ge=1, le=1000)
    write_rate_limit_per_minute: int = Field(default=240, ge=1, le=100_000)

    # Practical limits (the architecture imposes no fixed conceptual limit).
    max_worlds: int = Field(default=10_000, ge=1)
    max_portals_per_world: int = Field(default=1_000, ge=1)

    # Safety gates. Both are disabled by default and Phase 01 has no
    # implementation behind them: enabling them does not grant any capability.
    external_execution_enabled: bool = False
    paid_services_enabled: bool = False

    expose_api_docs: bool = True

    # --- Phase 02: Genesis Engine -------------------------------------------
    max_agents: int = Field(default=1_000, ge=1, description="Population limit (intelligent + simulated)")
    max_clones_per_agent: int = Field(default=20, ge=0)
    max_clone_generation: int = Field(default=5, ge=0)
    # Hard caps applied on top of every performance mode (including CUSTOM).
    cycle_max_model_calls: int = Field(default=8, ge=1, le=100)
    cycle_max_runtime_seconds: int = Field(default=900, ge=10, le=86_400)
    cycle_max_operations: int = Field(default=6, ge=0, le=50)
    global_max_concurrent_cycles: int = Field(default=2, ge=1, le=64)
    scheduler_tick_seconds: float = Field(default=5.0, ge=0.1, le=3600)
    job_lease_seconds: int = Field(default=180, ge=10, le=86_400)
    agent_messages_per_hour: int = Field(default=10, ge=0, le=10_000)
    agent_thread_max_messages: int = Field(default=8, ge=1, le=1_000)
    # Default budgets (per rolling day) for new agents and for the whole system.
    default_agent_daily_model_calls: int = Field(default=60, ge=0)
    default_agent_daily_tokens: int = Field(default=150_000, ge=0)
    default_agent_daily_capability_calls: int = Field(default=200, ge=0)
    global_daily_model_calls: int = Field(default=1_000, ge=0)
    global_daily_tokens: int = Field(default=2_000_000, ge=0)
    provider_default_timeout_seconds: float = Field(default=120.0, gt=0, le=3600)
    # Mock providers exist ONLY for labelled automated tests.
    allow_mock_provider: bool = False

    @field_validator("secret_key")
    @classmethod
    def _secret_strength(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if len(raw) < 32:
            raise ValueError("NEMESIS_SECRET_KEY must be at least 32 characters long")
        lowered = raw.lower()
        if "change-me" in lowered or "changeme" in lowered or "replace" in lowered:
            raise ValueError("NEMESIS_SECRET_KEY still contains a placeholder value")
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            raw = value.strip()
            if raw.startswith("["):
                import json

                return json.loads(raw)
            return [item.strip() for item in raw.split(",") if item.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
