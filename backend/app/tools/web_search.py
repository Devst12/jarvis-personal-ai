from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol
from urllib.parse import urlsplit

from app.config import outbound_search_slot

logger = logging.getLogger(__name__)
RawSearch = Callable[[str, int], list[dict[str, object]]]


class SearchProvider(Protocol):
    async def search(self, query: str, max_results: int) -> list[dict[str, str]]: ...


def _ddgs_text_search(query: str, max_results: int) -> list[dict[str, object]]:
    from ddgs import DDGS

    return DDGS(timeout=15).text(query, max_results=max_results)


def _valid_result_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return (
            parts.scheme.lower() in {"http", "https"}
            and bool(parts.hostname)
            and parts.username is None
            and parts.password is None
        )
    except ValueError:
        return False


class DDGSProvider:
    def __init__(self, raw_search: RawSearch = _ddgs_text_search) -> None:
        self._raw_search = raw_search

    async def search(self, query: str, max_results: int) -> list[dict[str, str]]:
        async with outbound_search_slot():
            loop = asyncio.get_running_loop()
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="jarvis-search") as executor:
                rows = await loop.run_in_executor(
                    executor, self._raw_search, query, max_results
                )
        results: list[dict[str, str]] = []
        for row in rows:
            title = str(row.get("title") or "").strip()
            url = str(row.get("href") or row.get("url") or "").strip()
            snippet = str(row.get("body") or row.get("snippet") or "").strip()
            if title and _valid_result_url(url):
                results.append({"title": title[:500], "url": url[:2048], "snippet": snippet[:1000]})
            if len(results) >= max_results:
                break
        return results


async def search_web(
    query: str,
    max_results: int = 5,
    provider: SearchProvider | None = None,
) -> dict[str, object]:
    normalized_query = query.strip()
    if not normalized_query:
        return {"ok": False, "error": "Search query must not be empty."}
    try:
        results = await (provider or DDGSProvider()).search(normalized_query, max_results)
    except Exception as exc:
        logger.warning("Web search failed (%s).", type(exc).__name__)
        return {"ok": False, "error": "Web search is temporarily unavailable."}
    return {"ok": True, "results": results}
