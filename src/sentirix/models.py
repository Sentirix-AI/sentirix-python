"""Typed request and response models for the Sentirix.ai Data API."""

from __future__ import annotations

import importlib
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

Operator = Literal["eq", "in", "like", "gte", "lte"]
SortDirection = Literal["asc", "desc"]


@dataclass(frozen=True)
class Filter:
    """Single filter predicate for ``POST /query``.

    Multiple filters on the same request are combined with logical AND.
    """

    column: str
    op: Operator
    values: tuple[Any, ...]

    def __init__(self, column: str, op: Operator, values: Sequence[Any]) -> None:
        if not column or not isinstance(column, str):
            raise ValueError("Filter column must be a non-empty string")
        if op not in ("eq", "in", "like", "gte", "lte"):
            raise ValueError(f"Unsupported filter operator: {op!r}")
        if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
            raise TypeError("Filter values must be a sequence (e.g. list or tuple)")
        vals = tuple(values)
        if not vals:
            raise ValueError("Filter values must contain at least one element")
        if op != "in" and len(vals) != 1:
            raise ValueError(f"Operator {op!r} requires exactly 1 value, got {len(vals)}")
        if op == "in" and len(vals) > 100:
            raise ValueError(f"Operator 'in' supports at most 100 values, got {len(vals)}")
        for v in vals:
            if v is None:
                raise ValueError("Filter values cannot contain None")
        object.__setattr__(self, "column", column)
        object.__setattr__(self, "op", op)
        object.__setattr__(self, "values", vals)

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "op": self.op,
            "values": list(self.values),
        }

    @classmethod
    def eq(cls, column: str, value: Any) -> Filter:
        """Exact scalar equality filter."""
        return cls(column=column, op="eq", values=[value])

    @classmethod
    def in_(cls, column: str, values: Sequence[Any]) -> Filter:
        """Set membership filter (1-100 values)."""
        return cls(column=column, op="in", values=list(values))

    @classmethod
    def like(cls, column: str, value: str) -> Filter:
        """Text match / substring filter."""
        return cls(column=column, op="like", values=[value])

    @classmethod
    def gte(cls, column: str, value: int | float | str) -> Filter:
        """Greater-than-or-equal filter for numbers, dates (YYYY-MM-DD), or RFC3339 datetimes."""
        return cls(column=column, op="gte", values=[value])

    @classmethod
    def lte(cls, column: str, value: int | float | str) -> Filter:
        """Less-than-or-equal filter for numbers, dates (YYYY-MM-DD), or RFC3339 datetimes."""
        return cls(column=column, op="lte", values=[value])


def eq(column: str, value: Any) -> Filter:
    """Create an ``eq`` :class:`Filter`."""
    return Filter.eq(column, value)


def in_(column: str, values: Sequence[Any]) -> Filter:
    """Create an ``in`` :class:`Filter`."""
    return Filter.in_(column, values)


def like(column: str, value: str) -> Filter:
    """Create a ``like`` :class:`Filter`."""
    return Filter.like(column, value)


def gte(column: str, value: int | float | str) -> Filter:
    """Create a ``gte`` :class:`Filter`."""
    return Filter.gte(column, value)


def lte(column: str, value: int | float | str) -> Filter:
    """Create a ``lte`` :class:`Filter`."""
    return Filter.lte(column, value)


FilterInput = Filter | Mapping[str, Any]


@dataclass(frozen=True)
class Pagination:
    """Pagination metadata returned with every query response."""

    limit: int
    offset: int
    returned: int
    has_more: bool
    next_offset: int | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Pagination:
        next_off = raw.get("next_offset")
        return cls(
            limit=int(raw.get("limit", 0)),
            offset=int(raw.get("offset", 0)),
            returned=int(raw.get("returned", 0)),
            has_more=bool(raw.get("has_more", False)),
            next_offset=int(next_off) if next_off is not None else None,
        )


@dataclass(frozen=True)
class ResponseMeta:
    """Execution metadata returned with every query response."""

    schema_version: str
    elapsed_ms: int

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ResponseMeta:
        return cls(
            schema_version=str(raw.get("schema_version", "")),
            elapsed_ms=int(raw.get("elapsed_ms", 0)),
        )


