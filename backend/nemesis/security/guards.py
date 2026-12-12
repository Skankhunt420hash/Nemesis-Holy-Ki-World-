"""Default-deny gates for consequential capabilities.

Phase 01 contains *no* external execution or paid-service integration. These
guards exist so later phases have one place to enforce the policy, and so the
default (disabled) is tested from day one.
"""

from __future__ import annotations

from nemesis.core.config import get_settings
from nemesis.core.errors import FeatureDisabledError


def ensure_external_execution_allowed() -> None:
    if not get_settings().external_execution_enabled:
        raise FeatureDisabledError("External execution is disabled by configuration")
    # Even when enabled, no isolated sandbox exists yet in Phase 01.
    raise FeatureDisabledError("No isolated execution environment is available in this phase")


def ensure_paid_services_allowed() -> None:
    if not get_settings().paid_services_enabled:
        raise FeatureDisabledError("Paid services are disabled by configuration")
    raise FeatureDisabledError("No paid provider adapters exist in this phase")
