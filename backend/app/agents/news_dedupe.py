import hashlib
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from rapidfuzz.fuzz import token_set_ratio
from sqlalchemy.orm import Session

from app.models import Article
from app.tools.rss import FeedSpec

TITLE_SIMILARITY_THRESHOLD = 90


def normalize_url(value: str) -> str:
    """Normalize article URLs for duplicate matching."""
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


def canonical_article(
    article: Article, articles_by_id: dict[int, Article]
) -> Article:
    canonical_id = article.duplicate_of or article.id
    return articles_by_id.get(canonical_id, article)


def find_duplicate(
    title: str,
    url: str,
    recent_articles: list[Article],
    articles_by_id: dict[int, Article],
    normalized_by_id: dict[int, str],
) -> Article | None:
    normalized = normalize_url(url)
    for article in recent_articles:
        if normalized_by_id.get(article.id) == normalized:
            return canonical_article(article, articles_by_id)
    for article in recent_articles:
        if token_set_ratio(title, article.title) >= TITLE_SIMILARITY_THRESHOLD:
            return canonical_article(article, articles_by_id)
    return None


def add_cluster_source(canonical: Article, source: str) -> bool:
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


def save_article(
    session: Session,
    feed: FeedSpec,
    title: str,
    url: str,
    published_at: Any,
    raw_summary: str | None,
    now: Any,
    recent_articles: list[Article],
    articles_by_id: dict[int, Article],
    normalized_by_id: dict[int, str],
    known_urls: set[str],
) -> tuple[bool, bool, bool]:
    duplicate = find_duplicate(
        title, url, recent_articles, articles_by_id, normalized_by_id
    )
    if url in known_urls:
        if duplicate is None:
            return False, False, True
        source_added = add_cluster_source(duplicate, feed.name)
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
        add_cluster_source(duplicate, feed.name)
        add_cluster_source(article, feed.name)
    articles_by_id[article.id] = article
    normalized_by_id[article.id] = normalize_url(url)
    recent_articles.append(article)
    known_urls.add(url)
    return True, duplicate is not None, False