@dataclass(frozen=True)
class QueryResponse:
    """Structured response envelope from ``POST /query``."""

    request_id: str
    table: str
    data: list[dict[str, Any]]
    pagination: Pagination
    meta: ResponseMeta
    market: str | None = None
    credit_cost: float = 0.0

    def __len__(self) -> int:
        return len(self.data)

    def __iter__(self) -> Iterator[dict[str, Any]]:
        return iter(self.data)

    def __getitem__(self, index: int) -> dict[str, Any]:
        return self.data[index]

    @property
    def has_more(self) -> bool:
        return self.pagination.has_more

    def to_dataframe(self) -> Any:
        """Convert ``data`` rows to a :class:`pandas.DataFrame`.

        Requires the optional ``pandas`` dependency (``pip install sentirix[pandas]``).
        """
        try:
            pd = importlib.import_module("pandas")
        except ImportError as exc:
            raise ImportError(
                "pandas is required for to_dataframe(). "
                "Install it with: pip install sentirix-data[pandas]"
            ) from exc
        return pd.DataFrame(self.data)

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> QueryResponse:
        credit_raw = raw.get("credit_cost", 0)
        try:
            credit_cost = float(credit_raw) if credit_raw is not None else 0.0
        except (TypeError, ValueError):
            credit_cost = 0.0

        data_raw = raw.get("data")
        rows: list[dict[str, Any]] = list(data_raw) if isinstance(data_raw, list) else []

        return cls(
            request_id=str(raw.get("request_id", "")),
            table=str(raw.get("table", "")),
            market=str(raw["market"]) if raw.get("market") is not None else None,
            data=rows,
            pagination=Pagination.from_dict(raw.get("pagination") or {}),
            meta=ResponseMeta.from_dict(raw.get("meta") or {}),
            credit_cost=credit_cost,
        )


@dataclass(frozen=True)
class FieldSchema:
    """Schema metadata for a single column returned by the ``table`` catalog."""

    field_name: str
    type: str
    description: str
    indexed: bool = False
    sortable: bool = False
    support_operator: tuple[str, ...] = ()
    description_us: str | None = None
    description_ja: str | None = None
    extra_cost: float | None = None
    extra_cost_per_item: float | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> FieldSchema:
        ops = raw.get("support_operator")
        return cls(
            field_name=str(raw.get("field_name", "")),
            type=str(raw.get("type", "")),
            description=str(raw.get("description", "")),
            indexed=bool(raw.get("indexed", False)),
            sortable=bool(raw.get("sortable", False)),
            support_operator=tuple(str(op) for op in ops) if isinstance(ops, list) else (),
            description_us=str(raw["description_us"]) if raw.get("description_us") else None,
            description_ja=str(raw["description_ja"]) if raw.get("description_ja") else None,
            extra_cost=float(raw["extra_cost"]) if raw.get("extra_cost") is not None else None,
            extra_cost_per_item=(
                float(raw["extra_cost_per_item"])
                if raw.get("extra_cost_per_item") is not None
                else None
            ),
        )


@dataclass(frozen=True)
class TableSchema:
    """Metadata for a registered Sentirix dataset returned by ``table`` catalog queries."""

    table_name: str
    description: str = ""
    description_us: str | None = None
    description_ja: str | None = None
    group: str | None = None
    require_filter_fields: tuple[str, ...] = ()
    support_market: tuple[str, ...] = ()
    credit_cost: float = 0.0
    credit_cost_per_col: float = 0.0
    fields: list[FieldSchema] = field(default_factory=list)

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> TableSchema:
        raw_fields = row.get("schemas")
        parsed_fields = (
            [FieldSchema.from_dict(f) for f in raw_fields if isinstance(f, Mapping)]
            if isinstance(raw_fields, list)
            else []
        )
        req_filters = row.get("require_filter_fields")
        markets = row.get("support_market")
        return cls(
            table_name=str(row.get("table_name", "")),
            description=str(row.get("description", "")),
            description_us=str(row["description_us"]) if row.get("description_us") else None,
            description_ja=str(row["description_ja"]) if row.get("description_ja") else None,
            group=str(row["group"]) if row.get("group") else None,
            require_filter_fields=(
                tuple(str(x) for x in req_filters) if isinstance(req_filters, list) else ()
            ),
            support_market=tuple(str(x) for x in markets) if isinstance(markets, list) else (),
            credit_cost=float(row.get("credit_cost") or 0),
            credit_cost_per_col=float(row.get("credit_cost_per_col") or 0),
            fields=parsed_fields,
        )
