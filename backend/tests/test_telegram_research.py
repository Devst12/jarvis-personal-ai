import asyncio
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.db import create_database_engine, init_db
from app.models import Notification, Report
from app.notify import events, telegram_research


@pytest.fixture
def research_notification_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    engine = create_database_engine(tmp_path / "research-notification.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(events, "SessionLocal", factory)
    monkeypatch.setattr(telegram_research, "SessionLocal", factory)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    yield factory
    engine.dispose()


def test_completion_sends_summary_and_report_file(
    research_notification_database: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    report_path = tmp_path / "data" / "reports" / "research-test.md"
    report_path.parent.mkdir(parents=True)
    report_path.write_text("# Test report", encoding="utf-8")
    with research_notification_database() as session:
        report = Report(
            title="Test research",
            kind="research",
            body_markdown="# Test report",
            meta={
                "file": "data/reports/research-test.md",
                "summary": ["The source supports a test result."],
            },
        )
        session.add(report)
        session.commit()
        report_id = report.id

    bot = SimpleNamespace(send_document=AsyncMock())

    class Service:
        _allowed_chat_id = "123"

        @staticmethod
        def _get_bot() -> SimpleNamespace:
            return bot

        @staticmethod
        async def dispatch_notification(_notification_id: int) -> str:
            return "sent"

    asyncio.run(telegram_research.send_research_completion(Service(), report_id))

    bot.send_document.assert_awaited_once()
    assert bot.send_document.await_args.kwargs["filename"] == "research-test.md"
    with research_notification_database() as session:
        notification = session.query(Notification).one()
        assert notification.event_type == "research_complete"
        assert "The source supports a test result." in notification.body
