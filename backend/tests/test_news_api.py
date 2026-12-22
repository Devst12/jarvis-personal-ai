from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.agents import reporting
from app.api import news as news_api
from app.config import settings
from app.db import create_database_engine, init_db
from app.main import app
from app.models import Article, CrawledPage


@pytest.fixture
def news_api_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    engine = create_database_engine(tmp_path / "news-api-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(news_api, "SessionLocal", factory)
    monkeypatch.setattr(reporting, "SessionLocal", factory)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    yield factory
    engine.dispose()


def test_news_list_filters_categories_and_suppresses_cluster_duplicates(
    news_api_database: sessionmaker[Session],
) -> None:
    now = datetime.now(timezone.utc)
    with news_api_database() as session:
        canonical = Article(
            title="AI model release",
            url="https://news.test/model",
            source="AI News",
            category="ai_tech",
            summary="A model was released.",
            importance=4,
            score=6.0,
            cluster_count=2,
            published_at=now,
            fetched_at=now,
            meta={},
        )
        session.add(canonical)
        session.flush()
        session.add(
            Article(
                title="AI model release copy",
                url="https://copy.test/model",
                source="Mirror",
                category="ai_tech",
                duplicate_of=canonical.id,
                cluster_count=1,
                fetched_at=now,
                meta={},
            )
        )
        session.add(
            Article(
                title="World election update",
                url="https://news.test/election",
                source="World News",
                category="world",
                raw_summary="Election news.",
                fetched_at=now,
                meta={},
            )
        )
        session.commit()

    headers = {"Authorization": f"Bearer {settings.api_token}"}
    with TestClient(app) as client:
        response = client.get(
            "/api/news",
            headers=headers,
            params={"category": "ai_tech", "q": "model", "limit": 1},
        )
        world = client.get("/api/news", headers=headers, params={"category": "world"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert len(payload["items"]) == 1
    assert payload["items"][0]["cluster_count"] == 2
    assert world.status_code == 200
    assert world.json()["items"][0]["title"] == "World election update"


def test_briefing_run_saves_report_markdown_and_compact_telegram_text(
    news_api_database: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    now = datetime.now(timezone.utc)
    with news_api_database() as session:
        canonical = Article(
            title="AI model release",
            url="https://news.test/model",
            source="AI News",
            category="ai_tech",
            summary="A model was released.",
            importance=4,
            score=6.0,
            cluster_count=2,
            published_at=now,
            fetched_at=now,
            meta={},
        )
        session.add(canonical)
        session.flush()
        session.add(
            Article(
                title="AI model release copy",
                url="https://copy.test/model",
                source="Mirror",
                category="ai_tech",
                duplicate_of=canonical.id,
                cluster_count=1,
                fetched_at=now,
                meta={},
            )
        )
        session.add(
            Article(
                title="World election update",
                url="https://news.test/election",
                source="World News",
                category="world",
                summary="A major election update.",
                importance=3,
                score=4.0,
                published_at=now,
                fetched_at=now,
                meta={},
            )
        )
        session.add(
            CrawledPage(
                url="https://crawl.test/idle-story",
                title="Idle crawler story",
                text="Full crawled page content.",
                source_fingerprint="idle-fingerprint",
                summary="A saved summary from an idle crawl.",
                summarized_at=now,
                fetched_at=now,
            )
        )
        session.commit()

    today = datetime.now(ZoneInfo(settings.timezone)).date()
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    with TestClient(app) as client:
        created = client.post(
            "/api/briefings/run",
            headers=headers,
            json={"date": today.isoformat()},
        )
        listed = client.get("/api/briefings", headers=headers)
        detail = client.get(
            f"/api/briefings/{created.json()['id']}",
            headers=headers,
        )

    assert created.status_code == 201
    body = created.json()
    assert body["stats"] == {
        "articles_collected": 3,
        "duplicates_removed": 1,
        "items_scored": 2,
        "crawled_pages_summarized": 1,
    }
    assert "[AI model release](https://news.test/model)" in body["markdown"]
    assert "[Idle crawler story](https://crawl.test/idle-story)" in body["markdown"]
    assert "A saved summary from an idle crawl." in body["markdown"]
    assert len(body["telegram_text"]) <= 3500
    assert "https://news.test/model" in body["telegram_text"]
    assert "https://crawl.test/idle-story" in body["telegram_text"]
    assert (tmp_path / "data" / "reports" / f"briefing-{today.isoformat()}.md").exists()
    assert listed.status_code == 200 and listed.json()["total"] == 1
    assert detail.status_code == 200
    assert detail.json()["markdown"] == body["markdown"]


def test_news_collect_endpoint_returns_collection_and_scoring_results(
    news_api_database: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_collect() -> dict[str, object]:
        return {"feeds_checked": 1, "articles_added": 2, "errors": []}

    async def fake_score() -> dict[str, int]:
        return {"articles_scored": 2, "fallback_summaries": 0}

    monkeypatch.setattr(news_api, "collect", fake_collect)
    monkeypatch.setattr(news_api, "score_and_summarize", fake_score)
    headers = {"Authorization": f"Bearer {settings.api_token}"}

    with TestClient(app) as client:
        response = client.post("/api/news/collect", headers=headers)

    assert response.status_code == 200
    assert response.json()["articles_added"] == 2
    assert response.json()["scoring"]["articles_scored"] == 2
