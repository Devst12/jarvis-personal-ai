import asyncio
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db import create_database_engine, init_db
from app.models import Notification
from app.notify import events
from app.notify.notification_policy import is_quiet_time, seconds_until_quiet_end
from app.notify.telegram_notifications import TelegramNotifications


class RecordingBot:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_message(self, **kwargs: Any) -> SimpleNamespace:
        self.sent.append(kwargs)
        return SimpleNamespace(message_id=len(self.sent))


@pytest.fixture
def notification_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    engine = create_database_engine(tmp_path / "notification-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(events, "SessionLocal", factory)
    monkeypatch.setattr(
        __import__("app.notify.telegram_notifications", fromlist=["SessionLocal"]),
        "SessionLocal",
        factory,
    )
    yield factory
    engine.dispose()


def test_quiet_hours_handle_overnight_window() -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Asia/Kathmandu")
    assert is_quiet_time(
        datetime(2026, 1, 1, 23, 30, tzinfo=zone), "23:00", "06:00"
    )
    assert is_quiet_time(
        datetime(2026, 1, 1, 5, 59, tzinfo=zone), "23:00", "06:00"
    )
    assert not is_quiet_time(
        datetime(2026, 1, 1, 6, 0, tzinfo=zone), "23:00", "06:00"
    )
    assert not is_quiet_time(
        datetime(2026, 1, 1, 12, 0, tzinfo=zone), "23:00", "06:00"
    )


def test_quiet_end_delay_targets_the_correct_local_morning() -> None:
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Asia/Kathmandu")
    now = datetime(2026, 1, 1, 18, 0, tzinfo=timezone.utc)  # 23:45 local
    delay = seconds_until_quiet_end(now, zone, "23:00", "06:00")
    assert delay == 6 * 60 * 60 + 15 * 60


def test_low_priority_notification_is_stored_without_sending(
    notification_database: sessionmaker[Session],
) -> None:
    bot = RecordingBot()
    service = TelegramNotifications(lambda: bot, "123", None)

    result = asyncio.run(events.notify("test", "Title", "Body", "low", service))

    assert result["status"] == "stored"
    assert bot.sent == []
    with notification_database() as session:
        stored = session.scalar(select(Notification))
        assert stored is not None
        assert stored.status == "stored"
        assert stored.priority == "low"


def test_high_priority_sends_during_quiet_hours_with_sound(
    notification_database: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot = RecordingBot()
    service = TelegramNotifications(lambda: bot, "123", None)
    monkeypatch.setattr(service, "_is_quiet_now", lambda: True)

    result = asyncio.run(events.notify("outage", "Site down", "The site is offline.", "high", service))

    assert result["status"] == "sent"
    assert bot.sent[0]["disable_notification"] is False
    with notification_database() as session:
        stored = session.scalar(select(Notification))
        assert stored is not None and stored.status == "sent"
        assert stored.sent_at is not None


def test_normal_notification_is_queued_during_quiet_hours(
    notification_database: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot = RecordingBot()
    service = TelegramNotifications(lambda: bot, "123", None)
    monkeypatch.setattr(service, "_is_quiet_now", lambda: True)

    async def run() -> str:
        result = await events.notify("update", "News", "New items are ready.", "normal", service)
        task = service._quiet_flush_task
        if task is not None:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        return str(result["status"])

    assert asyncio.run(run()) == "queued"
    assert bot.sent == []
    with notification_database() as session:
        stored = session.scalar(select(Notification))
        assert stored is not None and stored.status == "queued"


def test_approval_request_includes_inline_approve_and_reject_buttons() -> None:
    bot = RecordingBot()
    service = TelegramNotifications(lambda: bot, "123", None)

    asyncio.run(
        service.send_approval_request(
            51,
            "delete_file",
            {"path": "report.txt"},
        )
    )

    assert len(bot.sent) == 1
    keyboard = bot.sent[0]["reply_markup"].inline_keyboard
    assert [button.text for button in keyboard[0]] == ["Approve", "Reject"]
    assert [button.callback_data for button in keyboard[0]] == [
        "approve:51",
        "reject:51",
    ]
    assert "report.txt" in bot.sent[0]["text"]


def test_approval_callback_calls_registry_and_edits_message() -> None:
    class FakeRegistry:
        async def approve(self, approval_id: int, actor: str) -> dict[str, object]:
            assert (approval_id, actor) == (8, "telegram_owner")
            return {"ok": True}

        def reject(self, approval_id: int, actor: str) -> dict[str, object]:
            return {"ok": False, "status": "failed"}

    query = SimpleNamespace(
        data="approve:8",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    update = SimpleNamespace(callback_query=query)
    service = TelegramNotifications(lambda: None, "123", FakeRegistry())  # type: ignore[arg-type]

    asyncio.run(service.approval_callback(update, SimpleNamespace()))

    query.answer.assert_awaited_once()
    query.edit_message_text.assert_awaited_once_with(
        text="Approval #8 completed.", reply_markup=None
    )
