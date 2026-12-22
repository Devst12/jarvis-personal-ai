from __future__ import annotations

import asyncio
import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
import yaml

from app.config import PROJECT_ROOT, outbound_http_slot
from app.crawler.store import delete_old_pages, known_fingerprint, save_page
from app.tools.page_reader import PageResolver, _is_public_destination, _resolve_addresses, fetch_page_text
from app.tools.rss import FeedSpec, fetch_feed

USER_AGENT = "ProjectJARVIS/0.1 (personal web crawler)"
SKIP_MARKERS = ("/login", "/signin", "/subscribe", "/checkout", "?paywall")
PAYWALL_TEXT = ("subscribe to continue reading", "subscription required", "this article is for subscribers")


@dataclass(frozen=True)
class Source:
    name: str
    feed_url: str
    enabled: bool = True


def load_sources(path: Path | None = None) -> list[Source]:
    source_path = path or PROJECT_ROOT / "sources.yaml"
    raw = yaml.safe_load(source_path.read_text(encoding="utf-8-sig")) or {}
    items = raw.get("sources")
    if not isinstance(items, list):
        raise ValueError("sources.yaml must contain a 'sources' list.")
    sources: list[Source] = []
    names: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        name, feed_url = str(item.get("name", "")).strip(), str(item.get("feed_url", "")).strip()
        if not name or not feed_url or name in names:
            raise ValueError("Every source needs a unique name and feed_url.")
        names.add(name)
        sources.append(Source(name, feed_url, bool(item.get("enabled", True))))
    return sources


def _entry_fingerprint(entry: dict[str, object]) -> str:
    values = "\n".join(str(entry.get(key, "")) for key in ("title", "updated", "published", "summary", "link"))
    return hashlib.sha256(values.encode("utf-8", errors="replace")).hexdigest()


def _allowed_by_robots(robots_text: str, url: str) -> bool:
    parser = RobotFileParser()
    parser.set_url("robots.txt")
    parser.parse(robots_text.splitlines())
    return parser.can_fetch(USER_AGENT, url)


async def _robots_allowed(url: str, transport: httpx.AsyncBaseTransport | None, resolver: PageResolver) -> bool:
    parts = urlsplit(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    if not await _is_public_destination(robots_url, resolver):
        return False
    async with outbound_http_slot():
        async with httpx.AsyncClient(timeout=10, follow_redirects=False, transport=transport, headers={"User-Agent": USER_AGENT}) as client:
            for attempt in range(3):
                try:
                    response = await client.get(robots_url)
                    if response.status_code == 404:
                        return True
                    if response.status_code in (401, 403):
                        return False
                    response.raise_for_status()
                    return _allowed_by_robots(response.text, url)
                except httpx.HTTPStatusError:
                    return False
                except httpx.RequestError:
                    if attempt == 2:
                        return False
                    await asyncio.sleep(0.25 * (2**attempt))
    return False


def _is_restricted(url: str, body: str) -> bool:
    lower_url, lower_body = url.lower(), body.lower()
    return any(marker in lower_url for marker in SKIP_MARKERS) or any(marker in lower_body for marker in PAYWALL_TEXT)


async def crawl(
    sources: list[Source] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    sources_path: Path | None = None,
    resolver: PageResolver = _resolve_addresses,
) -> dict[str, int]:
    enabled = [source for source in (sources if sources is not None else load_sources(sources_path)) if source.enabled]
    feed_slots = asyncio.Semaphore(5)
    async def get_feed(source: Source) -> tuple[Source, list[dict[str, object]]]:
        async with feed_slots:
            result = await fetch_feed(FeedSpec(source.name, "crawl", source.feed_url), transport=transport)
            return source, result.entries if not result.error else []
    feed_results = await asyncio.gather(*(get_feed(source) for source in enabled))
    candidates: list[tuple[dict[str, object], str]] = []
    seen: set[str] = set()
    for _source, entries in feed_results:
        for entry in entries:
            url = str(entry.get("link", "")).strip()
            if not url or url in seen:
                continue
            seen.add(url)
            fingerprint = _entry_fingerprint(entry)
            if known_fingerprint(url) != fingerprint:
                candidates.append((entry, fingerprint))

    page_slots = asyncio.Semaphore(5)
    last_request: dict[str, float] = {}
    host_locks: dict[str, asyncio.Lock] = {}
    robots_cache: dict[str, bool] = {}
    async def fetch_candidate(entry: dict[str, object], fingerprint: str) -> bool:
        url = str(entry.get("link", "")).strip()
        host = urlsplit(url).netloc.lower()
        async with page_slots:
            lock = host_locks.setdefault(host, asyncio.Lock())
            async with lock:
                if host not in robots_cache:
                    robots_cache[host] = await _robots_allowed(url, transport, resolver)
                    last_request[host] = time.monotonic()
                if not robots_cache[host]:
                    return False
                delay = 1.0 - (time.monotonic() - last_request.get(host, 0.0))
                if delay > 0:
                    await asyncio.sleep(delay)
                result = await fetch_page_text(url, transport=transport, resolver=resolver, force_refresh=True)
                last_request[host] = time.monotonic()
                body = str(result.get("text", ""))
                if not result.get("ok") or _is_restricted(url, body):
                    return False
                save_page(str(result.get("url", url)), str(entry.get("title", "Untitled")), body, fingerprint)
                return True

    outcomes = await asyncio.gather(*(fetch_candidate(entry, fingerprint) for entry, fingerprint in candidates))
    removed = delete_old_pages()
    return {"feeds_checked": len(enabled), "pages_seen": len(seen), "pages_fetched": sum(outcomes), "pages_skipped": len(outcomes) - sum(outcomes), "pages_deleted": removed}
