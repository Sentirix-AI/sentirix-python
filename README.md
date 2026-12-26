# Sentirix Python SDK

[![PyPI version](https://img.shields.io/pypi/v/sentirix-data.svg)](https://pypi.org/project/sentirix-data/)
[![Python versions](https://img.shields.io/pypi/pyversions/sentirix-data.svg)](https://pypi.org/project/sentirix-data/)
[![CI](https://github.com/Sentirix-AI/sentirix-python/actions/workflows/ci.yml/badge.svg)](https://github.com/Sentirix-AI/sentirix-python/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/Sentirix-AI/sentirix-python/blob/main/LICENSE)

Official Python SDK for **[Sentirix.ai](https://sentirix.ai)** — a managed, schema-driven Amazon & E-Commerce Data API and native Streamable HTTP MCP platform.

Query **500M+ Amazon products**, **1B+ multi-year historical customer reviews (archived since 2019)**, **10B+ daily price & BSR history points**, keyword analytics, SERP snapshots, Brand Analytics (ABA) trends, and Product Opportunity Explorer niches through a single unified endpoint (`POST https://api.sentirix.ai/query`) — with exact column projection, automatic `zstd`/`gzip` compression, and never-expiring pay-as-you-go credits.

> **Get started free:** Sign up at [sentirix.ai](https://sentirix.ai) to receive **1,000 free starter credits** (no credit card required). `4xx`/`5xx` error responses cost `0` credits.

---

## Features

- **Sync & Async Clients**: `SentirixClient` and `AsyncSentirixClient` powered by `httpx`.
- **Full Type Safety**: PEP 561 typed (`py.typed`), strict dataclasses, typed filter builders (`eq`, `in_`, `like`, `gte`, `lte`), and structured exception hierarchy.
- **Automatic Pagination**: Stream multi-page results cleanly with `client.iter_query(...)`.
- **0-Credit Schema Discovery**: Inspect live datasets, markets, operators, and field costs via `client.list_tables()` and `client.get_schema(table)`.
- **Automatic Compression & Retries**: Negotiates `zstd` (when `sentirix-data[zstd]` is installed) or `gzip` automatically, with exponential backoff on transient `429`/`502`/`503`/`504` responses.
- **Optional Pandas Integration**: Convert any query response directly with `response.to_dataframe()`.

---

## Installation

```bash
pip install sentirix-data
```

With `zstd` compression (recommended for large review/history payloads) and `pandas` support:

```bash
pip install "sentirix-data[zstd,pandas]"
```

Using `uv`:

```bash
uv add sentirix-data
```

---

## Quickstart

Set your API key via the `SENTIRIX_API_KEY` environment variable (or pass `api_key="sk-..."` directly):

```bash
export SENTIRIX_API_KEY="sk-your-api-key"
```

```python
from sentirix import SentirixClient, gte, like

with SentirixClient() as client:
    # 1. Search Amazon US products
    products = client.search_products(
        market="us",
        title="wireless earbuds",
        filters=[gte("rating", 4.5), gte("month_sales", 500)],
        sort={"month_sales": "desc"},
        limit=10,
    )
    for row in products:
        print(row["asin"], row["price"], row["month_sales"], row["title"])

    # 2. Fetch multi-year historical customer reviews
    reviews = client.get_product_reviews(
        "B0C8M8JVMC",
        market="us",
        min_star=1,
        max_star=3,
        start_date="2024-01-01",
        sort={"review_date": "desc"},
        limit=20,
    )
    print(f"Fetched {len(reviews)} reviews (cost={reviews.credit_cost} credits)")
```

---

## Unified `query()` Interface

Every Sentirix dataset follows the exact same strict JSON protocol ([API Reference](https://sentirix.ai/api-reference)). You can query any table directly with `client.query(...)`:

```python
from sentirix import SentirixClient, eq, gte, lte

with SentirixClient() as client:
    resp = client.query(
        table="product_history",
        market="us",
        columns=["asin", "granularity", "history_data"],
        filters=[
            eq("asin", "B0C8M8JVMC"),
            gte("history_data.date", "2025-01-01"),
            lte("history_data.date", "2025-03-31"),
        ],
        limit=1,
    )
    print(resp.request_id, resp.meta.elapsed_ms, resp.data[0]["asin"])
```

---

## Auto-Pagination (`iter_query`)

```python
from sentirix import SentirixClient, eq

with SentirixClient() as client:
    for review in client.iter_query(
        table="product_review",
        market="us",
        columns=["review_id", "review_date", "review_star", "review_title"],
        filters=[eq("asin", "B0C8M8JVMC")],
        sort={"review_date": "desc"},
        page_size=100,
        max_rows=500,
    ):
        print(review["review_date"], review["review_star"], review["review_title"])
```

---

## Async Usage

```python
import asyncio
from sentirix import AsyncSentirixClient

async def main() -> None:
    async with AsyncSentirixClient() as client:
        detail, variants = await asyncio.gather(
            client.get_product_detail("B0C8M8JVMC", market="us"),
            client.get_product_variants("B0C8M8JVMC", market="us"),
        )
        print("Detail:", detail.data)
        print("Variants:", variants.data)

asyncio.run(main())
```

---

## 0-Credit Live Schema Discovery

You can inspect all available tables, supported marketplaces, required filter fields, and typed column schemas without spending credits (even without an API key):

```python
from sentirix import SentirixClient

with SentirixClient() as client:
    for tbl in client.list_tables():
        print(tbl.table_name, tbl.support_market, tbl.require_filter_fields)

    schema = client.get_schema("product_search")
    for field in schema.fields[:5]:
        print(field.field_name, field.type, field.indexed, field.sortable)
```

---

## Pandas DataFrame Export

```python
from sentirix import SentirixClient

with SentirixClient() as client:
    resp = client.search_products(title="standing desk", market="us", limit=50)
    df = resp.to_dataframe()
    print(df[["asin", "brand", "price", "month_sales"]].head())
```

---

## Supported Datasets

| Dataset (`table`) | Convenience Method | Description |
|---|---|---|
| `product_search` | `search_products()` | Search & filter 500M+ Amazon products by title, brand, category, price, sales, rating, BSR, FBA fees |
| `product_detail` | `get_product_detail()` | Full ASIN listing details, Buy Box, bullets, media, BSR, category path, FBA fees, seller info |
| `product_history` | `get_product_history()` | Daily historical time-series for price, rating, review count, BSR, and estimated sales |
| `product_review` | `get_product_reviews()` | 1B+ multi-year historical customer reviews filterable by ASIN, date range, star rating, word count |
| `product_variant` | `get_product_variants()` | Parent-child SKU variation families, attributes, and per-variant monthly sales breakdown |
| `product_keyword` | `get_product_keywords()` | Reverse-ASIN organic & sponsored traffic keywords and rank positions |
| `product_keyword_serp_history` | `query("product_keyword_serp_history", ...)` | Historical daily organic & sponsored SERP rank history for an ASIN + keyword pair |
| `keyword` | `search_keywords()` | Keyword 90d/360d search volume, growth rates, clicks, CTR, CVR, orders, and ABA rank |
| `keyword_aba_trend` | `get_keyword_aba_trend()` | Historical Amazon Brand Analytics (ABA) search frequency rank & Top-3 ASINs |
| `keyword_serp_result` | `get_keyword_serp()` | Structured Amazon SERP snapshots by page with organic & sponsored items |
| `keyword_alexa_question` | `get_keyword_questions()` | Amazon Rufus / Alexa shopper questions, answers, and recommended ASINs |
| `category` | `get_category()` | Amazon category tree, subcategories, Best Sellers, and Hot New Releases |
| `niche` | `get_niche()` | Amazon Product Opportunity Explorer niche demand, click shares, search volume, top products & trends |

Explore interactive schemas and live queries in the [Sentirix Data Catalog](https://sentirix.ai/data) & [API Playground](https://sentirix.ai/api-reference).

---

## Error Handling

All API errors map to structured subclasses of `SentirixError` carrying `status_code`, `code`, `request_id`, `retryable`, and field-level `details`:

```python
from sentirix import (
    AuthenticationError,
    InsufficientCreditsError,
    RateLimitError,
    SentirixClient,
    ValidationError,
)

with SentirixClient() as client:
    try:
        resp = client.get_product_detail("B0C8M8JVMC", market="us")
    except AuthenticationError as err:
        print("Check SENTIRIX_API_KEY:", err)
    except InsufficientCreditsError as err:
        print("Top up credits at https://sentirix.ai/console:", err)
    except ValidationError as err:
        print("Invalid query parameters:", err.code, err.details)
    except RateLimitError as err:
        print("Rate limited, retry after:", err.retry_after)
```

---

## Using with AI Agents (MCP)

Building with Claude Desktop, Cursor, Windsurf, or custom AI agents? Sentirix also provides a native **Streamable HTTP MCP server** at `https://sentirix.ai/mcp` sharing the exact same API key and credit balance. See [MCP Server Integration](https://sentirix.ai/mcp).

---

## Links

- **Website**: [https://sentirix.ai](https://sentirix.ai)
- **API Reference & Playground**: [https://sentirix.ai/api-reference](https://sentirix.ai/api-reference)
- **Data Catalog**: [https://sentirix.ai/data](https://sentirix.ai/data)
- **MCP Integration**: [https://sentirix.ai/mcp](https://sentirix.ai/mcp)
- **Support**: `contact@sentirix.ai`

---

## License

MIT License — see [LICENSE](LICENSE) for details.
