"""Unit tests for SentirixClient and AsyncSentirixClient using httpx.MockTransport."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import zstandard as zstd

from sentirix import (
    AsyncSentirixClient,
    AuthenticationError,
    InsufficientCreditsError,
    NetworkError,
    NotFoundError,
    RateLimitError,
    SentirixClient,
    SentirixError,
    ServerError,
    ValidationError,
    eq,
    gte,
)


def _ok_payload(
    table: str,
    rows: list[dict[str, Any]],
    *,
    market: str | None = "us",
    limit: int = 20,
    offset: int = 0,
    has_more: bool = False,
    next_offset: int | None = None,
    credit_cost: float = 1.0,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "request_id": "req-test-001",
        "table": table,
        "credit_cost": credit_cost,
        "data": rows,
        "pagination": {
            "limit": limit,
            "offset": offset,
            "returned": len(rows),
            "has_more": has_more,
            "next_offset": next_offset,
        },
        "meta": {"schema_version": "1", "elapsed_ms": 12},
    }
    if market is not None:
        body["market"] = market
    return body


def test_sync_query_headers_and_zstd_response() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["request_id"] = request.headers.get("x-request-id")
        captured["accept_encoding"] = request.headers.get("accept-encoding")
        captured["body"] = json.loads(request.content.decode("utf-8"))

        raw_json = json.dumps(
            _ok_payload("product_search", [{"asin": "B0C8M8JVMC", "price": 29.99}])
        ).encode("utf-8")
        compressed = zstd.ZstdCompressor().compress(raw_json)
        return httpx.Response(
            200,
            content=compressed,
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "Content-Encoding": "zstd",
            },
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    with SentirixClient(api_key="sk-test-key", http_client=http_client) as client:
        resp = client.query(
            table="product_search",
            market="us",
            columns=["asin", "price"],
            filters=[eq("brand", "Anker"), gte("price", 10)],
            sort={"price": "asc"},
            limit=5,
            request_id="client-trace-1",
        )

    assert captured["url"] == "https://api.sentirix.ai/query"
    assert captured["auth"] == "Bearer sk-test-key"
    assert captured["request_id"] == "client-trace-1"
    assert "zstd" in (captured["accept_encoding"] or "")
    assert captured["body"] == {
        "table": "product_search",
        "market": "us",
        "columns": ["asin", "price"],
        "filters": [
            {"column": "brand", "op": "eq", "values": ["Anker"]},
            {"column": "price", "op": "gte", "values": [10]},
        ],
        "sort": {"price": "asc"},
        "limit": 5,
    }
    assert resp.table == "product_search"
    assert resp.data == [{"asin": "B0C8M8JVMC", "price": 29.99}]
    assert resp.credit_cost == 1.0


def test_sync_iter_query_pagination_and_max_rows() -> None:
    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        offset = body.get("offset", 0)
        if offset == 0:
            return httpx.Response(
                200,
                json=_ok_payload(
                    "product_review",
                    [{"review_id": "r1"}, {"review_id": "r2"}],
                    limit=2,
                    offset=0,
                    has_more=True,
                    next_offset=2,
                ),
            )
        return httpx.Response(
            200,
            json=_ok_payload(
                "product_review",
                [{"review_id": "r3"}, {"review_id": "r4"}],
                limit=2,
                offset=2,
                has_more=True,
                next_offset=4,
            ),
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    with SentirixClient(api_key="sk-test", http_client=http_client) as client:
        rows = list(
            client.iter_query(
                table="product_review",
                market="us",
                columns=["review_id"],
                filters=[eq("asin", "B0C8M8JVMC")],
                page_size=2,
                max_rows=3,
            )
        )

    assert [r["review_id"] for r in rows] == ["r1", "r2", "r3"]
    assert len(calls) == 2
    assert calls[0]["limit"] == 2
    assert calls[0]["offset"] == 0
    assert calls[1]["limit"] == 1
    assert calls[1]["offset"] == 2


def test_schema_discovery_without_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        body = json.loads(request.content.decode("utf-8"))
        assert body["table"] == "table"
        assert "market" not in body
        if body.get("filters"):
            if body["filters"][0]["values"] == ["missing_tbl"]:
                return httpx.Response(
                    200,
                    json=_ok_payload("table", [], market=None, credit_cost=0),
                )
            return httpx.Response(
                200,
                json=_ok_payload(
                    "table",
                    [
                        {
                            "table_name": "niche",
                            "group": "Market",
                            "description": "Niche summary",
                            "require_filter_fields": [],
                            "support_market": ["us"],
                            "credit_cost": 5,
                            "schemas": [
                                {
                                    "field_name": "niche_name",
                                    "type": "string",
                                    "description": "Niche name",
                                    "indexed": True,
                                    "sortable": False,
                                    "support_operator": ["eq", "in", "like"],
                                }
                            ],
                        }
                    ],
                    market=None,
                    credit_cost=0,
                ),
            )
        return httpx.Response(
            200,
            json=_ok_payload(
                "table",
                [
                    {
                        "table_name": "product_search",
                        "description": "Products",
                        "support_market": ["us", "uk"],
                    }
                ],
                market=None,
                credit_cost=0,
            ),
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    with SentirixClient(api_key=None, http_client=http_client) as client:
        tables = client.list_tables()
        assert len(tables) == 1
        assert tables[0].table_name == "product_search"
        assert tables[0].support_market == ("us", "uk")

        schema = client.get_schema("niche")
        assert schema.table_name == "niche"
        assert schema.fields[0].field_name == "niche_name"
        assert schema.fields[0].indexed is True

        with pytest.raises(NotFoundError) as exc_info:
            client.get_schema("missing_tbl")
        assert exc_info.value.code == "TABLE_NOT_FOUND"


def test_convenience_methods_payloads() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen.append(body)
        return httpx.Response(200, json=_ok_payload(body["table"], []))

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    with SentirixClient(api_key="sk-test", http_client=http_client) as client:
        client.search_products(market="de", title="keyboard", brand="Keychron")
        client.get_product_detail(["B1", "B2"], market="uk")
        client.get_product_reviews("B1", min_star=4, start_date="2025-01-01")
        client.get_product_history("B1", start_date="2025-01-01", end_date="2025-03-01")
        client.get_product_variants("B1", market="uk")
        client.get_product_keywords("B1", keywords_limit=50)
        client.search_keywords(keyword="usb hub")
        client.get_keyword_aba_trend("usb hub", report_type="month", start_date="2025-01-01")
        client.get_keyword_serp("usb hub")
        client.get_keyword_questions("usb hub")
        client.get_category("172282")
        client.get_niche(asin="B1", search_term="mini pc")

    assert [p["table"] for p in seen] == [
        "product_search",
        "product_detail",
        "product_review",
        "product_history",
        "product_variant",
        "product_keyword",
        "keyword",
        "keyword_aba_trend",
        "keyword_serp_result",
        "keyword_alexa_question",
        "category",
        "niche",
    ]
    assert seen[0]["market"] == "de"
    assert seen[1]["filters"] == [{"column": "asin", "op": "in", "values": ["B1", "B2"]}]
    assert seen[11]["filters"] == [
        {"column": "top_product.asin", "op": "eq", "values": ["B1"]},
        {"column": "search_terms.search_term", "op": "eq", "values": ["mini pc"]},
    ]


@pytest.mark.parametrize(
    ("status", "code", "exc_cls"),
    [
        (401, "UNAUTHORIZED", AuthenticationError),
        (402, "INSUFFICIENT_CREDITS", InsufficientCreditsError),
        (404, "TABLE_NOT_FOUND", NotFoundError),
        (422, "INVALID_COLUMN", ValidationError),
        (429, "RATE_LIMITED", RateLimitError),
        (500, "INTERNAL_ERROR", ServerError),
    ],
)
def test_error_mapping(status: int, code: str, exc_cls: type[SentirixError]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status,
            json={
                "request_id": "req-err-1",
                "error": {
                    "code": code,
                    "message": f"Error {code}",
                    "retryable": False,
                    "details": [{"path": "columns[0]", "reason": "bad column"}],
                },
            },
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    with SentirixClient(api_key="sk-test", max_retries=0, http_client=http_client) as client:
        with pytest.raises(exc_cls) as exc_info:
            client.query("product_search", ["bad"])
        err = exc_info.value
        assert err.status_code == status
        assert err.code == code
        assert err.request_id == "req-err-1"
        assert len(err.details) == 1


def test_retry_on_503_then_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sentirix.client.time.sleep", lambda _: None)
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            return httpx.Response(
                503,
                json={
                    "request_id": "req-503",
                    "error": {
                        "code": "SERVICE_UNAVAILABLE",
                        "message": "temporary outage",
                        "retryable": True,
                    },
                },
            )
        return httpx.Response(200, json=_ok_payload("product_search", [{"asin": "B1"}]))

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    with SentirixClient(api_key="sk-test", max_retries=2, http_client=http_client) as client:
        resp = client.query("product_search", ["asin"], market="us")

    assert attempts == 2
    assert resp.data == [{"asin": "B1"}]


def test_no_retry_on_validation_error() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(
            422,
            json={
                "request_id": "req-422",
                "error": {"code": "INVALID_COLUMN", "message": "unknown", "retryable": False},
            },
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    with (
        SentirixClient(api_key="sk-test", max_retries=3, http_client=http_client) as client,
        pytest.raises(ValidationError),
    ):
        client.query("product_search", ["nope"], market="us")

    assert attempts == 1


def test_network_error_retries_exhausted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sentirix.client.time.sleep", lambda _: None)
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectTimeout("timed out")

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    with (
        SentirixClient(api_key="sk-test", max_retries=2, http_client=http_client) as client,
        pytest.raises(NetworkError),
    ):
        client.query("product_search", ["asin"], market="us")

    assert attempts == 3


@pytest.mark.asyncio
async def test_async_client_query_and_iter_query() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        offset = body.get("offset", 0)
        if offset == 0:
            return httpx.Response(
                200,
                json=_ok_payload(
                    "product_review",
                    [{"review_id": "a1"}, {"review_id": "a2"}],
                    limit=2,
                    offset=0,
                    has_more=True,
                    next_offset=2,
                ),
            )
        return httpx.Response(
            200,
            json=_ok_payload(
                "product_review",
                [{"review_id": "a3"}],
                limit=2,
                offset=2,
                has_more=False,
                next_offset=None,
            ),
        )

    async_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with AsyncSentirixClient(api_key="sk-async", http_client=async_http) as client:
        rows = [
            row
            async for row in client.iter_query(
                table="product_review",
                market="us",
                columns=["review_id"],
                filters=[eq("asin", "B0C8M8JVMC")],
                page_size=2,
            )
        ]

    assert [r["review_id"] for r in rows] == ["a1", "a2", "a3"]
