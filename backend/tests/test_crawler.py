from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.crawler import runner, store
from app.crawler.runner import Source
from app.db import create_database_engine, init_db
from app.models import CrawledPage


@pytest.fixture
def crawler_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    engine = create_database_engine(tmp_path / "crawler-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(store, "SessionLocal", factory)
    yield factory
    engine.dispose()


def test_fts_save_search_update_and_expiration(crawler_db: sessionmaker[Session]) -> None:
    store.save_page("https://site.test/a", "Solar update", "New solar telescope results", "one")
    started = datetime.now(timezone.utc)
    assert store.search_pages("telescope")
    store.save_page("https://site.test/a", "Solar update", "Changed lunar results", "two")
    assert store.search_pages("lunar")
    assert store.search_pages("telescope") == []
    with crawler_db() as session:
        page = session.query(CrawledPage).one()
        page.fetched_at = started - timedelta(days=31)
        session.commit()
    assert store.delete_old_pages(started) == 1
    assert store.search_pages("lunar") == []


def test_crawl_uses_rss_robots_and_page_reader(
    crawler_db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_feed(*_args: object, **_kwargs: object) -> object:
        from app.tools.rss import FeedFetchResult

        return FeedFetchResult(entries=[{"link": "https://example.test/story", "title": "A useful story", "published": "today"}])

    monkeypatch.setattr(runner, "fetch_feed", fake_feed)
    requests: list[str] = []
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, text="<html><title>A useful story</title><body><article>Excellent crawler test material about telescopes.</article></body></html>", headers={"content-type": "text/html"})

    transport = httpx.MockTransport(handler)
    async def public(_host: str, _port: int) -> set[str]:
        return {"93.184.216.34"}

    result = asyncio.run(runner.crawl([Source("test", "https://example.test/feed")], transport, resolver=public))
    assert result["pages_fetched"] == 1
    assert any(url.endswith("robots.txt") for url in requests)
    assert store.search_pages("telescopes")


def test_robots_block_and_paywall_detection() -> None:
    assert runner._allowed_by_robots("User-agent: *\nDisallow: /private", "https://site.test/private/story") is False
    assert runner._is_restricted("https://site.test/story", "Subscribe to continue reading")
