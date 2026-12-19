from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agents import news
from app.db import create_database_engine, init_db
from app.models import Article, FeedState
from app.tools.rss import FeedSpec


def _rss_item(title: str, url: str, published: datetime) -> str:
    return (
        "<item>"
        f"<title>{title}</title><link>{url}</link>"
        f"<pubDate>{format_datetime(published)}</pubDate>"
        f"<description>{title} summary</description>"
        "</item>"
    )


def _rss(*items: str) -> bytes:
    return (
        "<?xml version='1.0'?><rss version='2.0'><channel>"
        "<title>Test Feed</title>"
        + "".join(items)
        + "</channel></rss>"
    ).encode()


@pytest.fixture
def news_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> sessionmaker[Session]:
    engine = create_database_engine(tmp_path / "news-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(news, "SessionLocal", factory)
    yield factory
    engine.dispose()


@pytest.mark.asyncio
async def test_collect_adds_recent_skips_old_and_records_failed_feed(
    news_database: sessionmaker[Session],
) -> None:
    now = datetime.now(timezone.utc)
    good_feed = FeedSpec("Good", "ai_tech", "https://feeds.test/good")
    bad_feed = FeedSpec("Broken", "world", "https://feeds.test/broken")
    body = _rss(
        _rss_item("Recent story", "https://news.test/recent", now - timedelta(hours=2)),
        _rss_item("Old story", "https://news.test/old", now - timedelta(days=4)),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/broken":
            return httpx.Response(503)
        return httpx.Response(200, content=body, headers={"ETag": '"v1"'})

    result = await news.collect(
        feeds=[good_feed, bad_feed],
        transport=httpx.MockTransport(handler),
    )

    assert result["feeds_checked"] == 2
    assert result["feeds_failed"] == 1
    assert result["articles_added"] == 1
    assert result["articles_skipped_old"] == 1
    with news_database() as session:
        article = session.scalar(select(Article))
        state = session.scalar(select(FeedState).where(FeedState.name == "Broken"))
        good_state = session.scalar(select(FeedState).where(FeedState.name == "Good"))
        assert article is not None
        assert article.title == "Recent story"
        assert article.category == "ai_tech"
        assert article.raw_summary == "Recent story summary"
        assert good_state is not None and good_state.etag == '"v1"'
        assert state is not None and state.last_error == "HTTP status 503."


@pytest.mark.asyncio
async def test_collect_sends_saved_etag_and_handles_not_modified(
    news_database: sessionmaker[Session],
) -> None:
    feed = FeedSpec("Cached", "science_space", "https://feeds.test/cached")
    with news_database() as session:
        session.add(FeedState(name=feed.name, url=feed.url, etag='"stored"'))
        session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("If-None-Match") == '"stored"'
        return httpx.Response(304)

    result = await news.collect(
        feeds=[feed],
        transport=httpx.MockTransport(handler),
    )
    assert result["feeds_failed"] == 0
    assert result["articles_added"] == 0


@pytest.mark.asyncio
async def test_collect_links_similar_titles_into_one_cluster(
    news_database: sessionmaker[Session],
) -> None:
    now = datetime.now(timezone.utc)
    first = FeedSpec("Source One", "ai_tech", "https://feeds.test/one")
    second = FeedSpec("Source Two", "ai_tech", "https://feeds.test/two")
    responses = {
        "/one": _rss_item(
            "OpenAI releases a major new model",
            "https://news.test/openai-model?utm_source=feed-one",
            now,
        ),
        "/two": _rss_item(
            "OpenAI releases major new model",
            "https://another.test/openai-release",
            now,
        ),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_rss(responses[request.url.path]))

    result = await news.collect(
        feeds=[first, second],
        transport=httpx.MockTransport(handler),
    )

    assert result["articles_added"] == 2
    assert result["duplicates_linked"] == 1
    with news_database() as session:
        articles = session.scalars(select(Article).order_by(Article.id)).all()
        assert len(articles) == 2
        assert articles[0].cluster_count == 2
        assert articles[1].duplicate_of == articles[0].id


def test_normalize_url_removes_tracking_fragment_and_trailing_slash() -> None:
    assert news.normalize_url(
        "HTTPS://Example.COM/story/?utm_source=rss&id=4#comments"
    ) == "https://example.com/story?id=4"


def test_cleanup_old_bodies_keeps_article_metadata(
    news_database: sessionmaker[Session],
) -> None:
    old_date = datetime.now(timezone.utc) - timedelta(days=31)
    with news_database() as session:
        article = Article(
            title="Retained title",
            url="https://news.test/retained",
            source="Test",
            category="world",
            summary="Retained summary",
            body="Old full article text",
            fetched_at=old_date,
            cluster_count=1,
            meta={},
        )
        session.add(article)
        session.commit()

    assert news.cleanup_old_bodies() == 1
    with news_database() as session:
        article = session.scalar(select(Article))
        assert article is not None
        assert article.body is None
        assert article.title == "Retained title"
        assert article.url == "https://news.test/retained"
        assert article.summary == "Retained summary"

@pytest.mark.asyncio
async def test_second_collection_reports_existing_article_as_skipped_duplicate(
    news_database: sessionmaker[Session],
) -> None:
    now = datetime.now(timezone.utc)
    feed = FeedSpec("Repeat Source", "world", "https://feeds.test/repeat")
    body = _rss_item("Repeated news story", "https://news.test/repeated", now)
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(200, content=_rss(body))
    )

    first_run = await news.collect(feeds=[feed], transport=transport)
    second_run = await news.collect(feeds=[feed], transport=transport)

    assert first_run["articles_added"] == 1
    assert second_run["articles_added"] == 0
    assert second_run["duplicates_skipped"] == 1
    with news_database() as session:
        assert len(session.scalars(select(Article)).all()) == 1
