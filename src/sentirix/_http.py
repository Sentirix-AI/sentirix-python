"""Internal HTTP helpers, payload construction, error mapping, and retry policy."""

from __future__ import annotations

import importlib.util
import json
import random
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from ._version import __version__
from .exceptions import (
    AuthenticationError,
    ErrorDetail,
    InsufficientCreditsError,
    NetworkError,
    NotFoundError,
    RateLimitError,
    SentirixError,
    ServerError,
    ValidationError,
)
from .models import Filter, FilterInput, QueryResponse, SortDirection

DEFAULT_BASE_URL = "https://api.sentirix.ai"
DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 2
RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})

_HAS_ZSTD = importlib.util.find_spec("zstandard") is not None


def resolve_query_url(base_url: str) -> str:
    """Resolve a user-supplied base URL to the concrete query endpoint."""
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        return f"{DEFAULT_BASE_URL}/query"
    if cleaned.endswith("/query"):
        return cleaned
    return f"{cleaned}/query"


def build_default_headers(
    api_key: str | None,
    *,
    extra_headers: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Construct default HTTP headers including zstd/gzip negotiation."""
    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Accept-Encoding": "zstd, gzip" if _HAS_ZSTD else "gzip",
        "User-Agent": f"sentirix-python/{__version__}",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if extra_headers:
        for key, value in extra_headers.items():
            headers[key] = value
    return headers


def normalize_filters(filters: Sequence[FilterInput] | None) -> list[dict[str, Any]]:
    """Normalize Filter objects or plain dicts into API filter JSON dicts."""
    if not filters:
        return []
    out: list[dict[str, Any]] = []
    for item in filters:
        if isinstance(item, Filter):
            out.append(item.to_dict())
        elif isinstance(item, Mapping):
            col = item.get("column")
            op = item.get("op")
            vals = item.get("values")
            if not isinstance(col, str) or not col:
                raise ValueError("Filter dict must include non-empty 'column'")
            if not isinstance(op, str) or not op:
                raise ValueError("Filter dict must include non-empty 'op'")
            if not isinstance(vals, Sequence) or isinstance(vals, (str, bytes)) or len(vals) == 0:
                raise ValueError("Filter dict must include non-empty list 'values'")
            out.append({"column": col, "op": op, "values": list(vals)})
        else:
            raise TypeError(f"Expected Filter or dict, got {type(item).__name__}")
    return out


def build_query_payload(
    *,
    table: str,
    columns: Sequence[str],
    market: str | None = None,
    filters: Sequence[FilterInput] | None = None,
    sort: Mapping[str, SortDirection] | None = None,
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Build a strict JSON payload matching Sentirix's POST /query contract.

    Omitted optional fields are excluded rather than serialized as ``null`` because
    the API strictly rejects explicit JSON nulls.
    """
    if not isinstance(table, str) or not table.strip():
        raise ValueError("table must be a non-empty string")
    if not columns or isinstance(columns, (str, bytes)):
        raise ValueError("columns must be a non-empty sequence of column paths")

    payload: dict[str, Any] = {
        "table": table.strip(),
        "columns": [str(c) for c in columns],
    }
    if market is not None:
        cleaned_market = market.strip().lower()
        if cleaned_market:
            payload["market"] = cleaned_market

    normalized_filters = normalize_filters(filters)
    if normalized_filters:
        payload["filters"] = normalized_filters

    if sort:
        if len(sort) > 1:
            raise ValueError("sort supports at most one field")
        payload["sort"] = {str(k): str(v) for k, v in sort.items()}

    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        payload["limit"] = limit

    if offset is not None:
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        payload["offset"] = offset

    return payload


def parse_retry_after(header_value: str | None) -> float | None:
    """Parse a numeric Retry-After header value in seconds, if present."""
    if not header_value:
        return None
    try:
        seconds = float(header_value.strip())
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


def compute_backoff(attempt: int, retry_after: float | None = None) -> float:
    """Calculate exponential backoff delay with jitter."""
    if retry_after is not None:
        return min(retry_after, 10.0)
    base: float = 0.3 * (2**attempt)
    jitter: float = random.uniform(0.0, 0.15)
    return float(min(base + jitter, 5.0))


def raise_for_response(response: httpx.Response) -> None:
    """Inspect an HTTP response and raise a typed SentirixError if status >= 400."""
    if response.status_code < 400:
        return

    status = response.status_code
    request_id = response.headers.get("x-request-id")
    code: str | None = None
    message = f"API request failed with HTTP {status}"
    retryable = status in RETRYABLE_STATUS_CODES
    details: list[ErrorDetail] = []

    try:
        body = response.json()
    except (ValueError, json.JSONDecodeError):
        body = None

    if isinstance(body, dict):
        if isinstance(body.get("request_id"), str) and body["request_id"]:
            request_id = body["request_id"]
        err_obj = body.get("error")
        if isinstance(err_obj, dict):
            if isinstance(err_obj.get("code"), str):
                code = err_obj["code"]
            if isinstance(err_obj.get("message"), str) and err_obj["message"]:
                message = err_obj["message"]
            if isinstance(err_obj.get("retryable"), bool):
                retryable = err_obj["retryable"]
            raw_details = err_obj.get("details")
            if isinstance(raw_details, list):
                details = [ErrorDetail.from_dict(d) for d in raw_details if isinstance(d, dict)]

    common_kwargs: dict[str, Any] = {
        "status_code": status,
        "code": code,
        "request_id": request_id,
        "retryable": retryable,
        "details": details,
    }

    if status in (401, 403):
        raise AuthenticationError(message, **common_kwargs)
    if status == 402:
        raise InsufficientCreditsError(message, **common_kwargs)
    if status == 404:
        raise NotFoundError(message, **common_kwargs)
    if status == 429:
        retry_after = parse_retry_after(response.headers.get("retry-after"))
        raise RateLimitError(message, retry_after=retry_after, **common_kwargs)
    if status in (400, 413, 415, 422):
        raise ValidationError(message, **common_kwargs)
    if status >= 500:
        raise ServerError(message, **common_kwargs)
    raise SentirixError(message, **common_kwargs)


def parse_query_response(response: httpx.Response) -> QueryResponse:
    """Validate status and decode a QueryResponse from an httpx.Response."""
    raise_for_response(response)
    try:
        data = response.json()
    except (ValueError, json.JSONDecodeError) as exc:
        raise ServerError(
            f"Invalid JSON response from Sentirix API: {exc}",
            status_code=response.status_code,
            request_id=response.headers.get("x-request-id"),
            retryable=False,
        ) from exc

    if not isinstance(data, dict):
        raise ServerError(
            "Unexpected non-object JSON payload from Sentirix API",
            status_code=response.status_code,
            request_id=response.headers.get("x-request-id"),
            retryable=False,
        )
    return QueryResponse.from_dict(data)


def should_retry_error(exc: Exception) -> bool:
    """Return True if an exception represents a transient failure safe to retry."""
    if isinstance(exc, NetworkError):
        return True
    if isinstance(exc, RateLimitError):
        return True
    if isinstance(exc, ServerError):
        return exc.retryable or exc.status_code in RETRYABLE_STATUS_CODES
    return False
