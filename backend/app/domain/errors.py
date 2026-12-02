"""Typed application errors mapped to HTTP status codes by the API layer."""

from __future__ import annotations


class AppError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str, *, detail: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail or {}


class ValidationError(AppError):
    status_code = 422
    code = "validation_error"


class PathNotAllowed(ValidationError):
    status_code = 400
    code = "path_not_allowed"


class NotFound(AppError):
    status_code = 404
    code = "not_found"


class DocumentMissing(NotFound):
    code = "document_missing"


class Conflict(AppError):
    status_code = 409
    code = "conflict"


class LLMUnavailable(AppError):
    status_code = 503
    code = "llm_unavailable"


class IndexUnavailable(AppError):
    status_code = 503
    code = "index_unavailable"


class DatabaseUnavailable(AppError):
    status_code = 503
    code = "database_unavailable"


class ProviderError(AppError):
    status_code = 502
    code = "provider_error"


__all__ = [
    "AppError",
    "Conflict",
    "DatabaseUnavailable",
    "DocumentMissing",
    "IndexUnavailable",
    "LLMUnavailable",
    "NotFound",
    "PathNotAllowed",
    "ProviderError",
    "ValidationError",
]
