"""Synchronous and asynchronous clients for the Sentirix.ai Data API."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from typing import Any

import httpx

from ._http import (
    DEFAULT_BASE_URL,
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT,
    build_default_headers,
    build_query_payload,
    compute_backoff,
    parse_query_response,
    resolve_query_url,
    should_retry_error,
)
from .exceptions import NetworkError, NotFoundError, RateLimitError
from .models import Filter, FilterInput, QueryResponse, SortDirection, TableSchema

_DEFAULT_PRODUCT_SEARCH_COLUMNS = (
    "asin",
    "title",
    "brand",
    "price",
    "rating",
    "rating_count",
    "month_sales",
)
_DEFAULT_PRODUCT_DETAIL_COLUMNS = (
    "asin",
    "title",
    "brand",
    "price",
    "rating",
    "rating_count",
    "bsr",
    "category_path",
    "fba_fee",
)
_DEFAULT_PRODUCT_REVIEW_COLUMNS = (
    "asin",
    "review_id",
    "review_title",
    "review_date",
    "review_star",
    "review_content",
    "review_word_count",
)
_DEFAULT_PRODUCT_HISTORY_COLUMNS = ("asin", "granularity", "history_data")
_DEFAULT_PRODUCT_VARIANT_COLUMNS = ("asin", "parent_asin", "variant_count", "variants")
_DEFAULT_PRODUCT_KEYWORD_COLUMNS = ("asin", "keywords_limit", "keywords")
_DEFAULT_KEYWORD_COLUMNS = (
    "keyword",
    "search_volumn_t90",
    "search_volumn_t360",
    "search_volumn_growth_t90",
    "click_count_t360",
    "cvr_t360",
    "ctr_t360",
)
_DEFAULT_ABA_TREND_COLUMNS = ("keyword", "report_type", "trends")
_DEFAULT_SERP_COLUMNS = ("keyword", "serp_results")
_DEFAULT_QUESTION_COLUMNS = ("keyword", "question_list", "answers")
_DEFAULT_CATEGORY_COLUMNS = (
    "category_id",
    "category_name",
    "category_path",
    "sub_categorys",
)
_DEFAULT_NICHE_COLUMNS = (
    "niche_name",
    "demand",
    "product_count",
    "brand_count",
    "avg_price",
    "search_volume_t90",
    "search_volume_t360",
    "search_volume_growth_t360",
)


def _asin_filter(asin: str | Sequence[str]) -> Filter:
    if isinstance(asin, str):
        return Filter.eq("asin", asin)
    asins = list(asin)
    if len(asins) == 1:
        return Filter.eq("asin", asins[0])
    return Filter.in_("asin", asins)


def _build_product_search_filters(
    *,
    title: str | None = None,
    brand: str | None = None,
    category_id: str | None = None,
    filters: Sequence[FilterInput] | None = None,
) -> list[FilterInput]:
    out: list[FilterInput] = []
    if title is not None:
        out.append(Filter.like("title", title))
    if brand is not None:
        out.append(Filter.eq("brand", brand))
    if category_id is not None:
        out.append(Filter.eq("category_path.id", category_id))
    if filters:
        out.extend(filters)
    return out


def _build_product_review_filters(
    asin: str | Sequence[str],
    *,
    min_star: int | None = None,
    max_star: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    filters: Sequence[FilterInput] | None = None,
) -> list[FilterInput]:
    out: list[FilterInput] = [_asin_filter(asin)]
    if min_star is not None:
        out.append(Filter.gte("review_star", min_star))
    if max_star is not None:
        out.append(Filter.lte("review_star", max_star))
    if start_date is not None:
        out.append(Filter.gte("review_date", start_date))
    if end_date is not None:
        out.append(Filter.lte("review_date", end_date))
    if filters:
        out.extend(filters)
    return out


def _build_product_history_filters(
    asin: str | Sequence[str],
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    filters: Sequence[FilterInput] | None = None,
) -> list[FilterInput]:
    out: list[FilterInput] = [_asin_filter(asin)]
    if start_date is not None:
        out.append(Filter.gte("history_data.date", start_date))
    if end_date is not None:
        out.append(Filter.lte("history_data.date", end_date))
    if filters:
        out.extend(filters)
    return out


def _build_product_keyword_filters(
    asin: str | Sequence[str],
    *,
    keywords_limit: int | None = None,
    filters: Sequence[FilterInput] | None = None,
) -> list[FilterInput]:
    out: list[FilterInput] = [_asin_filter(asin)]
    if keywords_limit is not None:
        out.append(Filter.eq("keywords_limit", keywords_limit))
    if filters:
        out.extend(filters)
    return out


def _build_aba_trend_filters(
    keyword: str | Sequence[str],
    *,
    report_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    filters: Sequence[FilterInput] | None = None,
) -> list[FilterInput]:
    kw_filter = (
        Filter.eq("keyword", keyword)
        if isinstance(keyword, str)
        else Filter.in_("keyword", list(keyword))
    )
    out: list[FilterInput] = [kw_filter]
    if report_type is not None:
        out.append(Filter.eq("report_type", report_type))
    if start_date is not None:
        out.append(Filter.gte("trends.report_date", start_date))
    if end_date is not None:
        out.append(Filter.lte("trends.report_date", end_date))
    if filters:
        out.extend(filters)
    return out


def _build_niche_filters(
    *,
    niche_name: str | None = None,
    asin: str | Sequence[str] | None = None,
    search_term: str | Sequence[str] | None = None,
    filters: Sequence[FilterInput] | None = None,
) -> list[FilterInput]:
    out: list[FilterInput] = []
    if niche_name is not None:
        out.append(Filter.like("niche_name", niche_name))
    if asin is not None:
        if isinstance(asin, str):
            out.append(Filter.eq("top_product.asin", asin))
        else:
            out.append(Filter.in_("top_product.asin", list(asin)))
    if search_term is not None:
        if isinstance(search_term, str):
            out.append(Filter.eq("search_terms.search_term", search_term))
        else:
            out.append(Filter.in_("search_terms.search_term", list(search_term)))
    if filters:
        out.extend(filters)
    return out


def _catalog_columns(include_schemas: bool) -> list[str]:
    cols = [
        "table_name",
        "group",
        "description",
        "description_us",
        "description_ja",
        "require_filter_fields",
        "support_market",
        "credit_cost",
        "credit_cost_per_col",
    ]
    if include_schemas:
        cols.append("schemas")
    return cols


class SentirixClient:
    """Synchronous client for the Sentirix.ai Amazon & E-Commerce Data API.

    Args:
        api_key: Sentirix API key (falls back to the ``SENTIRIX_API_KEY`` env var).
            Optional when only calling public ``table`` schema discovery methods.
        base_url: API base URL or full query endpoint. Defaults to
            ``https://api.sentirix.ai`` (posts to ``https://api.sentirix.ai/query``).
        timeout: Request timeout in seconds (default ``30.0``).
        max_retries: Maximum retries on transient 429/502/503/504 or network errors.
        headers: Optional extra HTTP headers merged into every request.
        http_client: Optional pre-configured :class:`httpx.Client` instance.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        headers: Mapping[str, str] | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        resolved_key = api_key if api_key is not None else os.getenv("SENTIRIX_API_KEY")
        self._api_key = resolved_key
        self._query_url = resolve_query_url(base_url)
        self._max_retries = max(0, int(max_retries))
        self._default_headers = build_default_headers(resolved_key, extra_headers=headers)
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            timeout=timeout,
            headers=self._default_headers,
        )

    @property
    def query_url(self) -> str:
        """Full URL used for ``POST /query`` requests."""
        return self._query_url

    def close(self) -> None:
        """Close the underlying HTTP connection pool (if owned by this client)."""
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> SentirixClient:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def _send(
        self,
        payload: dict[str, Any],
        *,
        request_id: str | None = None,
    ) -> QueryResponse:
        req_headers = dict(self._default_headers)
        if request_id:
            req_headers["X-Request-ID"] = request_id

        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.post(
                    self._query_url,
                    json=payload,
                    headers=req_headers,
                )
                return parse_query_response(response)
            except httpx.HTTPError as exc:
                last_exc = NetworkError(
                    f"Network error calling Sentirix API: {exc}",
                    retryable=True,
                )
            except Exception as exc:
                if not should_retry_error(exc):
                    raise
                last_exc = exc

            if attempt >= self._max_retries:
                assert last_exc is not None
                raise last_exc

            retry_after = last_exc.retry_after if isinstance(last_exc, RateLimitError) else None
            time.sleep(compute_backoff(attempt, retry_after))

        assert last_exc is not None
        raise last_exc

    def query(
        self,
        table: str,
        columns: Sequence[str],
        *,
        market: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        request_id: str | None = None,
    ) -> QueryResponse:
        """Execute a unified schema-driven query against any Sentirix dataset."""
        payload = build_query_payload(
            table=table,
            columns=columns,
            market=market,
            filters=filters,
            sort=sort,
            limit=limit,
            offset=offset,
        )
        return self._send(payload, request_id=request_id)

    def iter_query(
        self,
        table: str,
        columns: Sequence[str],
        *,
        market: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        page_size: int | None = None,
        start_offset: int = 0,
        max_rows: int | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Automatically paginate through ``POST /query`` and yield rows one by one."""
        if max_rows is not None and max_rows <= 0:
            return

        offset = start_offset
        yielded = 0

        while True:
            req_limit = page_size
            if max_rows is not None:
                remaining = max_rows - yielded
                if remaining <= 0:
                    return
                if req_limit is None or remaining < req_limit:
                    req_limit = remaining

            resp = self.query(
                table=table,
                columns=columns,
                market=market,
                filters=filters,
                sort=sort,
                limit=req_limit,
                offset=offset,
            )
            for row in resp.data:
                yield row
                yielded += 1
                if max_rows is not None and yielded >= max_rows:
                    return

            if not resp.pagination.has_more or resp.pagination.next_offset is None:
                return
            if resp.pagination.next_offset <= offset:
                return
            offset = resp.pagination.next_offset

    # ------------------------------------------------------------------
    # Schema Discovery (0 credits, works with or without an API key)
    # ------------------------------------------------------------------

    def list_tables(self, *, include_schemas: bool = False) -> list[TableSchema]:
        """List all available Sentirix datasets from the built-in ``table`` catalog (0 credits)."""
        resp = self.query(
            table="table",
            columns=_catalog_columns(include_schemas),
            limit=100,
        )
        return [TableSchema.from_row(row) for row in resp.data]

    def get_schema(self, table_name: str) -> TableSchema:
        """Fetch full field-level schema metadata for a single dataset (0 credits)."""
        resp = self.query(
            table="table",
            columns=_catalog_columns(include_schemas=True),
            filters=[Filter.eq("table_name", table_name)],
            limit=1,
        )
        if not resp.data:
            raise NotFoundError(
                f"Table schema {table_name!r} not found",
                status_code=404,
                code="TABLE_NOT_FOUND",
                request_id=resp.request_id,
            )
        return TableSchema.from_row(resp.data[0])

    # ------------------------------------------------------------------
    # Dataset Convenience Methods
    # ------------------------------------------------------------------

    def search_products(
        self,
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_SEARCH_COLUMNS,
        title: str | None = None,
        brand: str | None = None,
        category_id: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        """Search and filter across 500M+ Amazon products (``product_search``)."""
        return self.query(
            table="product_search",
            market=market,
            columns=columns,
            filters=_build_product_search_filters(
                title=title,
                brand=brand,
                category_id=category_id,
                filters=filters,
            ),
            sort=sort,
            limit=limit,
            offset=offset,
        )

    def get_product_detail(
        self,
        asin: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_DETAIL_COLUMNS,
        limit: int | None = None,
        offset: int = 0,
    ) -> QueryResponse:
        """Fetch full listing details for one or more ASINs (``product_detail``)."""
        return self.query(
            table="product_detail",
            market=market,
            columns=columns,
            filters=[_asin_filter(asin)],
            limit=limit,
            offset=offset,
        )

    def get_product_reviews(
        self,
        asin: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_REVIEW_COLUMNS,
        min_star: int | None = None,
        max_star: int | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        """Query multi-year historical Amazon customer reviews (``product_review``)."""
        return self.query(
            table="product_review",
            market=market,
            columns=columns,
            filters=_build_product_review_filters(
                asin,
                min_star=min_star,
                max_star=max_star,
                start_date=start_date,
                end_date=end_date,
                filters=filters,
            ),
            sort=sort,
            limit=limit,
            offset=offset,
        )

    def get_product_history(
        self,
        asin: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_HISTORY_COLUMNS,
        start_date: str | None = None,
        end_date: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        """Query daily historical price, BSR, rating, and sales trends (``product_history``)."""
        return self.query(
            table="product_history",
            market=market,
            columns=columns,
            filters=_build_product_history_filters(
                asin,
                start_date=start_date,
                end_date=end_date,
                filters=filters,
            ),
            limit=limit,
            offset=offset,
        )

    def get_product_variants(
        self,
        asin: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_VARIANT_COLUMNS,
        limit: int = 100,
        offset: int = 0,
    ) -> QueryResponse:
        """Fetch child SKU variations and monthly sales breakdown (``product_variant``)."""
        return self.query(
            table="product_variant",
            market=market,
            columns=columns,
            filters=[_asin_filter(asin)],
            limit=limit,
            offset=offset,
        )

    def get_product_keywords(
        self,
        asin: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_KEYWORD_COLUMNS,
        keywords_limit: int | None = None,
        filters: Sequence[FilterInput] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        """Reverse-ASIN keyword lookup for organic and sponsored traffic (``product_keyword``)."""
        return self.query(
            table="product_keyword",
            market=market,
            columns=columns,
            filters=_build_product_keyword_filters(
                asin,
                keywords_limit=keywords_limit,
                filters=filters,
            ),
            limit=limit,
            offset=offset,
        )

    def search_keywords(
        self,
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_KEYWORD_COLUMNS,
        keyword: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        """Search Amazon keywords by volume, growth, CTR, CVR, and ABA rank (``keyword``)."""
        combined: list[FilterInput] = []
        if keyword is not None:
            combined.append(Filter.like("keyword", keyword))
        if filters:
            combined.extend(filters)
        return self.query(
            table="keyword",
            market=market,
            columns=columns,
            filters=combined,
            sort=sort,
            limit=limit,
            offset=offset,
        )

    def get_keyword_aba_trend(
        self,
        keyword: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_ABA_TREND_COLUMNS,
        report_type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        """Query Amazon Brand Analytics (ABA) historical rank trends (``keyword_aba_trend``)."""
        return self.query(
            table="keyword_aba_trend",
            market=market,
            columns=columns,
            filters=_build_aba_trend_filters(
                keyword,
                report_type=report_type,
                start_date=start_date,
                end_date=end_date,
                filters=filters,
            ),
            sort=sort,
            limit=limit,
            offset=offset,
        )

    def get_keyword_serp(
        self,
        keyword: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_SERP_COLUMNS,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        """Fetch structured Amazon SERP snapshots for a keyword (``keyword_serp_result``)."""
        kw_filter = (
            Filter.eq("keyword", keyword)
            if isinstance(keyword, str)
            else Filter.in_("keyword", list(keyword))
        )
        return self.query(
            table="keyword_serp_result",
            market=market,
            columns=columns,
            filters=[kw_filter],
            limit=limit,
            offset=offset,
        )

    def get_keyword_questions(
        self,
        keyword: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_QUESTION_COLUMNS,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        """Fetch Amazon Rufus / Alexa shopper questions and answers (``keyword_alexa_question``)."""
        kw_filter = (
            Filter.eq("keyword", keyword)
            if isinstance(keyword, str)
            else Filter.in_("keyword", list(keyword))
        )
        return self.query(
            table="keyword_alexa_question",
            market=market,
            columns=columns,
            filters=[kw_filter],
            limit=limit,
            offset=offset,
        )

    def get_category(
        self,
        category_id: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_CATEGORY_COLUMNS,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        """Look up Amazon category hierarchy, Best Sellers, and New Releases (``category``)."""
        cat_filter = (
            Filter.eq("category_id", category_id)
            if isinstance(category_id, str)
            else Filter.in_("category_id", list(category_id))
        )
        return self.query(
            table="category",
            market=market,
            columns=columns,
            filters=[cat_filter],
            limit=limit,
            offset=offset,
        )

    def get_niche(
        self,
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_NICHE_COLUMNS,
        niche_name: str | None = None,
        asin: str | Sequence[str] | None = None,
        search_term: str | Sequence[str] | None = None,
        filters: Sequence[FilterInput] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        """Query Amazon Product Opportunity Explorer niche summaries (``niche``)."""
        return self.query(
            table="niche",
            market=market,
            columns=columns,
            filters=_build_niche_filters(
                niche_name=niche_name,
                asin=asin,
                search_term=search_term,
                filters=filters,
            ),
            limit=limit,
            offset=offset,
        )


class AsyncSentirixClient:
    """Asynchronous client for the Sentirix.ai Amazon & E-Commerce Data API.

    Mirrors :class:`SentirixClient` with ``async``/``await`` support via ``httpx.AsyncClient``.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        headers: Mapping[str, str] | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        resolved_key = api_key if api_key is not None else os.getenv("SENTIRIX_API_KEY")
        self._api_key = resolved_key
        self._query_url = resolve_query_url(base_url)
        self._max_retries = max(0, int(max_retries))
        self._default_headers = build_default_headers(resolved_key, extra_headers=headers)
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            timeout=timeout,
            headers=self._default_headers,
        )

    @property
    def query_url(self) -> str:
        """Full URL used for ``POST /query`` requests."""
        return self._query_url

    async def aclose(self) -> None:
        """Close the underlying async HTTP connection pool (if owned by this client)."""
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> AsyncSentirixClient:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    async def _send(
        self,
        payload: dict[str, Any],
        *,
        request_id: str | None = None,
    ) -> QueryResponse:
        req_headers = dict(self._default_headers)
        if request_id:
            req_headers["X-Request-ID"] = request_id

        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await self._client.post(
                    self._query_url,
                    json=payload,
                    headers=req_headers,
                )
                return parse_query_response(response)
            except httpx.HTTPError as exc:
                last_exc = NetworkError(
                    f"Network error calling Sentirix API: {exc}",
                    retryable=True,
                )
            except Exception as exc:
                if not should_retry_error(exc):
                    raise
                last_exc = exc

            if attempt >= self._max_retries:
                assert last_exc is not None
                raise last_exc

            retry_after = last_exc.retry_after if isinstance(last_exc, RateLimitError) else None
            await asyncio.sleep(compute_backoff(attempt, retry_after))

        assert last_exc is not None
        raise last_exc

    async def query(
        self,
        table: str,
        columns: Sequence[str],
        *,
        market: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        request_id: str | None = None,
    ) -> QueryResponse:
        """Execute a unified schema-driven query against any Sentirix dataset."""
        payload = build_query_payload(
            table=table,
            columns=columns,
            market=market,
            filters=filters,
            sort=sort,
            limit=limit,
            offset=offset,
        )
        return await self._send(payload, request_id=request_id)

    async def iter_query(
        self,
        table: str,
        columns: Sequence[str],
        *,
        market: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        page_size: int | None = None,
        start_offset: int = 0,
        max_rows: int | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Asynchronously paginate through ``POST /query`` and yield rows one by one."""
        if max_rows is not None and max_rows <= 0:
            return

        offset = start_offset
        yielded = 0

        while True:
            req_limit = page_size
            if max_rows is not None:
                remaining = max_rows - yielded
                if remaining <= 0:
                    return
                if req_limit is None or remaining < req_limit:
                    req_limit = remaining

            resp = await self.query(
                table=table,
                columns=columns,
                market=market,
                filters=filters,
                sort=sort,
                limit=req_limit,
                offset=offset,
            )
            for row in resp.data:
                yield row
                yielded += 1
                if max_rows is not None and yielded >= max_rows:
                    return

            if not resp.pagination.has_more or resp.pagination.next_offset is None:
                return
            if resp.pagination.next_offset <= offset:
                return
            offset = resp.pagination.next_offset

    async def list_tables(self, *, include_schemas: bool = False) -> list[TableSchema]:
        """List all available Sentirix datasets from the built-in ``table`` catalog (0 credits)."""
        resp = await self.query(
            table="table",
            columns=_catalog_columns(include_schemas),
            limit=100,
        )
        return [TableSchema.from_row(row) for row in resp.data]

    async def get_schema(self, table_name: str) -> TableSchema:
        """Fetch full field-level schema metadata for a single dataset (0 credits)."""
        resp = await self.query(
            table="table",
            columns=_catalog_columns(include_schemas=True),
            filters=[Filter.eq("table_name", table_name)],
            limit=1,
        )
        if not resp.data:
            raise NotFoundError(
                f"Table schema {table_name!r} not found",
                status_code=404,
                code="TABLE_NOT_FOUND",
                request_id=resp.request_id,
            )
        return TableSchema.from_row(resp.data[0])

    async def search_products(
        self,
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_SEARCH_COLUMNS,
        title: str | None = None,
        brand: str | None = None,
        category_id: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        return await self.query(
            table="product_search",
            market=market,
            columns=columns,
            filters=_build_product_search_filters(
                title=title,
                brand=brand,
                category_id=category_id,
                filters=filters,
            ),
            sort=sort,
            limit=limit,
            offset=offset,
        )

    async def get_product_detail(
        self,
        asin: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_DETAIL_COLUMNS,
        limit: int | None = None,
        offset: int = 0,
    ) -> QueryResponse:
        return await self.query(
            table="product_detail",
            market=market,
            columns=columns,
            filters=[_asin_filter(asin)],
            limit=limit,
            offset=offset,
        )

    async def get_product_reviews(
        self,
        asin: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_REVIEW_COLUMNS,
        min_star: int | None = None,
        max_star: int | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        return await self.query(
            table="product_review",
            market=market,
            columns=columns,
            filters=_build_product_review_filters(
                asin,
                min_star=min_star,
                max_star=max_star,
                start_date=start_date,
                end_date=end_date,
                filters=filters,
            ),
            sort=sort,
            limit=limit,
            offset=offset,
        )

    async def get_product_history(
        self,
        asin: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_HISTORY_COLUMNS,
        start_date: str | None = None,
        end_date: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        return await self.query(
            table="product_history",
            market=market,
            columns=columns,
            filters=_build_product_history_filters(
                asin,
                start_date=start_date,
                end_date=end_date,
                filters=filters,
            ),
            limit=limit,
            offset=offset,
        )

    async def get_product_variants(
        self,
        asin: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_VARIANT_COLUMNS,
        limit: int = 100,
        offset: int = 0,
    ) -> QueryResponse:
        return await self.query(
            table="product_variant",
            market=market,
            columns=columns,
            filters=[_asin_filter(asin)],
            limit=limit,
            offset=offset,
        )

    async def get_product_keywords(
        self,
        asin: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_PRODUCT_KEYWORD_COLUMNS,
        keywords_limit: int | None = None,
        filters: Sequence[FilterInput] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        return await self.query(
            table="product_keyword",
            market=market,
            columns=columns,
            filters=_build_product_keyword_filters(
                asin,
                keywords_limit=keywords_limit,
                filters=filters,
            ),
            limit=limit,
            offset=offset,
        )

    async def search_keywords(
        self,
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_KEYWORD_COLUMNS,
        keyword: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        combined: list[FilterInput] = []
        if keyword is not None:
            combined.append(Filter.like("keyword", keyword))
        if filters:
            combined.extend(filters)
        return await self.query(
            table="keyword",
            market=market,
            columns=columns,
            filters=combined,
            sort=sort,
            limit=limit,
            offset=offset,
        )

    async def get_keyword_aba_trend(
        self,
        keyword: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_ABA_TREND_COLUMNS,
        report_type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        filters: Sequence[FilterInput] | None = None,
        sort: Mapping[str, SortDirection] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        return await self.query(
            table="keyword_aba_trend",
            market=market,
            columns=columns,
            filters=_build_aba_trend_filters(
                keyword,
                report_type=report_type,
                start_date=start_date,
                end_date=end_date,
                filters=filters,
            ),
            sort=sort,
            limit=limit,
            offset=offset,
        )

    async def get_keyword_serp(
        self,
        keyword: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_SERP_COLUMNS,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        kw_filter = (
            Filter.eq("keyword", keyword)
            if isinstance(keyword, str)
            else Filter.in_("keyword", list(keyword))
        )
        return await self.query(
            table="keyword_serp_result",
            market=market,
            columns=columns,
            filters=[kw_filter],
            limit=limit,
            offset=offset,
        )

    async def get_keyword_questions(
        self,
        keyword: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_QUESTION_COLUMNS,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        kw_filter = (
            Filter.eq("keyword", keyword)
            if isinstance(keyword, str)
            else Filter.in_("keyword", list(keyword))
        )
        return await self.query(
            table="keyword_alexa_question",
            market=market,
            columns=columns,
            filters=[kw_filter],
            limit=limit,
            offset=offset,
        )

    async def get_category(
        self,
        category_id: str | Sequence[str],
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_CATEGORY_COLUMNS,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        cat_filter = (
            Filter.eq("category_id", category_id)
            if isinstance(category_id, str)
            else Filter.in_("category_id", list(category_id))
        )
        return await self.query(
            table="category",
            market=market,
            columns=columns,
            filters=[cat_filter],
            limit=limit,
            offset=offset,
        )

    async def get_niche(
        self,
        *,
        market: str = "us",
        columns: Sequence[str] = _DEFAULT_NICHE_COLUMNS,
        niche_name: str | None = None,
        asin: str | Sequence[str] | None = None,
        search_term: str | Sequence[str] | None = None,
        filters: Sequence[FilterInput] | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> QueryResponse:
        return await self.query(
            table="niche",
            market=market,
            columns=columns,
            filters=_build_niche_filters(
                niche_name=niche_name,
                asin=asin,
                search_term=search_term,
                filters=filters,
            ),
            limit=limit,
            offset=offset,
        )
