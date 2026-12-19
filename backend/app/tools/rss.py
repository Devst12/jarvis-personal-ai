import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import feedparser
import httpx
import yaml

from app.config import PROJECT_ROOT


@dataclass(frozen=True)
class FeedSpec:
    name: str
    category: str
    url: str
    weight: float = 1.0
    enabled: bool = True


@dataclass(frozen=True)
class FeedFetchResult:
    entries: list[dict[str, Any]]
    etag: str | None = None
    last_modified: str | None = None
    not_modified: bool = False
    error: str | None = None


def load_feeds(path: Path | None = None) -> list[FeedSpec]:
    feed_path = path or PROJECT_ROOT / "feeds.yaml"
    data = yaml.safe_load(feed_path.read_text(encoding="utf-8-sig")) or {}
    raw_feeds = data.get("feeds")
    if not isinstance(raw_feeds, list):
        raise ValueError("feeds.yaml must contain a 'feeds' list.")

    feeds: list[FeedSpec] = []
    seen_names: set[str] = set()
    for item in raw_feeds:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        category = str(item.get("category", "")).strip()
        url = str(item.get("url", "")).strip()
        if not name or not category or not url or name in seen_names:
            raise ValueError("Every feed needs a unique name, category, and URL.")
        seen_names.add(name)
        feeds.append(
            FeedSpec(
                name=name,
                category=category,
                url=url,
                weight=float(item.get("weight", 1.0)),
                enabled=bool(item.get("enabled", True)),
            )
        )
    return feeds


async def fetch_feed(
    feed: FeedSpec,
    etag: str | None = None,
    last_modified: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    semaphore: asyncio.Semaphore | None = None,
) -> FeedFetchResult:
    headers = {"User-Agent": "ProjectJARVIS/0.1 (RSS reader)"}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    async def request() -> FeedFetchResult:
        try:
            async with httpx.AsyncClient(
                timeout=15,
                follow_redirects=True,
                transport=transport,
            ) as client:
                for attempt in range(3):
                    try:
                        response = await client.get(feed.url, headers=headers)
                        if response.status_code == 304:
                            return FeedFetchResult(
                                entries=[],
                                etag=etag,
                                last_modified=last_modified,
                                not_modified=True,
                            )
                        if response.status_code == 429 or response.status_code >= 500:
                            if attempt < 2:
                                await asyncio.sleep(0.5 * (2**attempt))
                                continue
                        response.raise_for_status()
                        parsed = feedparser.parse(response.content)
                        entries = [dict(entry) for entry in parsed.entries]
                        if parsed.bozo and not entries:
                            return FeedFetchResult(
                                entries=[],
                                error="Feed response could not be parsed.",
                            )
                        return FeedFetchResult(
                            entries=entries,
                            etag=response.headers.get("ETag"),
                            last_modified=response.headers.get("Last-Modified"),
                        )
                    except httpx.HTTPStatusError as exc:
                        return FeedFetchResult(
                            entries=[],
                            error=f"HTTP status {exc.response.status_code}.",
                        )
                    except httpx.RequestError as exc:
                        if attempt < 2:
                            await asyncio.sleep(0.5 * (2**attempt))
                            continue
                        return FeedFetchResult(
                            entries=[],
                            error=f"Request failed ({type(exc).__name__}).",
                        )
            return FeedFetchResult(entries=[], error="Feed request retries were exhausted.")
        except httpx.RequestError as exc:
            return FeedFetchResult(entries=[], error=f"Request failed ({type(exc).__name__}).")

    if semaphore is None:
        return await request()
    async with semaphore:
        return await request()


__all__ = ["FeedSpec", "FeedFetchResult", "fetch_feed", "load_feeds"]
