"""Unit tests for filter models, payload construction, and response models."""

from __future__ import annotations

import pytest

from sentirix import Filter, QueryResponse, eq, gte, in_, like, lte
from sentirix._http import build_query_payload, resolve_query_url


def test_filter_builders() -> None:
    assert eq("asin", "B0C8M8JVMC").to_dict() == {
        "column": "asin",
        "op": "eq",
        "values": ["B0C8M8JVMC"],
    }
    assert in_("asin", ["B1", "B2"]).to_dict() == {
        "column": "asin",
        "op": "in",
        "values": ["B1", "B2"],
    }
    assert like("title", "earbuds").to_dict() == {
        "column": "title",
        "op": "like",
        "values": ["earbuds"],
    }
    assert gte("price", 19.99).to_dict() == {
        "column": "price",
        "op": "gte",
        "values": [19.99],
    }
    assert lte("review_date", "2026-01-01").to_dict() == {
        "column": "review_date",
        "op": "lte",
        "values": ["2026-01-01"],
    }


def test_filter_validation() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        Filter("", "eq", ["x"])
    with pytest.raises(ValueError, match="Unsupported"):
        Filter("asin", "neq", ["x"])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="exactly 1 value"):
        Filter("asin", "eq", ["a", "b"])
    with pytest.raises(ValueError, match="at most 100"):
        Filter.in_("asin", [f"B{i}" for i in range(101)])
    with pytest.raises(ValueError, match="None"):
        Filter.eq("asin", None)
    with pytest.raises(TypeError, match="sequence"):
        Filter("asin", "eq", "B0C8M8JVMC")


def test_build_query_payload_omits_none_fields() -> None:
    payload = build_query_payload(
        table="product_search",
        columns=["asin", "title"],
        market="US",
    )
    assert payload == {
        "table": "product_search",
        "columns": ["asin", "title"],
        "market": "us",
    }
    assert "filters" not in payload
    assert "sort" not in payload
    assert "limit" not in payload
    assert "offset" not in payload


def test_build_query_payload_validation() -> None:
    with pytest.raises(ValueError, match="table"):
        build_query_payload(table="", columns=["asin"])
    with pytest.raises(ValueError, match="columns"):
        build_query_payload(table="product_search", columns=[])
    with pytest.raises(ValueError, match="sort"):
        build_query_payload(
            table="product_search",
            columns=["asin"],
            sort={"price": "asc", "rating": "desc"},
        )
    with pytest.raises(ValueError, match="limit"):
        build_query_payload(table="product_search", columns=["asin"], limit=0)
    with pytest.raises(ValueError, match="offset"):
        build_query_payload(table="product_search", columns=["asin"], offset=-1)


def test_resolve_query_url() -> None:
    assert resolve_query_url("https://api.sentirix.ai") == "https://api.sentirix.ai/query"
    assert resolve_query_url("https://api.sentirix.ai/") == "https://api.sentirix.ai/query"
    assert resolve_query_url("https://api.sentirix.ai/query") == "https://api.sentirix.ai/query"
    assert resolve_query_url("https://sentirix.ai/api/query") == "https://sentirix.ai/api/query"
    assert resolve_query_url("http://localhost:8080/api") == "http://localhost:8080/api/query"


def test_query_response_helpers() -> None:
    resp = QueryResponse.from_dict(
        {
            "request_id": "req-123",
            "table": "product_search",
            "market": "us",
            "credit_cost": 1.5,
            "data": [{"asin": "B1"}, {"asin": "B2"}],
            "pagination": {
                "limit": 2,
                "offset": 0,
                "returned": 2,
                "has_more": True,
                "next_offset": 2,
            },
            "meta": {"schema_version": "1", "elapsed_ms": 42},
        }
    )
    assert len(resp) == 2
    assert list(resp) == [{"asin": "B1"}, {"asin": "B2"}]
    assert resp[0]["asin"] == "B1"
    assert resp.has_more is True
    assert resp.credit_cost == 1.5
    assert resp.meta.elapsed_ms == 42
