import time
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.db import SessionLocal, engine
from app.models import Task


def status_text(process_started_at: float) -> str:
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
    uptime_seconds = max(0, int(time.monotonic() - process_started_at))
    hours, remainder = divmod(uptime_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return (
        "JARVIS status\n"
        f"Uptime: {hours}h {minutes}m {seconds}s\n"
        f"Database: {'ok' if database_ok else 'unavailable'}\n"
        f"LLM: {'configured' if llm_ready else 'not configured'}\n"
        f"Next scheduled jobs:\n{next_jobs_text}"
    )
