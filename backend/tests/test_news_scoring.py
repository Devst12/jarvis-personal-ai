from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agents import news_scoring
from app.db import create_database_engine, init_db
from app.models import Article


class FakeLLM:
    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    async def chat(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> str:
        self.calls.append(
            {"messages": messages, "model": model, "temperature": temperature, "json_mode": json_mode}
        )
        return self.response


@pytest.fixture
def scoring_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    engine = create_database_engine(tmp_path / "scoring-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(news_scoring, "SessionLocal", factory)
    monkeypatch.setattr(news_scoring.settings, "llm_model_fast", "test-fast-model")
    yield factory
    engine.dispose()


def _add_article(factory: sessionmaker[Session]) -> int:
    with factory() as session:
        article = Article(
            title="Security update fixes CVE vulnerability",
            url="https://news.test/security-update",
            source="Test News",
            category="cybersecurity",
            published_at=datetime.now(timezone.utc),
            raw_summary="The publisher reports a security update and CVE fix.",
            fetched_at=datetime.now(timezone.utc),
            cluster_count=2,
            meta={"source_weight": 1.0},
        )
        session.add(article)
        session.commit()
        return article.id


@pytest.mark.asyncio
async def test_score_summary_and_fetches_full_text_for_importance_four_or_five(
    scoring_database: sessionmaker[Session],
) -> None:
    article_id = _add_article(scoring_database)
    fake_llm = FakeLLM(
        '{"articles":[{"id":%d,"summary":"A security update fixes a serious CVE vulnerability.",'
        '"importance":4,"reason":"The CVE fix affects software security."}]}' % article_id
    )
    requested_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(
            200,
            text="<html><body><article><p>Full extracted article text for the security update.</p></article></body></html>",
        )

    result = await news_scoring.score_and_summarize(
        client=fake_llm,
        transport=httpx.MockTransport(handler),
    )

    assert result == {
        "articles_scored": 1,
        "fallback_summaries": 0,
        "article_bodies_fetched": 1,
    }
    assert fake_llm.calls[0]["model"] == "test-fast-model"
    assert fake_llm.calls[0]["json_mode"] is True
    assert requested_urls == ["https://news.test/security-update"]
    with scoring_database() as session:
        article = session.get(Article, article_id)
        assert article is not None
        assert article.summary == "A security update fixes a serious CVE vulnerability."
        assert article.importance == 4
        assert article.importance_reason == "The CVE fix affects software security."
        assert article.score is not None and article.score > 0
        assert article.body is not None
        assert "Full extracted article text" in article.body


@pytest.mark.asyncio
async def test_invalid_model_json_uses_feed_summary_fallback(
    scoring_database: sessionmaker[Session],
) -> None:
    article_id = _add_article(scoring_database)
    fake_llm = FakeLLM("not valid JSON")

    result = await news_scoring.score_and_summarize(client=fake_llm)

    assert result["fallback_summaries"] == 1
    assert result["article_bodies_fetched"] == 0
    with scoring_database() as session:
        article = session.get(Article, article_id)
        assert article is not None
        assert article.summary == article.raw_summary[:200]
        assert 1 <= article.importance <= 5
        assert article.importance_reason
        assert article.body is None
