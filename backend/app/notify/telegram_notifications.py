import asyncio
import json
import logging
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from telegram import (
    Bot,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.ext import ContextTypes
from telegram.error import TelegramError

from app.config import settings
from app.db import SessionLocal
from app.models import Notification
from app.notify.notification_policy import is_quiet_time, seconds_until_quiet_end
from app.notify.telegram import split_message
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)
BotProvider = Callable[[], Bot | None]


class TelegramNotifications:
    def __init__(
        self,
        bot_provider: BotProvider,
        allowed_chat_id: str,
        tool_registry: ToolRegistry | None,
    ) -> None:
        self._bot_provider = bot_provider
        self._allowed_chat_id = allowed_chat_id
        self._tool_registry = tool_registry
        self._quiet_flush_task: asyncio.Task[None] | None = None

    async def dispatch_notification(self, notification_id: int) -> str:
        with SessionLocal() as session:
            notification = session.get(Notification, notification_id)
            if notification is None:
                return "not_found"
            event = {
                "priority": notification.priority,
                "title": notification.title,
                "body": notification.body,
                "status": notification.status,
            }
        if event["priority"] == "low":
            self._set_status(notification_id, "stored")
            return "stored"
        bot = self._bot_provider()
        if bot is None or not self._allowed_chat_id:
            self._set_status(notification_id, "pending")
            return "pending"
        if self._is_quiet_now() and event["priority"] != "high":
            self._set_status(notification_id, "queued")
            self._schedule_quiet_flush()
            return "queued"
        try:
            await self._send_notification(bot, event)
        except (TelegramError, ValueError) as exc:
            logger.warning("Telegram notification failed (%s).", type(exc).__name__)
            self._set_status(notification_id, "pending")
            return "pending"
        self._set_status(notification_id, "sent", datetime.now(timezone.utc))
        return "sent"

    async def send_approval_request(
        self,
        approval_id: int,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> None:
        bot = self._bot_provider()
        if bot is None or not self._allowed_chat_id:
            logger.info("Telegram approval notification is unavailable.")
            return
        text = (
            f"Approval request #{approval_id}\nTool: {tool_name}\n"
            f"Arguments:\n{json.dumps(arguments, ensure_ascii=False, default=str)}\n"
            "This request expires after 24 hours."
        )
        keyboard = InlineKeyboardMarkup(
            [[
                InlineKeyboardButton(
                    "Approve", callback_data=f"approve:{approval_id}"
                ),
                InlineKeyboardButton(
                    "Reject", callback_data=f"reject:{approval_id}"
                ),
            ]]
        )
        chunks = split_message(text)
        try:
            for index, chunk in enumerate(chunks):
                await bot.send_message(
                    chat_id=int(self._allowed_chat_id),
                    text=chunk,
                    reply_markup=keyboard if index == len(chunks) - 1 else None,
                    disable_notification=False,
                )
        except (TelegramError, ValueError) as exc:
            logger.warning(
                "Telegram approval notification failed (%s).", type(exc).__name__
            )

    async def approval_callback(
        self, update: Update, _context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        query = update.callback_query
        if query is None or not query.data:
            return
        await query.answer()
        try:
            action, raw_id = query.data.split(":", maxsplit=1)
            approval_id = int(raw_id)
        except ValueError:
            await query.edit_message_text("This approval action is invalid.")
            return
        if self._tool_registry is None:
            await query.edit_message_text("Approval handling is unavailable.")
            return
        if action == "approve":
            result = await self._tool_registry.approve(
                approval_id, actor="telegram_owner"
            )
            if result.get("ok"):
                text = f"Approval #{approval_id} completed."
            else:
                text = f"Approval #{approval_id}: {result.get('error') or result.get('status')}."
        elif action == "reject":
            result = self._tool_registry.reject(
                approval_id, actor="telegram_owner"
            )
            if result.get("ok"):
                text = f"Approval #{approval_id} rejected."
            else:
                text = f"Approval #{approval_id}: {result.get('error') or result.get('status')}."
        else:
            text = "This approval action is invalid."
        await query.edit_message_text(text=text, reply_markup=None)

    async def resume_pending(self) -> None:
        with SessionLocal() as session:
            pending_ids = list(
                session.scalars(
                    select(Notification.id)
                    .where(Notification.status.in_(["pending", "queued"]))
                    .where(Notification.priority != "low")
                    .order_by(Notification.id.asc())
                ).all()
            )
        if not pending_ids:
            return
        for notification_id in pending_ids:
            await self.dispatch_notification(notification_id)

    async def _send_notification(
        self, bot: Bot, event: dict[str, str]
    ) -> None:
        text = f"{event['title']}\n{event['body']}"
        disable_notification = event["priority"] != "high"
        for chunk in split_message(text):
            await bot.send_message(
                chat_id=int(self._allowed_chat_id),
                text=chunk,
                disable_notification=disable_notification,
            )

    def _is_quiet_now(self) -> bool:
        local_now = datetime.now(ZoneInfo(settings.timezone))
        return is_quiet_time(
            local_now,
            settings.quiet_hours_start,
            settings.quiet_hours_end,
        )

    def _schedule_quiet_flush(self) -> None:
        if self._quiet_flush_task is not None and not self._quiet_flush_task.done():
            return
        self._quiet_flush_task = asyncio.create_task(self._wait_until_quiet_end())

    async def _wait_until_quiet_end(self) -> None:
        zone = ZoneInfo(settings.timezone)
        delay = seconds_until_quiet_end(
            datetime.now(timezone.utc),
            zone,
            settings.quiet_hours_start,
            settings.quiet_hours_end,
        )
        await asyncio.sleep(delay + 0.25)
        await self.resume_pending()

    @staticmethod
    def _set_status(
        notification_id: int,
        status: str,
        sent_at: datetime | None = None,
    ) -> None:
        with SessionLocal() as session:
            notification = session.get(Notification, notification_id)
            if notification is None:
                return
            notification.status = status
            if sent_at is not None:
                notification.sent_at = sent_at
            session.commit()


__all__ = ["TelegramNotifications"]
