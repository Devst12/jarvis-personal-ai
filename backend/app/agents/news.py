import asyncio
import calendar
import hashlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from rapidfuzz.fuzz import token_set_ratio
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import Article, FeedState
from app.tools.rss import FeedFetchResult, FeedSpec, fetch_feed, load_feeds

logger = logging.getLogger(__name__)
MAX_CONCURRENT_FEEDS = 5
MAX_ARTICLE_AGE = timedelta(days=3)
ARTICLE_BODY_RETENTION = timedelta(days=30)
TITLE_SIMILARITY_THRESHOLD = 90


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


def normalize_url(value: str) -> str:
    """Normalize an article URL for duplicate matching."""
    parsed = urlsplit(value.strip())
    host = (parsed.hostname or "").lower()
    if parsed.port:
        host = f"{host}:{parsed.port}"
    if parsed.username or parsed.password:
        auth = f"{parsed.username or ''}:{parsed.password or ''}@"
        host = f"{auth}{host}"
    path = parsed.path.rstrip("/")
    query = urlencode(
        sorted(
            (key, item)
            for key, item in parse_qsl(parsed.query, keep_blank_values=True)
            if not key.lower().startswith("utm_")
        )
    )
    return urlunsplit((parsed.scheme.lower(), host, path, query, ""))


def _canonical(article: Article, articles_by_id: dict[int, Article]) -> Article:
    canonical_id = article.duplicate_of or article.id
    return articles_by_id.get(canonical_id, article)


def _find_duplicate(
    title: str,
    url: str,
    recent_articles: list[Article],
    articles_by_id: dict[int, Article],
    normalized_by_id: dict[int, str],
) -> Article | None:
    normalized = normalize_url(url)
    for article in recent_articles:
        if normalized_by_id.get(article.id) == normalized:
            return _canonical(article, articles_by_id)
    for article in recent_articles:
        if token_set_ratio(title, article.title) >= TITLE_SIMILARITY_THRESHOLD:
            return _canonical(article, articles_by_id)
    return None


def _add_cluster_source(canonical: Article, source: str) -> bool:
    meta = dict(canonical.meta or {})
    default_sources = [canonical.source] if canonical.source else []
    sources = list(meta.get("cluster_sources", default_sources))
    if source in sources:
        return False
    sources.append(source)
    meta["cluster_sources"] = sources
    canonical.meta = meta
    canonical.cluster_count = len(sources)
    return True


def _save_article(
    session: Session,
    feed: FeedSpec,
    title: str,
    url: str,
    published_at: datetime,
    raw_summary: str | None,
    now: datetime,
    recent_articles: list[Article],
    articles_by_id: dict[int, Article],
    normalized_by_id: dict[int, str],
    known_urls: set[str],
) -> tuple[bool, bool, bool]:
    duplicate = _find_duplicate(
        title, url, recent_articles, articles_by_id, normalized_by_id
    )
    if url in known_urls:
        if duplicate is None:
            return False, False, True
        source_added = _add_cluster_source(duplicate, feed.name)
        return False, source_added, not source_added

    article = Article(
        title=title[:500],
        url=url[:2048],
        source=feed.name[:300],
        category=feed.category,
        published_at=published_at,
        raw_summary=raw_summary,
        content_hash=hashlib.sha256(
            f"{title.casefold()}\n{normalize_url(url)}".encode("utf-8")
        ).hexdigest(),
        fetched_at=now,
        body=None,
        duplicate_of=duplicate.id if duplicate else None,
        cluster_count=1,
        meta={"source_weight": feed.weight},
    )
    session.add(article)
    session.flush()
    if duplicate is not None:
        _add_cluster_source(duplicate, feed.name)
        _add_cluster_source(article, feed.name)
    articles_by_id[article.id] = article
    normalized_by_id[article.id] = normalize_url(url)
    recent_articles.append(article)
    known_urls.add(url)
    return True, duplicate is not None, False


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
            canonical = _canonical(article, articles_by_id)
            if article.source:
                _add_cluster_source(canonical, article.source)
        all_urls = session.scalars(select(Article.url).where(Article.url.is_not(None))).all()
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
                was_added, was_linked, was_skipped = _save_article(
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


__all__ = ["collect", "load_feeds", "FeedSpec", "normalize_url", "cleanup_old_bodies"]
