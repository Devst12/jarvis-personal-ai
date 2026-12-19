from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.events import EVENT_JOB_EXECUTED, JobExecutionEvent
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import func, select

from app.config import settings
from app.db import SessionLocal, engine
from app.models import Task
from app.scheduler.schedules import parse_schedule
from app.scheduler.tasks import run_task

logger = logging.getLogger(__name__)
JOB_PREFIX = "task_"


class SchedulerEngine:
    def __init__(self, notification_service: object | None = None) -> None:
        self._notification_service = notification_service
        self._scheduler = AsyncIOScheduler(
            timezone=ZoneInfo(settings.timezone),
            jobstores={"default": SQLAlchemyJobStore(engine=engine)},
            job_defaults={
                "coalesce": True,
                "max_instances": 1,
                "misfire_grace_time": 6 * 60 * 60,
            },
        )
        self._scheduler.add_listener(self._job_finished, EVENT_JOB_EXECUTED)

    @property
    def running(self) -> bool:
        return self._scheduler.running

    def start(self) -> None:
        if self._scheduler.running:
            return
        self._seed_defaults()
        self._scheduler.start(paused=True)
        with SessionLocal() as session:
            tasks = session.scalars(select(Task).order_by(Task.id.asc())).all()
            valid_ids = {f"{JOB_PREFIX}{task.id}" for task in tasks if task.enabled}
        for job in self._scheduler.get_jobs():
            if job.id.startswith(JOB_PREFIX) and job.id not in valid_ids:
                self._scheduler.remove_job(job.id)
        for task in tasks:
            self._schedule(task)
        self._scheduler.resume()
        logger.info("scheduler started with %d enabled task(s)", len(valid_ids))

    def shutdown(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("scheduler stopped")

    def reschedule_task(self, task_id: int) -> None:
        with SessionLocal() as session:
            task = session.get(Task, task_id)
            if task is None or not task.enabled:
                self._remove_job(task_id)
                if task is not None:
                    task.next_run_at = None
                    session.commit()
                return
            self._schedule(task)

    def remove_task(self, task_id: int) -> None:
        self._remove_job(task_id)

    async def run_now(self, task_id: int) -> dict[str, Any]:
        result = await run_task(task_id)
        self._sync_next_run(f"{JOB_PREFIX}{task_id}")
        if result.get("status") == "failed":
            await self._notify_failure(result)
        return result

    def _schedule(self, task: Task) -> None:
        if not task.schedule or not task.enabled:
            self._remove_job(task.id)
            task.next_run_at = None
            return
        try:
            trigger = parse_schedule(task.schedule, ZoneInfo(settings.timezone))
            job = self._scheduler.add_job(
                run_task,
                trigger=trigger,
                args=[task.id],
                id=f"{JOB_PREFIX}{task.id}",
                name=task.name,
                replace_existing=True,
            )
        except ValueError as exc:
            logger.warning("Invalid task schedule: task_id=%d error=%s", task.id, exc)
            task.next_run_at = None
            return
        task.next_run_at = (
            job.next_run_time.astimezone(timezone.utc)
            if job.next_run_time is not None
            else None
        )
        with SessionLocal() as session:
            stored = session.get(Task, task.id)
            if stored is not None:
                stored.next_run_at = task.next_run_at
                session.commit()

    def _remove_job(self, task_id: int) -> None:
        job_id = f"{JOB_PREFIX}{task_id}"
        if self._scheduler.get_job(job_id) is not None:
            self._scheduler.remove_job(job_id)

    def _seed_defaults(self) -> None:
        defaults = (
            Task(
                name="Collect and score news",
                kind="collect_news",
                schedule="interval: hours=3",
                enabled=True,
                params={},
            ),
            Task(
                name="Daily briefing",
                kind="daily_briefing",
                schedule="cron: 0 7 * * *",
                enabled=True,
                params={},
            ),
        )
        with SessionLocal() as session:
            existing_kinds = set(session.scalars(select(Task.kind)).all())
            session.add_all(
                task for task in defaults if task.kind not in existing_kinds
            )
            session.commit()

    def _job_finished(self, event: JobExecutionEvent) -> None:
        self._sync_next_run(event.job_id)
        result = event.retval
        if isinstance(result, dict) and result.get("status") == "failed":
            asyncio.get_running_loop().create_task(self._notify_failure(result))

    async def _notify_failure(self, result: dict[str, Any]) -> None:
        from app.notify.events import notify

        task_name = str(result.get("task_name") or f"Task {result.get('task_id', '')}")
        detail = str(result.get("error") or "The task failed.")
        await notify(
            "task_failure",
            f"Scheduled task failed: {task_name}",
            detail[:1000],
            "high",
            service=self._notification_service,
        )

    def _sync_next_run(self, job_id: str) -> None:
        try:
            task_id = int(job_id.removeprefix(JOB_PREFIX))
        except ValueError:
            return
        job = self._scheduler.get_job(job_id)
        next_run_at = (
            job.next_run_time.astimezone(timezone.utc)
            if job is not None and job.next_run_time is not None
            else None
        )
        with SessionLocal() as session:
            task = session.get(Task, task_id)
            if task is not None:
                task.next_run_at = next_run_at
                session.commit()
