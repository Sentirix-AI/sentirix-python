# Changelog

All notable changes to `sentirix-data` will be documented in this file.

## [0.1.0] - 2026-12-26

### Added
- Initial release of the official `sentirix-data` Python SDK (importable as `sentirix`).
- Synchronous (`SentirixClient`) and asynchronous (`AsyncSentirixClient`) clients powered by `httpx`.
- Strict schema-driven `query()` protocol support and automatic pagination via `iter_query()`.
- 0-credit live schema discovery via `list_tables()` and `get_schema()`.
- Convenience helpers for `product_search`, `product_detail`, `product_review`, `product_history`, `product_variant`, `product_keyword`, `keyword`, `keyword_aba_trend`, `keyword_serp_result`, `keyword_alexa_question`, `category`, and `niche`.
- Typed filter builders (`eq`, `in_`, `like`, `gte`, `lte`), structured exception hierarchy, automatic transient retries, `zstd`/`gzip` negotiation, and optional `pandas.DataFrame` export.
