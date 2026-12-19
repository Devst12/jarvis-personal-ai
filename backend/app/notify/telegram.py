import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from telegram import Bot, Message, Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.helpers import escape_markdown
from telegram.ext import (Application, ApplicationHandlerStop, CallbackQueryHandler,
                          CommandHandler, ContextTypes, MessageHandler, TypeHandler, filters)

from app.tools.registry import ToolRegistry
from app.notify.events import notify

logger = logging.getLogger(__name__)
_PROCESS_STARTED_AT = time.monotonic()
MESSAGE_LIMIT = 4000
TelegramChatHandler = Callable[[str, int], Awaitable[dict[str, Any]]]


def split_message(text: str, limit: int = MESSAGE_LIMIT) -> list[str]:
    if limit < 1:
        raise ValueError("Message limit must be positive.")
    if not text:
        return []
    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit + 1)
        if split_at <= 0:
            split_at = limit
        else:
            split_at += 1
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:]
    if remaining:
        chunks.append(remaining)
    return chunks


async def send_message(
    bot: Bot,
    chat_id: int,
    text: str,
    parse_mode: str | None = None,
) -> list[Message]:
    messages: list[Message] = []
    for chunk in split_message(text):
        messages.append(
            await bot.send_message(
                chat_id=chat_id,
                text=chunk,
                parse_mode=parse_mode,
            )
        )
    return messages


