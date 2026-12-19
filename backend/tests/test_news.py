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
