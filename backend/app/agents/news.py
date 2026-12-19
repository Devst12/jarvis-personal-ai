import asyncio
import calendar
import hashlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Article, FeedState
from app.tools.rss import FeedFetchResult, FeedSpec, fetch_feed, load_feeds

logger = logging.getLogger(__name__)
MAX_CONCURRENT_FEEDS = 5
MAX_ARTICLE_AGE = timedelta(days=3)


@dataclass(frozen=True)
class FeedResult:
    feed: FeedSpec
    result: FeedFetchResult


def _published_at(entry: dict[str, Any], now: datetime) -> datetime:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed is None:
        return now
    try:
        return datetime.fromtimestamp(calendar.timegm(parsed), tz=timezone.utc)
    except (OverflowError, TypeError, ValueError):
        return now


def _valid_article_url(value: str) -> bool:
    parsed = urlsplit(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


async def collect(
    feeds: Sequence[FeedSpec] | None = None,
    transport: Any = None,
    feeds_path: Path | None = None,
) -> dict[str, Any]:
    configured_feeds = list(feeds) if feeds is not None else load_feeds(feeds_path)
    configured_feeds = [feed for feed in configured_feeds if feed.enabled]
    feed_names = [feed.name for feed in configured_feeds]

    with SessionLocal() as session:
        states = session.scalars(
            select(FeedState).where(FeedState.name.in_(feed_names))
        ).all() if feed_names else []
        state_by_name = {
            state.name: (state.etag, state.last_modified) for state in states
        }

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_FEEDS)

    async def fetch_one(feed: FeedSpec) -> FeedResult:
        etag, last_modified = state_by_name.get(feed.name, (None, None))
        try:
            result = await fetch_feed(
                feed,
                etag=etag,
                last_modified=last_modified,
                transport=transport,
                semaphore=semaphore,
            )
        except Exception as exc:
            result = FeedFetchResult(
                entries=[],
                error=f"Feed processing failed ({type(exc).__name__}).",
            )
        return FeedResult(feed=feed, result=result)

    results = await asyncio.gather(*(fetch_one(feed) for feed in configured_feeds))
    now = datetime.now(timezone.utc)
    cutoff = now - MAX_ARTICLE_AGE
    added = 0
    skipped_old = 0
    errors: list[dict[str, str]] = []

    with SessionLocal() as session:
        for item in results:
            state = session.scalar(
                select(FeedState).where(FeedState.name == item.feed.name)
            )
            if state is None:
                state = FeedState(name=item.feed.name, url=item.feed.url)
                session.add(state)
            state.url = item.feed.url
            state.etag = item.result.etag or state.etag
            state.last_modified = item.result.last_modified or state.last_modified
            state.last_checked_at = now
            state.last_error = item.result.error
            if item.result.error:
                errors.append({"feed": item.feed.name, "error": item.result.error})
                logger.warning("RSS feed failed: name=%s error=%s", item.feed.name, item.result.error)
                continue
            if item.result.not_modified:
                continue

            entries = item.result.entries
            entry_urls = {
                str(entry.get("link", "")).strip()
                for entry in entries
                if str(entry.get("link", "")).strip()
            }
            existing_urls = set(
                session.scalars(
                    select(Article.url).where(Article.url.in_(entry_urls))
                ).all()
            ) if entry_urls else set()

            for entry in entries:
                title = str(entry.get("title", "")).strip()
                url = str(entry.get("link", "")).strip()
                if not title or not _valid_article_url(url) or url in existing_urls:
                    continue
                published_at = _published_at(entry, now)
                if published_at < cutoff:
                    skipped_old += 1
                    continue
                raw_summary = str(entry.get("summary") or entry.get("description") or "").strip()
                content_hash = hashlib.sha256(
                    f"{title.casefold()}\n{url}".encode("utf-8")
                ).hexdigest()
                session.add(
                    Article(
                        title=title[:500],
                        url=url[:2048],
                        source=item.feed.name[:300],
                        category=item.feed.category,
                        published_at=published_at,
                        raw_summary=raw_summary or None,
                        content_hash=content_hash,
                        fetched_at=now,
                        meta={"source_weight": item.feed.weight},
                    )
                )
                existing_urls.add(url)
                added += 1
        session.commit()

    return {
        "feeds_checked": len(configured_feeds),
        "feeds_failed": len(errors),
        "articles_added": added,
        "articles_skipped_old": skipped_old,
        "errors": errors,
    }


__all__ = ["collect", "load_feeds", "FeedSpec"]
