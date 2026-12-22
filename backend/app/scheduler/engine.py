from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.events import EVENT_JOB_EXECUTED, JobExecutionEvent
from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import func, select

from app.config import settings
from app.agents.idle_summaries import IdleSummaryService
from app.db import SessionLocal, engine
from app.models import Task
from app.scheduler.schedules import parse_schedule
from app.scheduler.tasks import run_task

logger = logging.getLogger(__name__)
JOB_PREFIX = "task_"


class SchedulerEngine:
    def __init__(
        self,
        notification_service: object | None = None,
        idle_summary_service: IdleSummaryService | None = None,
    ) -> None:
        self._notification_service = notification_service
        self._idle_summary_service = idle_summary_service
        self._scheduler = AsyncIOScheduler(
            timezone=ZoneInfo(settings.timezone),
            jobstores={
                "default": SQLAlchemyJobStore(engine=engine),
                "memory": MemoryJobStore(),
            },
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

    async def start(self) -> None:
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
        from app.scheduler.recovery import recover_startup

        recovery = await recover_startup()
        for task in tasks:
            self._schedule(task, preserve_future=True)
        self._scheduler.resume()
        logger.info("scheduler started with %d enabled task(s)", len(valid_ids))
        await self._send_startup_report(recovery)
        for result in recovery["recovered"]:
            if result.get("status") == "failed":
                await self._notify_failure(result)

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

    def apply_monitor_task_change(self, action: str, task_id: int) -> None:
        if action == "remove":
            self.remove_task(task_id)
        elif action == "reschedule":
            self.reschedule_task(task_id)

    async def run_now(self, task_id: int) -> dict[str, Any]:
        result = await run_task(task_id)
        self._sync_next_run(f"{JOB_PREFIX}{task_id}")
        await self._handle_task_result(result)
        return result

    def _schedule(self, task: Task, preserve_future: bool = False) -> None:
        if not task.schedule or not task.enabled:
            self._remove_job(task.id)
            task.next_run_at = None
            return
        job_id = f"{JOB_PREFIX}{task.id}"
        idle_job = task.kind == "idle_summaries"
        jobstore = "memory" if idle_job else "default"
        existing = self._scheduler.get_job(job_id)
        current_time = datetime.now(ZoneInfo(settings.timezone))
        if (
            preserve_future
            and existing is not None
            and list(existing.args) == [task.id, task.schedule]
            and existing.next_run_time is not None
            and existing.next_run_time > current_time
        ):
            task.next_run_at = existing.next_run_time.astimezone(timezone.utc)
            self._save_next_run(task.id, task.next_run_at)
            return
        try:
            trigger = parse_schedule(task.schedule, ZoneInfo(settings.timezone))
            job = self._scheduler.add_job(
                self._run_idle_summary_task if idle_job else run_task,
                trigger=trigger,
                args=[task.id] if idle_job else [task.id, task.schedule],
                id=job_id,
                name=task.name,
                replace_existing=True,
                jobstore=jobstore,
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
        self._save_next_run(task.id, task.next_run_at)

    async def _run_idle_summary_task(self, task_id: int) -> dict[str, Any] | None:
        service = self._idle_summary_service
        if service is None or not service.is_eligible():
            return None
        return await run_task(
            task_id,
            runner_override=service.summarize_one,
        )

    @staticmethod
    def _save_next_run(task_id: int, next_run_at: datetime | None) -> None:
        with SessionLocal() as session:
            stored = session.get(Task, task_id)
            if stored is not None:
                stored.next_run_at = next_run_at
                session.commit()

    async def _send_startup_report(self, result: dict[str, Any]) -> None:
        from app.notify.events import notify

        recovered_count = int(result.get("recovered_count", 0))
        interrupted_count = int(result.get("interrupted", 0))
        body = f"Online. Recovered {recovered_count} missed tasks."
        if interrupted_count:
            body += f" Marked {interrupted_count} unfinished task runs interrupted."
        await notify(
            "startup_recovery",
            "JARVIS is online",
            body,
            "normal",
            service=self._notification_service,
        )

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
                name="Background web crawl",
                kind="web_crawl",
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
            Task(
                name="Weekly developer project discovery",
                kind="developer_discovery",
                schedule="cron: 0 9 * * 0",
                enabled=True,
                catch_up=False,
                params={},
            ),
            Task(
                name="Weekly framework updates",
                kind="framework_updates",
                schedule="cron: 0 9 * * 0",
                enabled=True,
                catch_up=False,
                params={},
            ),
            Task(
                name="Summarize crawled pages while idle",
                kind="idle_summaries",
                schedule="interval: minutes=1",
                enabled=settings.idle_summaries,
                catch_up=False,
                params={},
            ),
        )
        with SessionLocal() as session:
            existing_tasks = {
                task.kind: task for task in session.scalars(select(Task)).all()
            }
            for task in defaults:
                stored = existing_tasks.get(task.kind)
                if stored is None:
                    session.add(task)
                elif task.kind == "idle_summaries":
                    stored.enabled = settings.idle_summaries
                    stored.schedule = task.schedule
                    stored.catch_up = False
            session.commit()

    def _job_finished(self, event: JobExecutionEvent) -> None:
        self._sync_next_run(event.job_id)
        result = event.retval
        if isinstance(result, dict):
            asyncio.get_running_loop().create_task(self._handle_task_result(result))

    async def _handle_task_result(self, result: dict[str, Any]) -> None:
        if result.get("status") == "failed":
            await self._notify_failure(result)
            return
        from app.notify.events import notify

        for alert in result.get("notifications", []):
            if not isinstance(alert, dict):
                continue
            report_id = alert.get("research_report_id")
            send_research = getattr(
                self._notification_service, "send_research_completion", None
            )
            if isinstance(report_id, int) and callable(send_research):
                await send_research(report_id)
                continue
            priority = alert.get("priority")
            if priority not in {"normal", "high"}:
                continue
            await notify(
                "monitor_alert",
                str(alert.get("title") or "JARVIS monitor alert"),
                str(alert.get("body") or "A monitor reported a change."),
                priority,
                service=self._notification_service,
            )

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
