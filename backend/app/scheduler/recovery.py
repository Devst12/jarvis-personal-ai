from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update

from app.db import SessionLocal
from app.config import settings
from app.models import Task, TaskRun
from app.scheduler.schedules import parse_schedule
from app.scheduler.tasks import run_task

logger = logging.getLogger(__name__)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _missed_tasks(now: datetime) -> list[tuple[int, str]]:
    with SessionLocal() as session:
        tasks = session.scalars(
            select(Task).where(
                Task.enabled.is_(True),
                Task.catch_up.is_(True),
                Task.schedule.is_not(None),
                Task.next_run_at.is_not(None),
            )
        ).all()
        missed: list[tuple[int, str]] = []
        for task in tasks:
            if task.schedule is None or task.next_run_at is None:
                continue
            try:
                expected_fire = expected_previous_fire(
                    task.schedule, task.next_run_at, now
                )
            except ValueError as exc:
                logger.warning(
                    "Skipping recovery for task_id=%d due to invalid schedule: %s",
                    task.id,
                    exc,
                )
                continue
            if expected_fire is None:
                continue
            last_success = session.scalar(
                select(TaskRun.finished_at)
                .where(TaskRun.task_id == task.id, TaskRun.status == "success")
                .order_by(TaskRun.finished_at.desc(), TaskRun.id.desc())
                .limit(1)
            )
            if last_success is None or _utc(last_success) < expected_fire:
                missed.append((task.id, task.name))
        return missed


def expected_previous_fire(
    schedule: str, stored_next_run: datetime, now: datetime
) -> datetime | None:
    """Return the overdue scheduled fire saved by the scheduler, if any."""
    from zoneinfo import ZoneInfo

    parse_schedule(schedule, ZoneInfo(settings.timezone))
    expected = _utc(stored_next_run)
    return expected if expected <= now else None


async def recover_startup(now: datetime | None = None) -> dict[str, Any]:
    """Mark abandoned runs and execute each eligible missed task at most once."""
    current_time = _utc(now or datetime.now(timezone.utc))
    with SessionLocal() as session:
        interrupted = session.execute(
            update(TaskRun)
            .where(TaskRun.status == "running")
            .values(
                status="interrupted",
                finished_at=current_time,
                error="Task run was interrupted when JARVIS stopped.",
            )
        )
        interrupted_count = int(interrupted.rowcount or 0)
        session.commit()

    due_tasks = _missed_tasks(current_time)
    recovered: list[dict[str, Any]] = []
    for task_id, task_name in due_tasks:
        result = await run_task(task_id)
        recovered.append(
            {
                "task_id": task_id,
                "task_name": task_name,
                "status": result.get("status", "failed"),
                "error": result.get("error"),
            }
        )
    logger.info(
        "startup recovery: interrupted=%d missed_tasks_run=%d",
        interrupted_count,
        len(recovered),
    )
    return {
        "interrupted": interrupted_count,
        "recovered": recovered,
        "recovered_count": len(recovered),
    }
