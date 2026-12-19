import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram.ext import ApplicationHandlerStop

from app.config import settings
from app.db import create_database_engine, init_db
from app.notify import telegram_status
from app.notify.telegram import TelegramBot, send_message, split_message


def _update(chat_id: int, text: str = "/start") -> SimpleNamespace:
    chat = SimpleNamespace(id=chat_id)
    message = SimpleNamespace(text=text)
    return SimpleNamespace(effective_chat=chat, effective_message=message)


def test_split_message_preserves_text_and_respects_limit() -> None:
    text = ("line text\n" * 600) + "x" * 5000
    chunks = split_message(text, limit=4000)

    assert len(chunks) > 1
    assert max(map(len, chunks)) <= 4000
    assert "".join(chunks) == text


def test_send_message_sends_each_chunk() -> None:
    bot = SimpleNamespace(send_message=AsyncMock())
    bot.send_message.return_value = SimpleNamespace(message_id=1)
    text = "A" * 8500

    sent = asyncio.run(send_message(bot, 123, text))

    assert len(sent) == 3
    assert [call.kwargs["chat_id"] for call in bot.send_message.await_args_list] == [123] * 3
    assert [len(call.kwargs["text"]) for call in bot.send_message.await_args_list] == [4000, 4000, 500]


def test_empty_token_keeps_telegram_disabled() -> None:
    bot = TelegramBot(token=None, allowed_chat_id=None)

    assert asyncio.run(bot.start()) is False
    assert bot._application is None


def test_first_start_reports_chat_id_once_when_owner_is_not_set() -> None:
    bot = TelegramBot(token=None, allowed_chat_id=None)
    update = _update(87654321)
    context = SimpleNamespace(bot=SimpleNamespace(send_message=AsyncMock()))

    async def run() -> None:
        await bot._gatekeep_update(update, context)
        await bot._start_command(update, context)
        with pytest.raises(ApplicationHandlerStop):
            await bot._gatekeep_update(update, context)
        await bot._start_command(update, context)

    asyncio.run(run())

    context.bot.send_message.assert_awaited_once()
    assert "87654321" in context.bot.send_message.await_args.kwargs["text"]


def test_non_owner_updates_are_stopped_without_a_reply() -> None:
    bot = TelegramBot(token="test-token", allowed_chat_id="123")

    with pytest.raises(ApplicationHandlerStop):
        asyncio.run(bot._gatekeep_update(_update(456, "/status"), SimpleNamespace()))

def test_builder_registers_polling_handlers_without_starting_network() -> None:
    bot = TelegramBot(token="test-token", allowed_chat_id="123")

    application = bot._build_application()

    assert application.updater is not None
    assert -1 in application.handlers
    assert 0 in application.handlers


def test_status_includes_uptime_database_llm_and_next_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.orm import Session, sessionmaker

    engine = create_database_engine(tmp_path / "telegram-status-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(telegram_status, "engine", engine)
    monkeypatch.setattr(telegram_status, "SessionLocal", factory)
    monkeypatch.setattr(settings, "llm_base_url", None)
    monkeypatch.setattr(settings, "llm_api_key", None)
    try:
        status_text = telegram_status.status_text(0)
    finally:
        engine.dispose()

    assert "Uptime:" in status_text
    assert "Database: ok" in status_text
    assert "LLM: not configured" in status_text
    assert "Next scheduled jobs:" in status_text


def test_builder_registers_monitor_commands() -> None:
    from telegram.ext import CommandHandler

    application = TelegramBot(token="test-token", allowed_chat_id="123")._build_application()
    command_names = {
        command
        for handler in application.handlers[0]
        if isinstance(handler, CommandHandler)
        for command in handler.commands
    }

    assert {"monitor", "monitors"} <= command_names


def test_builder_registers_github_watch_commands() -> None:
    from telegram.ext import CommandHandler

    application = TelegramBot(token="test-token", allowed_chat_id="123")._build_application()
    command_names = {
        command
        for handler in application.handlers[0]
        if isinstance(handler, CommandHandler)
        for command in handler.commands
    }

    assert {"watch", "unwatch"} <= command_names
