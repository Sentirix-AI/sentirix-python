"""Quickstart example for the Sentirix Python SDK.

Usage:
    export SENTIRIX_API_KEY="sk-your-key"
    python examples/quickstart.py
"""

from sentirix import SentirixClient, gte


def main() -> None:
    with SentirixClient() as client:
        # 0-credit live schema discovery (works even without an API key)
        tables = client.list_tables()
        print(f"Available datasets ({len(tables)}): {[t.table_name for t in tables]}")

        # Search top-selling wireless earbuds on Amazon US
        resp = client.search_products(
            market="us",
            title="wireless earbuds",
            filters=[gte("rating", 4.4)],
            sort={"month_sales": "desc"},
            limit=5,
        )
        print(f"Request {resp.request_id} finished in {resp.meta.elapsed_ms}ms (cost={resp.credit_cost})")
        for row in resp:
            print(f"  {row.get('asin')} | ${row.get('price')} | sales={row.get('month_sales')} | {row.get('title')}")


if __name__ == "__main__":
    main()
