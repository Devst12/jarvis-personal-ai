import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.agents.developer import POPULARITY_NOTICE
from app.notify.telegram_commands import TelegramCommands


def test_findrepos_command_formats_ranked_results_as_table() -> None:
    sent = AsyncMock()

    async def finder(goal: str) -> dict[str, object]:
        assert goal == "find agent frameworks"
        return {
            "items": [
                {
                    "rank": 1,
                    "name": "owner/agent",
                    "purpose": "Build agents",
                    "stars": 1250,
                    "last_push": "2026-12-10",
                    "license": "MIT",
                    "score": 87,
                    "verdict": ["Strong fit.", "Active development.", "Check compatibility."],
                    "url": "https://github.com/owner/agent",
                }
            ],
            "notice": POPULARITY_NOTICE,
        }

    commands = TelegramCommands(
        AsyncMock(), sent, None, None, project_finder=finder
    )
    bot = SimpleNamespace(send_chat_action=AsyncMock())
    update = SimpleNamespace(
        effective_chat=SimpleNamespace(id=123),
        effective_message=SimpleNamespace(text="/findrepos find agent frameworks"),
    )

    asyncio.run(commands.findrepos_command(update, SimpleNamespace(bot=bot)))

    response = sent.await_args.args[2]
    assert "| # | Project | Purpose | Stars | Last push | License | Score | Verdict | Link |" in response
    assert "owner/agent" in response
    assert "87" in response
    assert "Strong fit. / Active development. / Check compatibility." in response
    assert POPULARITY_NOTICE in response
    bot.send_chat_action.assert_awaited_once_with(123, "typing")


def test_findrepos_command_shows_usage_without_goal() -> None:
    sent = AsyncMock()
    commands = TelegramCommands(AsyncMock(), sent, None, None)
    update = SimpleNamespace(
        effective_chat=SimpleNamespace(id=123),
        effective_message=SimpleNamespace(text="/findrepos"),
    )

    asyncio.run(commands.findrepos_command(update, SimpleNamespace(bot=object())))

    assert "Usage: /findrepos" in sent.await_args.args[2]


def test_watch_command_creates_release_and_activity_monitors() -> None:
    safe_reply = AsyncMock()
    registry = AsyncMock()
    registry.run_tool.side_effect = [
        {"ok": True, "data": []},
        {"ok": True, "data": {"id": 1}},
        {"ok": True, "data": {"id": 2}},
    ]
    commands = TelegramCommands(safe_reply, AsyncMock(), None, registry)
    update = SimpleNamespace(
        effective_chat=SimpleNamespace(id=123),
        effective_message=SimpleNamespace(text="/watch owner/project --major-only"),
    )

    asyncio.run(commands.watch_command(update, SimpleNamespace(bot=object())))

    calls = registry.run_tool.await_args_list
    assert calls[1].args[0] == "add_monitor"
    assert calls[1].args[1]["monitor_type"] == "github_release"
    assert calls[1].args[1]["major_only"] is True
    assert calls[2].args[1]["monitor_type"] == "github_activity"
    assert "Watching owner/project" in safe_reply.await_args.args[2]


def test_unwatch_command_removes_matching_github_monitors() -> None:
    safe_reply = AsyncMock()
    registry = AsyncMock()
    registry.run_tool.side_effect = [
        {
            "ok": True,
            "data": [
                {"id": 3, "type": "github_release", "target": "owner/project"},
                {"id": 4, "type": "github_activity", "target": "OWNER/PROJECT"},
                {"id": 5, "type": "website_up", "target": "owner/project"},
            ],
        },
        {"ok": True},
        {"ok": True},
    ]
    commands = TelegramCommands(safe_reply, AsyncMock(), None, registry)
    update = SimpleNamespace(
        effective_chat=SimpleNamespace(id=123),
        effective_message=SimpleNamespace(text="/unwatch owner/project"),
    )

    asyncio.run(commands.unwatch_command(update, SimpleNamespace(bot=object())))

    removed_ids = [call.args[1]["monitor_id"] for call in registry.run_tool.await_args_list[1:]]
    assert removed_ids == [3, 4]
    assert "Stopped watching owner/project" in safe_reply.await_args.args[2]
