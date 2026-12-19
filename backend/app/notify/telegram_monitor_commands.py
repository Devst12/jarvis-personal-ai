from typing import Any

from telegram import Update
from telegram.ext import ContextTypes


class TelegramMonitorCommands:
    async def monitor_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        message = update.effective_message
        if chat is None or message is None:
            return
        parts = (message.text or "").split(maxsplit=3)
        if len(parts) >= 2 and parts[1].lower() == "remove":
            if len(parts) != 3 or not parts[2].isdigit():
                await self._send_safe_reply(
                    context.bot, chat.id, "Usage: /monitor remove <id>."
                )
                return
            result = await self._run_tool(
                "remove_monitor", {"monitor_id": int(parts[2])}
            )
            if result and result.get("ok"):
                await self._send_safe_reply(
                    context.bot, chat.id, f"Removed monitor #{parts[2]}."
                )
            else:
                await self._send_safe_reply(
                    context.bot, chat.id, "I could not remove that monitor."
                )
            return
        if len(parts) < 4 or parts[1].lower() != "add":
            await self._send_safe_reply(
                context.bot,
                chat.id,
                "Usage: /monitor add <website_up|rss_keyword|page_change|github_release|github_activity> <URL, keywords, or owner/repo>, or /monitor remove <id>.",
            )
            return
        monitor_type = parts[2].lower()
        target = parts[3].strip()
        arguments: dict[str, Any] = {
            "monitor_type": monitor_type,
            "target": target,
        }
        if monitor_type == "rss_keyword":
            arguments["keywords"] = [
                item.strip() for item in target.split(",") if item.strip()
            ]
        result = await self._run_tool("add_monitor", arguments)
        data = result.get("data") if result and result.get("ok") else None
        if not isinstance(data, dict):
            await self._send_safe_reply(
                context.bot,
                chat.id,
                "I could not add that monitor. Check its type and target.",
            )
            return
        await self._send_safe_reply(
            context.bot,
            chat.id,
            f"Added monitor #{data['id']} ({monitor_type}); it will be checked on schedule.",
        )

    async def monitors_command(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        result = await self._run_tool("list_monitors", {})
        data = result.get("data") if result and result.get("ok") else None
        if not isinstance(data, list) or not data:
            text = "No monitors are configured."
        else:
            rows = []
            for item in data:
                if not isinstance(item, dict):
                    continue
                state = (item.get("last_state") or {}).get("state", "not checked")
                rows.append(
                    f"#{item['id']} {item['type']} [{state}] {item['target']}"
                )
            text = "\n".join(rows) if rows else "No monitors are configured."
        await self._send_safe_reply(context.bot, chat.id, text)
