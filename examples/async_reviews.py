"""Async pagination example for fetching historical Amazon reviews.

Usage:
    export SENTIRIX_API_KEY="sk-your-key"
    python examples/async_reviews.py
"""

import asyncio

from sentirix import AsyncSentirixClient, eq, gte


async def main() -> None:
    async with AsyncSentirixClient() as client:
        count = 0
        async for review in client.iter_query(
            table="product_review",
            market="us",
            columns=["review_id", "review_date", "review_star", "review_title"],
            filters=[eq("asin", "B0C8M8JVMC"), gte("review_date", "2024-01-01")],
            sort={"review_date": "desc"},
            page_size=50,
            max_rows=100,
        ):
            count += 1
            print(f"[{count}] {review.get('review_date')} ({review.get('review_star')}*) {review.get('review_title')}")


if __name__ == "__main__":
    asyncio.run(main())
