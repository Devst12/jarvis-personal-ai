import logging
from pathlib import Path
from typing import Any

from telegram.error import TelegramError

from app.config import settings
from app.db import SessionLocal
from app.models import Report
from app.notify.events import notify

logger = logging.getLogger(__name__)


async def send_research_completion(service: Any, report_id: int) -> None:
    with SessionLocal() as session:
        report = session.get(Report, report_id)
        if report is None or report.kind != "research":
            return
        meta = dict(report.meta or {})
        title = report.title
        summary_parts = meta.get("summary", [])
        summary = "\n".join(
            f"- {part}" for part in summary_parts if isinstance(part, str)
        )
        relative_file = meta.get("file")
    chat_id = str(getattr(service, "_allowed_chat_id", ""))
    if not chat_id:
        return
    body = f"Research report #{report_id} is ready.\n{summary}"
    if relative_file:
        body += f"\nReport file: {relative_file}"
    notification = await notify(
        "research_complete", title, body, "normal", service=service
    )
    if notification["status"] != "sent":
        return
    get_bot = getattr(service, "_get_bot", None)
    bot = get_bot() if callable(get_bot) else None
    if bot is None or not isinstance(relative_file, str):
        return
    report_root = (settings.data_dir / "reports").resolve()
    report_file = (settings.data_dir.parent / relative_file).resolve()
    if not report_file.is_relative_to(report_root) or not report_file.is_file():
        logger.warning("Research report file is unavailable: report_id=%d", report_id)
        return
    try:
        with report_file.open("rb") as document:
            await bot.send_document(
                chat_id=int(chat_id),
                document=document,
                filename=Path(relative_file).name,
            )
    except TelegramError as exc:
        logger.warning("Research report delivery failed (%s).", type(exc).__name__)
