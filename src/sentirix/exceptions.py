"""Typed exception hierarchy for the Sentirix.ai Data API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ErrorDetail:
    """Field-level validation detail returned by the API."""

    path: str
    reason: str

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ErrorDetail:
        return cls(
            path=str(raw.get("path", "")),
            reason=str(raw.get("reason", "")),
        )


class SentirixError(Exception):
    """Base exception for all Sentirix SDK errors."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        request_id: str | None = None,
        retryable: bool = False,
        details: list[ErrorDetail] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.request_id = request_id
        self.retryable = retryable
        self.details: list[ErrorDetail] = list(details) if details else []

    def __str__(self) -> str:
        parts: list[str] = []
        if self.status_code is not None:
            parts.append(f"HTTP {self.status_code}")
        if self.code:
            parts.append(self.code)
        prefix = f"[{' '.join(parts)}] " if parts else ""
        suffix = f" (request_id={self.request_id})" if self.request_id else ""
        if self.details:
            detail_text = "; ".join(f"{d.path}: {d.reason}" for d in self.details)
            return f"{prefix}{self.message} [{detail_text}]{suffix}"
        return f"{prefix}{self.message}{suffix}"


class AuthenticationError(SentirixError):
    """Raised on HTTP 401/403 authentication or authorization failures."""


class InsufficientCreditsError(SentirixError):
    """Raised on HTTP 402 when the API key balance is insufficient."""


class NotFoundError(SentirixError):
    """Raised on HTTP 404 when the requested table or route is not found."""


class ValidationError(SentirixError):
    """Raised on HTTP 400/413/415/422 request or schema validation errors."""


class RateLimitError(SentirixError):
    """Raised on HTTP 429 when the rate limit or concurrency limit is exceeded."""

    def __init__(
        self,
        message: str,
        *,
        retry_after: float | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(message, **kwargs)
        self.retry_after = retry_after


class ServerError(SentirixError):
    """Raised on HTTP 5xx server or upstream data source errors."""


class NetworkError(SentirixError):
    """Raised when a transport, connection, or timeout error occurs."""
