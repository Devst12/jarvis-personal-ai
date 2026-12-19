import logging
import time
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from telegram import Bot, Message, Update
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CommandHandler,
    ContextTypes,
    TypeHandler,
)

from app.config import settings
from app.db import SessionLocal, engine
from app.models import Task

logger = logging.getLogger(__name__)
_PROCESS_STARTED_AT = time.monotonic()
MESSAGE_LIMIT = 4000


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
    ) -> None:
        self._token = token.strip() if token else ""
        self._allowed_chat_id = allowed_chat_id.strip() if allowed_chat_id else ""
        self._application: Application[Any, Any, Any, Any, Any, Any] | None = None
        self._initialized = False
        self._application_started = False
        self._polling_started = False
        self._first_start_claimed = False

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
            "Commands:\n/start — start JARVIS\n/help — show commands\n/status — check service status",
        )

    async def _status_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        await send_message(context.bot, chat.id, self._status_text())

    def _status_text(self) -> str:
        database_ok = False
        try:
            with engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
            database_ok = True
        except Exception:
            database_ok = False

        llm_ready = bool(settings.llm_base_url and settings.llm_api_key)
        try:
            with SessionLocal() as session:
                tasks: Sequence[Task] = session.scalars(
                    select(Task)
                    .where(Task.enabled.is_(True), Task.next_run_at.is_not(None))
                    .order_by(Task.next_run_at.asc())
                    .limit(5)
                ).all()
        except SQLAlchemyError:
            tasks = []
        next_jobs = [
            f"{task.name}: {task.next_run_at.isoformat()}"
            for task in tasks
            if task.next_run_at is not None
        ]
        next_jobs_text = "\n".join(next_jobs) if next_jobs else "None scheduled"
        uptime_seconds = max(0, int(time.monotonic() - _PROCESS_STARTED_AT))
        hours, remainder = divmod(uptime_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return (
            "JARVIS status\n"
            f"Uptime: {hours}h {minutes}m {seconds}s\n"
            f"Database: {'ok' if database_ok else 'unavailable'}\n"
            f"LLM: {'configured' if llm_ready else 'not configured'}\n"
            f"Next scheduled jobs:\n{next_jobs_text}"
        )


__all__ = ["TelegramBot", "send_message", "split_message"]
