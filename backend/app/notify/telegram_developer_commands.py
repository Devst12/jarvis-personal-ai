import logging
from collections.abc import Awaitable, Callable
from typing import Any

from telegram import Bot, Update
from telegram.ext import ContextTypes

from app.notify.telegram import split_message

logger = logging.getLogger(__name__)
ProjectFinder = Callable[[str], Awaitable[dict[str, Any]]]
DeveloperReplyHandler = Callable[[Bot, int, str], Awaitable[None]]


def _cell(value: object) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()


def format_project_shortlist(result: dict[str, Any]) -> str:
    projects = result.get("items")
    if not isinstance(projects, list) or not projects:
        return str(result.get("message") or "No matching projects were found.")
    lines = [
        "| # | Project | Purpose | Stars | Last push | License | Score | Verdict | Link |",
        "| --- | --- | --- | ---: | --- | --- | ---: | --- | --- |",
    ]
    for project in projects:
        if not isinstance(project, dict):
            continue
        verdict = " / ".join(
            str(line) for line in project.get("verdict", []) if isinstance(line, str)
        )
        cells = [
            project.get("rank"),
            project.get("name"),
            project.get("purpose"),
            project.get("stars"),
            project.get("last_push"),
            project.get("license"),
            project.get("score"),
            verdict,
            project.get("url"),
        ]
        lines.append("| " + " | ".join(_cell(value) for value in cells) + " |")
    notice = str(result.get("notice") or "")
    return "\n".join(lines + (["", notice] if notice else []))


class TelegramDeveloperCommands:
    _project_finder: ProjectFinder | None
    _send_plain_reply: DeveloperReplyHandler
    _send_safe_reply: DeveloperReplyHandler

    async def findrepos_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        message = update.effective_message
        if chat is None or message is None:
            return
        goal = (message.text or "").split(maxsplit=1)
        if len(goal) < 2 or not goal[1].strip():
            await self._send_plain_reply(
                context.bot, chat.id, "Usage: /findrepos <what you want to build or evaluate>."
            )
            return
        if self._project_finder is None:
            await self._send_plain_reply(context.bot, chat.id, "Project discovery is unavailable.")
            return
        await context.bot.send_chat_action(chat.id, "typing")
        try:
            result = await self._project_finder(goal[1].strip())
            await self._send_plain_reply(
                context.bot, chat.id, format_project_shortlist(result)
            )
        except Exception as exc:
            logger.warning("Telegram project search failed (%s).", type(exc).__name__)
            await self._send_plain_reply(
                context.bot,
                chat.id,
                "Project discovery failed. Check that GitHub access and the smart model are configured, then try again.",
            )

    async def watch_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        message = update.effective_message
        if chat is None or message is None:
            return
        parts = (message.text or "").split()
        if len(parts) < 2 or len(parts) > 3:
            await self._send_safe_reply(
                context.bot, chat.id, "Usage: /watch <owner/repository> [--major-only]."
            )
            return
        repository = parts[1].strip()
        major_only = len(parts) == 3 and parts[2] == "--major-only"
        listed = await self._run_tool("list_monitors", {})
        monitors = listed.get("data") if listed and listed.get("ok") else []
        existing = {
            str(item.get("type"))
            for item in monitors
            if isinstance(item, dict)
            and str(item.get("target", "")).casefold() == repository.casefold()
        } if isinstance(monitors, list) else set()
        added: list[str] = []
        for monitor_type in ("github_release", "github_activity"):
            if monitor_type in existing:
                continue
            arguments: dict[str, Any] = {
                "monitor_type": monitor_type,
                "target": repository,
                "check_interval_minutes": 5,
            }
            if monitor_type == "github_release":
                arguments["major_only"] = major_only
            else:
                arguments["threshold"] = 1
            result = await self._run_tool("add_monitor", arguments)
            if result and result.get("ok"):
                added.append(monitor_type)
        if added:
            await self._send_safe_reply(
                context.bot,
                chat.id,
                f"Watching {repository} for releases and repository activity.",
            )
        elif existing:
            await self._send_safe_reply(
                context.bot, chat.id, f"Already watching {repository}."
            )
        else:
            await self._send_safe_reply(
                context.bot,
                chat.id,
                "Could not add that repository watch. Use owner/repository format.",
            )

    async def unwatch_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        message = update.effective_message
        if chat is None or message is None:
            return
        parts = (message.text or "").split()
        if len(parts) != 2:
            await self._send_safe_reply(
                context.bot, chat.id, "Usage: /unwatch <owner/repository>."
            )
            return
        repository = parts[1].strip()
        listed = await self._run_tool("list_monitors", {})
        monitors = listed.get("data") if listed and listed.get("ok") else []
        matches = [
            item for item in monitors
            if isinstance(item, dict)
            and item.get("type") in {"github_release", "github_activity"}
            and str(item.get("target", "")).casefold() == repository.casefold()
        ] if isinstance(monitors, list) else []
        removed = 0
        for item in matches:
            result = await self._run_tool(
                "remove_monitor", {"monitor_id": int(item["id"])}
            )
            removed += int(bool(result and result.get("ok")))
        text = f"Stopped watching {repository}." if removed else f"No GitHub watch found for {repository}."
        await self._send_safe_reply(context.bot, chat.id, text)

    async def _run_tool(
        self, name: str, args: dict[str, Any]
    ) -> dict[str, Any] | None:
        registry = getattr(self, "_tool_registry", None)
        if registry is None:
            return None
        return await registry.run_tool(name, args, actor="telegram_owner")