class TelegramBot:
    def __init__(
        self,
        token: str | None,
        allowed_chat_id: str | None,
        chat_handler: TelegramChatHandler | None = None,
        tool_registry: ToolRegistry | None = None,
        research_runner: Any | None = None,
        project_finder: Callable[[str], Awaitable[dict[str, Any]]] | None = None,
    ) -> None:
        self._token = token.strip() if token else ""
        self._allowed_chat_id = allowed_chat_id.strip() if allowed_chat_id else ""
        self._application: Application[Any, Any, Any, Any, Any, Any] | None = None
        self._initialized = False
        self._application_started = False
        self._polling_started = False
        self._first_start_claimed = False
        self._chat_handler = chat_handler
        self._tool_registry = tool_registry
        self._research_runner = research_runner
        self._project_finder = project_finder
        from app.notify.telegram_notifications import TelegramNotifications

        self._notifications = TelegramNotifications(
            self._get_bot,
            self._allowed_chat_id,
            self._tool_registry,
        )

    async def start(self) -> bool:
        if not self._token:
            logger.info("Telegram bot disabled because no token is configured.")
            return False

        application = self._build_application()
        self._application = application
        try:
            await application.initialize()
            self._initialized = True
            await application.start()
            self._application_started = True
            if application.updater is None:
                raise RuntimeError("Telegram application has no updater.")
            await application.updater.start_polling(drop_pending_updates=True)
            self._polling_started = True
            logger.info("Telegram long polling started.")
            await self._notifications.resume_pending()
            return True
        except Exception as exc:
            logger.warning("Telegram bot failed to start (%s).", type(exc).__name__)
            try:
                await self.stop()
            except Exception as stop_exc:
                logger.warning(
                    "Telegram bot cleanup failed (%s).", type(stop_exc).__name__
                )
            return False

    async def stop(self) -> None:
        application = self._application
        if application is None:
            return
        if self._polling_started and application.updater is not None:
            await application.updater.stop()
            self._polling_started = False
        if self._application_started:
            await application.stop()
            self._application_started = False
        if self._initialized:
            await application.shutdown()
            self._initialized = False
        self._application = None

    def _get_bot(self) -> Bot | None:
        return self._application.bot if self._application is not None else None

    async def dispatch_notification(self, notification_id: int) -> str:
        return await self._notifications.dispatch_notification(notification_id)

    async def send_approval_request(
        self, approval_id: int, tool_name: str, arguments: dict[str, Any]
    ) -> None:
        await self._notifications.send_approval_request(
            approval_id, tool_name, arguments
        )

    async def send_research_completion(self, report_id: int) -> None:
        from app.notify.telegram_research import send_research_completion

        await send_research_completion(self, report_id)

    def _build_application(self) -> Application[Any, Any, Any, Any, Any, Any]:
        application = (
            Application.builder()
            .token(self._token)
            .connection_pool_size(5)
            .pool_timeout(5)
            .connect_timeout(10)
            .read_timeout(15)
            .write_timeout(15)
            .get_updates_connection_pool_size(1)
            .get_updates_pool_timeout(5)
            .get_updates_connect_timeout(10)
            .get_updates_read_timeout(35)
            .get_updates_write_timeout(10)
            .build()
        )
        application.add_handler(TypeHandler(Update, self._gatekeep_update), group=-1)
        application.add_handler(CommandHandler("start", self._start_command))
        application.add_handler(CommandHandler("help", self._help_command))
        application.add_handler(CommandHandler("status", self._status_command))
        from app.notify.telegram_commands import TelegramCommands

        commands = TelegramCommands(
            self._send_safe_reply,
            self._send_plain_reply,
            self._chat_handler,
            self._tool_registry,
            self._research_runner,
            self._project_finder,
        )
        application.add_handler(CommandHandler("brief", commands.brief_command))
        application.add_handler(CommandHandler("research", commands.research_command))
        application.add_handler(CommandHandler("findrepos", commands.findrepos_command))
        application.add_handler(CommandHandler("watch", commands.watch_command))
        application.add_handler(CommandHandler("unwatch", commands.unwatch_command))
        application.add_handler(CommandHandler("news", commands.news_command))
        application.add_handler(CommandHandler("remember", commands.remember_command))
        application.add_handler(
            CommandHandler("search_memory", commands.search_memory_command)
        )
        application.add_handler(CommandHandler("tasks", commands.tasks_command))
        application.add_handler(CommandHandler("monitor", commands.monitor_command))
        application.add_handler(CommandHandler("monitors", commands.monitors_command))
        application.add_handler(CommandHandler("new", commands.new_command))
        application.add_handler(
            CallbackQueryHandler(self._notifications.approval_callback)
        )
        application.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, commands.text_message)
        )
        return application

    async def _gatekeep_update(
        self, update: Update, _context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        chat_id = str(chat.id)
        if self._allowed_chat_id:
            if chat_id != self._allowed_chat_id:
                logger.info("Ignored Telegram update from unauthorized chat id=%s", chat_id)
                raise ApplicationHandlerStop
            return
        if self._first_start_claimed or not self._is_start_command(update):
            logger.info("Ignored Telegram update before owner chat id was configured.")
            raise ApplicationHandlerStop

    @staticmethod
    def _is_start_command(update: Update) -> bool:
        message = update.effective_message
        return bool(
            message
            and message.text
            and message.text.split(maxsplit=1)[0].split("@", maxsplit=1)[0] == "/start"
        )

    async def _start_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        if not self._allowed_chat_id:
            if self._first_start_claimed:
                return
            self._first_start_claimed = True
            logger.info("Telegram owner enrollment requested for chat id=%s", chat.id)
            await send_message(
                context.bot,
                chat.id,
                f"Your Telegram chat id is {chat.id}. Add it to TELEGRAM_ALLOWED_CHAT_ID in .env, then restart JARVIS.",
            )
            return
        await send_message(
            context.bot,
            chat.id,
            "JARVIS is online. Use /help to see the available commands.",
        )

    async def _help_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        await send_message(
            context.bot,
            chat.id,
            "Commands:\n/start ? start JARVIS\n/help ? show commands\n/status ? check service status\n"
            "/brief ? latest briefing\n/news <category> ? recent feed items\n"
            "/research <topic> [--from <report_id>] ? sourced research\n"
            "/findrepos <goal> ? discover open-source projects\n"
            "/watch <owner/repo> [--major-only] ? follow releases and activity\n"
            "/unwatch <owner/repo> ? stop following a repository\n"
            "/tasks ? scheduled tasks\n/monitor add <type> <target> ? add a monitor\n"
            "/monitors ? list monitors\n/monitor remove <id> ? remove a monitor\n"
            "/remember <text> ? save a note\n/search_memory <query> ? search memory\n/new ? new conversation",
        )

    async def _send_safe_reply(self, bot: Bot, chat_id: int, text: str) -> None:
        for chunk in split_message(text, limit=1900):
            try:
                await bot.send_message(
                    chat_id=chat_id,
                    text=escape_markdown(chunk, version=2),
                    parse_mode=ParseMode.MARKDOWN_V2,
                )
            except TelegramError:
                await bot.send_message(chat_id=chat_id, text=chunk)

    async def _send_plain_reply(self, bot: Bot, chat_id: int, text: str) -> None:
        await send_message(bot, chat_id, text)

    async def _status_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        from app.notify.telegram_status import status_text

        await send_message(context.bot, chat.id, status_text(_PROCESS_STARTED_AT))



__all__ = ["TelegramBot", "send_message", "split_message", "notify"]
