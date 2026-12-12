"""Provider error classification."""

from __future__ import annotations

from nemesis.core.errors import AppError


class ProviderError(AppError):
    status_code = 502
    code = "provider_error"
    retryable = False


class ProviderUnavailableError(ProviderError):
    code = "provider_unavailable"
    retryable = True


class ProviderTimeoutError(ProviderError):
    status_code = 504
    code = "provider_timeout"
    retryable = True


class ProviderRateLimitedError(ProviderError):
    code = "provider_rate_limited"
    retryable = True


class ProviderServerError(ProviderError):
    code = "provider_server_error"
    retryable = True


class ProviderAuthError(ProviderError):
    code = "provider_auth_failed"


class ProviderBadRequestError(ProviderError):
    code = "provider_bad_request"


class ProviderInvalidResponseError(ProviderError):
    code = "provider_invalid_response"


class StructuredOutputError(ProviderError):
    """The model answered, but not with output matching the required schema."""

    code = "invalid_model_output"


class NoProviderError(AppError):
    status_code = 409
    code = "no_ai_provider"


class PaidProviderBlockedError(AppError):
    status_code = 403
    code = "paid_provider_blocked"


class CancelledError(AppError):
    status_code = 409
    code = "cancelled"
