"""Transport-agnostic application errors.

Services raise these; ``app.api.errors`` is the only place that knows how to
turn them into HTTP responses. This keeps the service layer free of FastAPI
imports and prevents a ``services -> api`` dependency cycle.
"""

from __future__ import annotations


class AppError(Exception):
    """Base class for expected, client-facing failures."""

    status_code: int = 500
    code: str = "internal_error"
    message: str = "An unexpected error occurred."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or type(self).message
        super().__init__(self.message)


class BadRequestError(AppError):
    status_code = 400
    code = "bad_request"
    message = "The request is invalid."


class UnauthenticatedError(AppError):
    status_code = 401
    code = "unauthenticated"
    message = "Authentication is required."


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"
    message = "You do not have permission to perform this action."


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"
    message = "The requested resource was not found."


class ConflictError(AppError):
    status_code = 409
    code = "conflict"
    message = "The request conflicts with the current state of the resource."


class UpstreamServiceError(AppError):
    status_code = 502
    code = "upstream_error"
    message = "An upstream service returned an invalid response."


class ServiceUnavailableError(AppError):
    status_code = 503
    code = "service_unavailable"
    message = "A required dependency is currently unavailable."


class UpstreamRateLimitError(ServiceUnavailableError):
    code = "upstream_rate_limited"
    message = "The upstream service rate limit was reached. Try again later."


class InvalidSignatureError(UnauthenticatedError):
    code = "invalid_signature"
    message = "Webhook signature verification failed."


class UnsupportedMediaTypeError(AppError):
    status_code = 415
    code = "unsupported_media_type"
    message = "The request media type is not supported."


class PayloadTooLargeError(AppError):
    status_code = 413
    code = "payload_too_large"
    message = "The request body is too large."


class WebhookNotConfiguredError(ServiceUnavailableError):
    code = "webhook_not_configured"
    message = "The GitHub webhook secret is not configured on this server."


class OAuthNotConfiguredError(ServiceUnavailableError):
    code = "oauth_not_configured"
    message = "GitHub OAuth is not configured on this server."


class GitHubAppNotConfiguredError(ServiceUnavailableError):
    code = "github_app_not_configured"
    message = "The GitHub App is not configured on this server."


class OrchestrationNotConfiguredError(ServiceUnavailableError):
    code = "orchestration_not_configured"
    message = "Background task orchestration is not configured on this server."


class DatabaseUnavailableError(ServiceUnavailableError):
    code = "database_unavailable"
    message = "The database is not reachable."


class LogStorageError(ServiceUnavailableError):
    code = "log_storage_unavailable"
    message = "Stored logs are temporarily unavailable."


class LogTooLargeError(AppError):
    status_code = 413
    code = "log_too_large"
    message = "The job log exceeds the configured size limit."


class LogExpiredError(AppError):
    status_code = 410
    code = "log_expired"
    message = "The stored log has expired."
