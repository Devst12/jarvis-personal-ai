import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from telegram import Bot, Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes
from sqlalchemy import select

from app.agents.reporting import build_daily_briefing
from app.config import settings
from app.db import SessionLocal
from app.models import Conversation, Setting, Task
from app.notify.telegram_monitor_commands import TelegramMonitorCommands
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)
ReplyHandler = Callable[[Bot, int, str], Awaitable[None]]
ChatHandler = Callable[[str, int], Awaitable[dict[str, Any]]]


class TelegramCommands(TelegramMonitorCommands):
    def __init__(
        self,
        send_safe_reply: ReplyHandler,
        send_plain_reply: ReplyHandler,
        chat_handler: ChatHandler | None,
        tool_registry: ToolRegistry | None,
        research_runner: Any | None = None,
    ) -> None:
        self._send_safe_reply = send_safe_reply
        self._send_plain_reply = send_plain_reply
        self._chat_handler = chat_handler
        self._tool_registry = tool_registry
        self._research_runner = research_runner

    async def text_message(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        message = update.effective_message
        if chat is None or message is None or not message.text:
            return
        if self._chat_handler is None:
            await self._send_safe_reply(
                context.bot, chat.id, "Chat is not configured on this JARVIS instance."
            )
            return
        await context.bot.send_chat_action(chat.id, ChatAction.TYPING)
        conversation_id = self._daily_conversation_id()
        try:
            result = await self._chat_handler(message.text, conversation_id)
            reply = str(result.get("reply") or "JARVIS did not return a reply.")
        except Exception as exc:
            logger.warning("Telegram chat request failed (%s)", type(exc).__name__)
            reply = "I could not complete that request right now."
        await self._send_safe_reply(context.bot, chat.id, reply)

    async def brief_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        latest = await self._run_tool("get_briefing", {})
        data = latest.get("data") if latest and latest.get("ok") else None
        if not isinstance(data, dict) or not data.get("telegram_text"):
            result = build_daily_briefing()
            text = result.telegram_text
        else:
            text = str(data["telegram_text"])
        text = _markdown_links_to_plain_urls(text)
        await self._send_plain_reply(context.bot, chat.id, text)

    async def research_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        message = update.effective_message
        if chat is None or message is None:
            return
        if self._research_runner is None:
            await self._send_safe_reply(context.bot, chat.id, "Research is unavailable.")
            return
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await self._send_safe_reply(
                context.bot,
                chat.id,
                "Usage: /research <topic> [--from <previous_report_id>].",
            )
            return
        topic = parts[1].strip()
        previous_report_id = None
        previous_parts = topic.rsplit(maxsplit=2)
        if len(previous_parts) == 3 and previous_parts[-2] == "--from":
            try:
                previous_report_id = int(previous_parts[-1])
            except ValueError:
                await self._send_safe_reply(
                    context.bot, chat.id, "The previous report id must be a number."
                )
                return
            topic = previous_parts[0].strip()
        if not topic or len(topic) > 1000:
            await self._send_safe_reply(context.bot, chat.id, "Please provide a topic under 1,000 characters.")
            return
        try:
            result = self._research_runner.start(
                topic, "normal", previous_report_id
            )
        except LookupError:
            await self._send_safe_reply(
                context.bot, chat.id, "Previous research report was not found."
            )
            return
        except ValueError as exc:
            await self._send_safe_reply(context.bot, chat.id, str(exc))
            return
        await self._send_safe_reply(
            context.bot,
            chat.id,
            f"Started research job #{result['job_id']} ({result['status']}).",
        )

    async def news_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        message = update.effective_message
        if chat is None or message is None:
            return
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2:
            await self._send_safe_reply(
                context.bot,
                chat.id,
                "Usage: /news <category>. Categories: ai_tech, programming_oss, world, cybersecurity, nepal, science_space, business.",
            )
            return
        category = parts[1].strip().lower()
        categories = {
            "ai_tech",
            "programming_oss",
            "world",
            "cybersecurity",
            "nepal",
            "science_space",
            "business",
        }
        if category not in categories:
            await self._send_safe_reply(
                context.bot, chat.id, "That news category is not configured."
            )
            return
        await self._send_safe_reply(
            context.bot, chat.id, self._news_text(category)
        )

    async def remember_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        message = update.effective_message
        if chat is None or message is None:
            return
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await self._send_safe_reply(
                context.bot, chat.id, "Usage: /remember <text to save>."
            )
            return
        content = parts[1].strip()
        result = await self._run_tool(
            "memory_add",
            {
                "kind": "note",
                "title": content[:200],
                "content": content,
                "tags": ["telegram"],
            },
        )
        if result and result.get("ok"):
            await self._send_safe_reply(context.bot, chat.id, "Saved to JARVIS memory.")
        else:
            await self._send_safe_reply(
                context.bot, chat.id, "I could not save that memory."
            )

    async def search_memory_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        message = update.effective_message
        if chat is None or message is None:
            return
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await self._send_safe_reply(
                context.bot, chat.id, "Usage: /search_memory <query>."
            )
            return
        result = await self._run_tool(
            "memory_search",
            {"query": parts[1].strip(), "limit": 5},
        )
        data = result.get("data") if result and result.get("ok") else None
        if not isinstance(data, list) or not data:
            text = "No matching memories found."
        else:
            text = "\n".join(
                f"- {item.get('title', 'Memory')}: {item.get('content', '')}"
                for item in data
                if isinstance(item, dict)
            )
        await self._send_safe_reply(context.bot, chat.id, text)

    async def tasks_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        with SessionLocal() as session:
            tasks = session.scalars(select(Task).order_by(Task.id.asc())).all()
            lines = []
            for task in tasks:
                state = "enabled" if task.enabled else "disabled"
                next_run = (
                    task.next_run_at.isoformat(timespec="minutes")
                    if task.next_run_at is not None
                    else "not scheduled"
                )
                lines.append(
                    f"#{task.id} {task.name} [{state}]\n"
                    f"  {task.kind} | {task.schedule} | next: {next_run}"
                )
        text = "\n".join(lines) if lines else "No scheduled tasks are configured."
        await self._send_safe_reply(context.bot, chat.id, text)

    async def new_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        conversation_id = self._daily_conversation_id(start_new=True)
        await self._send_safe_reply(
            context.bot,
            chat.id,
            f"Started a new conversation for today (conversation {conversation_id}).",
        )

    def _daily_conversation_id(self, start_new: bool = False) -> int:
        day = datetime.now(ZoneInfo(settings.timezone)).date().isoformat()
        key = f"telegram_conversation:{day}"
        with SessionLocal() as session:
            setting = session.get(Setting, key)
            if not start_new and setting is not None:
                try:
                    conversation_id = int(setting.value)
                except ValueError:
                    conversation_id = 0
                if session.get(Conversation, conversation_id) is not None:
                    return conversation_id
            conversation = Conversation()
            session.add(conversation)
            session.flush()
            if setting is None:
                session.add(Setting(key=key, value=str(conversation.id)))
            else:
                setting.value = str(conversation.id)
            session.commit()
            return conversation.id

    async def _run_tool(
        self, name: str, args: dict[str, Any]
    ) -> dict[str, Any] | None:
        if self._tool_registry is None:
            return None
        return await self._tool_registry.run_tool(
            name, args, actor="telegram_owner"
        )

    @staticmethod
    def _news_text(category: str) -> str:
        from app.api.news import list_news

        result = list_news(category=category, q=None, limit=5, offset=0)
        items = result["items"]
        if not items:
            return f"No recent articles in {category.replace('_', ' ')}."
        lines = [f"Latest {category.replace('_', ' ')} articles"]
        for item in items:
            title = str(item.get("title") or "Untitled")
            url = str(item.get("url") or "")
            summary = str(item.get("summary") or "")
            importance = item.get("importance")
            rank = f"Importance {importance}/5 - " if importance else ""
            lines.append(f"- {title} ({url})\n  {rank}{summary}")
        return "\n".join(lines)


def _markdown_links_to_plain_urls(text: str) -> str:
    import re

    return re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 - \2", text)
