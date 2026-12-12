import pytest
from pydantic import ValidationError

from nemesis.core.config import Settings
from nemesis.core.errors import FeatureDisabledError
from nemesis.security.guards import ensure_external_execution_allowed, ensure_paid_services_allowed


def test_secret_key_required(monkeypatch):
    monkeypatch.delenv("NEMESIS_SECRET_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.mark.parametrize("value", ["short", "change-me-change-me-change-me-change-me", "x" * 10])
def test_weak_or_placeholder_secret_rejected(monkeypatch, value):
    monkeypatch.setenv("NEMESIS_SECRET_KEY", value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_safety_flags_default_disabled(monkeypatch):
    monkeypatch.delenv("NEMESIS_EXTERNAL_EXECUTION_ENABLED", raising=False)
    monkeypatch.delenv("NEMESIS_PAID_SERVICES_ENABLED", raising=False)
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.external_execution_enabled is False
    assert s.paid_services_enabled is False


def test_guards_deny_by_default():
    with pytest.raises(FeatureDisabledError):
        ensure_external_execution_allowed()
    with pytest.raises(FeatureDisabledError):
        ensure_paid_services_allowed()


def test_cors_origins_comma_separated(monkeypatch):
    monkeypatch.setenv("NEMESIS_CORS_ORIGINS", "http://a.test, http://b.test")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.cors_origins == ["http://a.test", "http://b.test"]
