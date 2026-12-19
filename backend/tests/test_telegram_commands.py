import asyncio
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agents import reporting
from app.api import news as news_api
from app.db import create_database_engine, init_db
from app.memory import store as memory_store
from app.models import Article, Conversation, MemoryItem, Monitor, Report, Setting, Task
from app.notify import telegram_commands as telegram_commands_module
from app.notify.telegram_commands import TelegramCommands
from app.tools import builtin, monitor_tools, registry as registry_module
from app.tools.registry import create_default_registry


@pytest.fixture
def telegram_command_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    engine = create_database_engine(tmp_path / "telegram-command-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    for module in (
        telegram_commands_module,
        reporting,
        news_api,
        builtin,
        monitor_tools,
        memory_store,
        registry_module,
    ):
        monkeypatch.setattr(module, "SessionLocal", factory)
    yield factory
    engine.dispose()


def _update(text: str) -> SimpleNamespace:
    return SimpleNamespace(
        effective_chat=SimpleNamespace(id=123),
        effective_message=SimpleNamespace(text=text),
    )


def _commands(
    *,
    chat_handler: Any = None,
    registry: Any = None,
    research_runner: Any = None,
) -> tuple[TelegramCommands, AsyncMock, AsyncMock]:
    safe_reply = AsyncMock()
    plain_reply = AsyncMock()
    return (
        TelegramCommands(
            safe_reply, plain_reply, chat_handler, registry, research_runner
        ),
        safe_reply,
        plain_reply,
    )


def test_research_command_starts_and_replies_with_job_id() -> None:
    class Runner:
        def __init__(self) -> None:
            self.arguments: tuple[str, str, int | None] | None = None

        def start(
            self, topic: str, depth: str, previous_report_id: int | None = None
        ) -> dict[str, int | str]:
            self.arguments = (topic, depth, previous_report_id)
            return {"job_id": 12, "status": "running"}

    runner = Runner()
    commands, safe_reply, _ = _commands(research_runner=runner)
    context = SimpleNamespace(bot=object())
    asyncio.run(commands.research_command(_update("/research new agents --from 4"), context))

    assert runner.arguments == ("new agents", "normal", 4)
    safe_reply.assert_awaited_once()
    assert "#12" in safe_reply.await_args.args[2]


def test_non_command_chat_uses_one_persistent_daily_conversation(
    telegram_command_database: sessionmaker[Session],
) -> None:
    seen: list[tuple[str, int]] = []

    async def chat_handler(message: str, conversation_id: int) -> dict[str, Any]:
        seen.append((message, conversation_id))
        return {"reply": "Hello from JARVIS."}

    commands, safe_reply, _ = _commands(chat_handler=chat_handler)
    context = SimpleNamespace(bot=SimpleNamespace(send_chat_action=AsyncMock()))

    async def run() -> None:
        await commands.text_message(_update("Hello"), context)
        await commands.text_message(_update("What did I just say?"), context)

    asyncio.run(run())

    assert seen[0][0] == "Hello"
    assert seen[0][1] == seen[1][1]
    assert context.bot.send_chat_action.await_count == 2
    assert safe_reply.await_count == 2
    with telegram_command_database() as session:
        assert session.get(Conversation, seen[0][1]) is not None
        settings_rows = session.scalars(
            select(Setting).where(Setting.key.like("telegram_conversation:%"))
        ).all()
        assert len(settings_rows) == 1


def test_new_command_replaces_today_conversation(
    telegram_command_database: sessionmaker[Session],
) -> None:
    commands, safe_reply, _ = _commands()
    context = SimpleNamespace(bot=object())

    async def run() -> None:
        first = commands._daily_conversation_id()
        await commands.new_command(_update("/new"), context)
        second = commands._daily_conversation_id()
        assert first != second

    asyncio.run(run())

    safe_reply.assert_awaited_once()
    with telegram_command_database() as session:
        settings_rows = session.scalars(
            select(Setting).where(Setting.key.like("telegram_conversation:%"))
        ).all()
        assert len(settings_rows) == 1
        assert int(settings_rows[0].value) != 0


def test_remember_and_search_commands_use_registered_memory_tools(
    telegram_command_database: sessionmaker[Session],
) -> None:
    registry = create_default_registry()
    commands, safe_reply, _ = _commands(registry=registry)
    context = SimpleNamespace(bot=object())

    async def run() -> None:
        await commands.remember_command(
            _update("/remember I prefer Next.js for dashboards."),
            context,
        )
        await commands.search_memory_command(
            _update("/search_memory Next.js dashboards"),
            context,
        )

    asyncio.run(run())

    with telegram_command_database() as session:
        memories = session.scalars(select(MemoryItem)).all()
        assert len(memories) == 1
        assert memories[0].content == "I prefer Next.js for dashboards."
    assert safe_reply.await_count == 2
    assert "Saved to JARVIS memory" in safe_reply.await_args_list[0].args[2]
    assert "Next.js" in safe_reply.await_args_list[1].args[2]

def test_brief_news_and_tasks_commands(
    telegram_command_database: sessionmaker[Session],
) -> None:
    now = datetime.now(timezone.utc)
    with telegram_command_database() as session:
        session.add(
            Task(
                name="Daily briefing",
                kind="daily_briefing",
                schedule="cron: 0 7 * * *",
                enabled=True,
                params={},
            )
        )
        session.add(
            Report(
                title="Daily briefing",
                kind="daily_briefing",
                body_markdown="# Daily briefing",
                created_at=now,
                meta={
                    "telegram_text": "[News story](https://news.test/story)",
                    "stats": {},
                },
            )
        )
        session.add(
            Article(
                title="AI development update",
                url="https://news.test/ai-update",
                source="AI News",
                category="ai_tech",
                summary="An AI development update.",
                published_at=now,
                fetched_at=now,
                meta={},
            )
        )
        session.commit()

    commands, safe_reply, plain_reply = _commands(
        registry=create_default_registry()
    )
    context = SimpleNamespace(bot=object())

    async def run() -> None:
        await commands.brief_command(_update("/brief"), context)
        await commands.news_command(_update("/news ai_tech"), context)
        await commands.tasks_command(_update("/tasks"), context)

    asyncio.run(run())

    plain_reply.assert_awaited_once()
    assert "News story - https://news.test/story" in plain_reply.await_args.args[2]
    assert safe_reply.await_count == 2
    assert "AI development update" in safe_reply.await_args_list[0].args[2]
    assert "Daily briefing" in safe_reply.await_args_list[1].args[2]


def test_monitor_commands_use_registered_monitor_tools(
    telegram_command_database: sessionmaker[Session],
) -> None:
    commands, safe_reply, _ = _commands(registry=create_default_registry())
    context = SimpleNamespace(bot=object())

    async def run() -> None:
        await commands.monitor_command(
            _update("/monitor add website_up https://example.test"), context
        )
        await commands.monitors_command(_update("/monitors"), context)
        await commands.monitor_command(_update("/monitor remove 1"), context)

    asyncio.run(run())

    assert safe_reply.await_count == 3
    assert "Added monitor #1" in safe_reply.await_args_list[0].args[2]
    assert "website_up" in safe_reply.await_args_list[1].args[2]
    assert "Removed monitor #1" in safe_reply.await_args_list[2].args[2]
    with telegram_command_database() as session:
        assert session.scalar(select(Monitor)) is None
