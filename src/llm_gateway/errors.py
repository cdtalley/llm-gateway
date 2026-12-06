"""Gateway-level errors. Each carries the HTTP status the API layer should return."""

from __future__ import annotations


class GatewayError(Exception):
    status = 500
    code = "gateway_error"

    def __init__(self, message: str, *, headers: dict[str, str] | None = None, **details) -> None:
        super().__init__(message)
        self.message = message
        self.headers = headers or {}
        self.details = details


class Unauthorized(GatewayError):
    status = 401
    code = "unauthorized"


class BadRequest(GatewayError):
    status = 400
    code = "bad_request"


class RateLimited(GatewayError):
    status = 429
    code = "rate_limited"


class BudgetExceeded(GatewayError):
    status = 402
    code = "budget_exceeded"


class PIIBlocked(GatewayError):
    status = 422
    code = "pii_blocked"


class NoProviderAvailable(GatewayError):
    status = 503
    code = "no_provider_available"


class UpstreamFailed(GatewayError):
    status = 502
    code = "upstream_failed"
