import asyncio
import calendar
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select

from app.db import SessionLocal
from app.agents.news_dedupe import (
    add_cluster_source,
    canonical_article,
    normalize_url,
    save_article,
)
from app.models import Article, FeedState
from app.tools.rss import FeedFetchResult, FeedSpec, fetch_feed, load_feeds

logger = logging.getLogger(__name__)
MAX_CONCURRENT_FEEDS = 5
MAX_ARTICLE_AGE = timedelta(days=3)
ARTICLE_BODY_RETENTION = timedelta(days=30)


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
    try:
        parsed.port
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


async def collect(
    feeds: Sequence[FeedSpec] | None = None,
    transport: Any = None,
    feeds_path: Path | None = None,
) -> dict[str, Any]:
    configured_feeds = list(feeds) if feeds is not None else load_feeds(feeds_path)
    if feeds is None:
        from app.settings_store import disabled_feed_names

        disabled = disabled_feed_names()
        configured_feeds = [feed for feed in configured_feeds if feed.name not in disabled]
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
    duplicates_linked = 0
    duplicates_skipped = 0
    errors: list[dict[str, str]] = []

    with SessionLocal() as session:
        recent_articles = session.scalars(
            select(Article).where(
                func.coalesce(Article.published_at, Article.fetched_at) >= cutoff
            )
        ).all()
        articles_by_id = {article.id: article for article in recent_articles}
        normalized_by_id = {
            article.id: normalize_url(article.url)
            for article in recent_articles
            if article.url
        }
        for article in recent_articles:
            canonical = canonical_article(article, articles_by_id)
            if article.source:
                add_cluster_source(canonical, article.source)
        all_urls = session.scalars(
            select(Article.url).where(Article.url.is_not(None))
        ).all()
        known_urls = set(all_urls)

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
                logger.warning(
                    "RSS feed failed: name=%s error=%s",
                    item.feed.name,
                    item.result.error,
                )
                continue
            if item.result.not_modified:
                continue

            for entry in item.result.entries:
                title = str(entry.get("title", "")).strip()
                url = str(entry.get("link", "")).strip()
                if not title or not _valid_article_url(url):
                    continue
                published_at = _published_at(entry, now)
                if published_at < cutoff:
                    skipped_old += 1
                    continue
                summary = str(
                    entry.get("summary") or entry.get("description") or ""
                ).strip()
                was_added, was_linked, was_skipped = save_article(
                    session=session,
                    feed=item.feed,
                    title=title,
                    url=url,
                    published_at=published_at,
                    raw_summary=summary or None,
                    now=now,
                    recent_articles=recent_articles,
                    articles_by_id=articles_by_id,
                    normalized_by_id=normalized_by_id,
                    known_urls=known_urls,
                )
                added += int(was_added)
                duplicates_linked += int(was_linked)
                duplicates_skipped += int(was_skipped)
        session.commit()

    return {
        "feeds_checked": len(configured_feeds),
        "feeds_failed": len(errors),
        "articles_added": added,
        "articles_skipped_old": skipped_old,
        "duplicates_linked": duplicates_linked,
        "duplicates_skipped": duplicates_skipped,
        "errors": errors,
    }


def cleanup_old_bodies(now: datetime | None = None) -> int:
    cutoff = (now or datetime.now(timezone.utc)) - ARTICLE_BODY_RETENTION
    with SessionLocal() as session:
        articles = session.scalars(
            select(Article).where(
                Article.body.is_not(None), Article.fetched_at < cutoff
            )
        ).all()
        for article in articles:
            article.body = None
        session.commit()
        return len(articles)


async def score_and_summarize(
    client: Any = None, transport: Any = None
) -> dict[str, int]:
    from app.agents.news_scoring import score_and_summarize as score

    return await score(client=client, transport=transport)


__all__ = [
    "collect",
    "load_feeds",
    "FeedSpec",
    "normalize_url",
    "cleanup_old_bodies",
    "score_and_summarize",
]
