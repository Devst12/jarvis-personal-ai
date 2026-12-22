from __future__ import annotations

import logging
import traceback
import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any

from app.db import SessionLocal
from app.models import Task, TaskRun

logger = logging.getLogger(__name__)


TaskResult = str | dict[str, Any]
TaskRunner = Callable[[dict[str, Any]], Awaitable[TaskResult]]


async def _run_daily_briefing(_params: dict[str, Any]) -> str:
    from app.agents.reporting import build_daily_briefing

    result = build_daily_briefing()
    return f"Briefing {result.briefing_date.isoformat()} saved as report {result.report_id}."


async def _run_collect_news(_params: dict[str, Any]) -> str:
    from app.agents.news import collect, score_and_summarize

    result = await collect()
    scoring = await score_and_summarize()
    return (
        f"Checked {result['feeds_checked']} feeds; added {result['articles_added']} articles; "
        f"scored {scoring.get('scored', 0)}."
    )


async def _run_cleanup(_params: dict[str, Any]) -> str:
    from app.agents.news import cleanup_old_bodies

    removed = cleanup_old_bodies()
    return f"Cleared article bodies for {removed} old articles."


async def _run_crawl(_params: dict[str, Any]) -> str:
    from app.crawler.runner import crawl

    result = await crawl()
    return f"Checked {result['feeds_checked']} feeds; fetched {result['pages_fetched']} pages; deleted {result['pages_deleted']} old pages."


async def _run_monitor(params: dict[str, Any]) -> dict[str, Any]:
    from app.agents.monitor import check_monitor

    result = await check_monitor(int(params["monitor_id"]))
    return {"summary": result["summary"], "notifications": result["alerts"]}


async def _run_research(params: dict[str, Any]) -> dict[str, Any]:
    from app.agents.research import run_research

    result = await run_research(
        str(params["topic"]),
        str(params.get("depth", "normal")),
        previous_report_id=(
            int(params["previous_report_id"])
            if params.get("previous_report_id") is not None
            else None
        ),
    )
    if result.get("status") != "completed":
        raise RuntimeError(str(result.get("error") or "Research did not complete."))
    return {
        "summary": f"Research report {result['report_id']} completed.",
        "notifications": [{"research_report_id": result["report_id"]}],
    }


async def _run_developer_discovery(_params: dict[str, Any]) -> dict[str, Any]:
    from app.agents.developer_reporting import build_developer_discovery_report

    result = await build_developer_discovery_report()
    return {
        "summary": str(result["summary"]),
        "notifications": [result["notification"]],
    }


async def _run_framework_updates(_params: dict[str, Any]) -> dict[str, Any]:
    from app.agents.developer_reporting import build_framework_updates_report

    result = await build_framework_updates_report()
    return {
        "summary": str(result["summary"]),
        "notifications": [result["notification"]],
    }


TASK_RUNNERS = MappingProxyType(
    {
        "daily_briefing": _run_daily_briefing,
        "collect_news": _run_collect_news,
        "cleanup": _run_cleanup,
        "web_crawl": _run_crawl,
        "monitor": _run_monitor,
        "research": _run_research,
        "developer_discovery": _run_developer_discovery,
        "framework_updates": _run_framework_updates,
    }
)


async def _run_kind(kind: str, params: dict[str, Any]) -> TaskResult:
    runner = TASK_RUNNERS.get(kind)
    if runner is None:
        raise ValueError(f"Unsupported task kind: {kind}")
    return await runner(params)


async def run_task(
    task_id: int,
    _schedule_spec: str | None = None,
    runner_override: Callable[[], Awaitable[TaskResult]] | None = None,
) -> dict[str, Any]:
    """Run a configured task once and persist its full execution record."""
    with SessionLocal() as session:
        task = session.get(Task, task_id)
        if task is None:
            return {"status": "failed", "error": "Task no longer exists."}
        kind = task.kind
        params = dict(task.params or {})
        run = TaskRun(task_id=task_id, status="running", started_at=datetime.now(timezone.utc))
        session.add(run)
        session.commit()
        run_id = run.id
        task_name = task.name

    logger.info("task run started: task_id=%d kind=%s", task_id, kind)
    try:
        execution = (
            await runner_override()
            if runner_override is not None
            else await _run_kind(kind, params)
        )
        if isinstance(execution, dict):
            summary = str(execution.get("summary") or "Task completed.")
            notifications = execution.get("notifications", [])
        else:
            summary = execution
            notifications = []
    except asyncio.CancelledError:
        with SessionLocal() as session:
            run = session.get(TaskRun, run_id)
            if run is not None:
                run.status = "cancelled"
                run.finished_at = datetime.now(timezone.utc)
                run.error = "Cancelled because chat activity started."
                session.commit()
        logger.info("task run cancelled by chat activity: task_id=%d kind=%s", task_id, kind)
        raise
    except Exception as exc:
        error = traceback.format_exc()
        with SessionLocal() as session:
            run = session.get(TaskRun, run_id)
            if run is not None:
                run.status = "failed"
                run.finished_at = datetime.now(timezone.utc)
                run.error = error
                session.commit()
        logger.exception("task run failed: task_id=%d kind=%s", task_id, kind)
        return {
            "status": "failed",
            "task_id": task_id,
            "task_name": task_name,
            "error": f"{type(exc).__name__}: {exc}",
        }

    finished_at = datetime.now(timezone.utc)
    with SessionLocal() as session:
        run = session.get(TaskRun, run_id)
        if run is not None:
            run.status = "success"
            run.finished_at = finished_at
            run.result_summary = summary[:2000]
        session.commit()
    logger.info("task run completed: task_id=%d kind=%s", task_id, kind)
    return {
        "status": "success",
        "task_id": task_id,
        "summary": summary,
        "notifications": notifications,
    }
