from __future__ import annotations

import os
import time
from datetime import datetime, time as clock_time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import psutil
from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.config import settings
from app.db import SessionLocal
from app.models import (
    Article,
    LLMUsage,
    Notification,
    PendingApproval,
    Report,
    Task,
    TaskRun,
    ToolLog,
)

router = APIRouter()
_STARTED = time.monotonic()


def _utc_bounds_today() -> tuple[datetime, datetime]:
    zone = ZoneInfo(settings.timezone)
    today = datetime.now(zone).date()
    start = datetime.combine(today, clock_time.min, tzinfo=zone).astimezone(timezone.utc)
    return start, start + timedelta(days=1)


def _count(session: Any, statement: Any) -> int:
    return int(session.scalar(statement) or 0)


@router.get("/overview")
def overview() -> dict[str, Any]:
    start, end = _utc_bounds_today()
    with SessionLocal() as session:
        article_count = _count(
            session,
            select(func.count(Article.id)).where(
                func.coalesce(Article.published_at, Article.fetched_at) >= start,
                func.coalesce(Article.published_at, Article.fetched_at) < end,
                Article.duplicate_of.is_(None),
            ),
        )
        report_count = _count(session, select(func.count(Report.id)))
        running_count = _count(
            session, select(func.count(TaskRun.id)).where(TaskRun.status == "running")
        )
        failed_count = _count(
            session, select(func.count(TaskRun.id)).where(TaskRun.status == "failed")
        )
        approval_count = _count(
            session,
            select(func.count(PendingApproval.id)).where(
                PendingApproval.status == "pending"
            ),
        )
        llm_count = _count(
            session,
            select(func.count(LLMUsage.id)).where(
                LLMUsage.created_at >= start, LLMUsage.created_at < end
            ),
        )
        briefing = session.scalar(
            select(Report.created_at)
            .where(Report.kind == "daily_briefing")
            .order_by(Report.created_at.desc(), Report.id.desc())
            .limit(1)
        )
        next_runs = session.scalars(
            select(Task)
            .where(Task.enabled.is_(True), Task.next_run_at.is_not(None))
            .order_by(Task.next_run_at.asc(), Task.id.asc())
            .limit(5)
        ).all()
    return {
        "articles_today": article_count,
        "reports_total": report_count,
        "running_tasks": running_count,
        "failed_runs": failed_count,
        "pending_approvals": approval_count,
        "llm_requests_today": llm_count,
        "last_briefing_at": briefing,
        "next_runs": [
            {
                "id": task.id,
                "name": task.name,
                "kind": task.kind,
                "next_run_at": task.next_run_at,
            }
            for task in next_runs
        ],
    }


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _activity_items(limit: int, offset: int) -> list[dict[str, Any]]:
    window = limit + offset
    items: list[dict[str, Any]] = []
    with SessionLocal() as session:
        runs = session.scalars(
            select(TaskRun).order_by(TaskRun.started_at.desc(), TaskRun.id.desc()).limit(window)
        ).all()
        for row in runs:
            items.append({
                "type": "task_run", "id": row.id, "at": _iso(row.started_at),
                "title": f"Task {row.status}", "detail": row.result_summary or row.error or "Task run",
                "status": row.status,
            })
        logs = session.scalars(
            select(ToolLog).order_by(ToolLog.created_at.desc(), ToolLog.id.desc()).limit(window)
        ).all()
        for row in logs:
            items.append({
                "type": "tool", "id": row.id, "at": _iso(row.created_at),
                "title": row.tool, "detail": f"Permission {row.level} - {row.status}",
                "status": row.status,
            })
        reports = session.scalars(
            select(Report).order_by(Report.created_at.desc(), Report.id.desc()).limit(window)
        ).all()
        for row in reports:
            items.append({
                "type": "report", "id": row.id, "at": _iso(row.created_at),
                "title": row.title, "detail": row.kind, "status": "completed",
            })
        alerts = session.scalars(
            select(Notification)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(window)
        ).all()
        for row in alerts:
            items.append({
                "type": "alert", "id": row.id, "at": _iso(row.created_at),
                "title": row.title, "detail": row.body, "status": row.status,
            })
    items.sort(key=lambda item: (item["at"], item["type"], item["id"]), reverse=True)
    return items[offset : offset + limit]


@router.get("/activity")
def activity(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> dict[str, Any]:
    return {"limit": limit, "offset": offset, "items": _activity_items(limit, offset)}


def _database_size() -> int:
    database_path = Path(settings.db_path)
    return sum(
        path.stat().st_size for path in (database_path, Path(str(database_path) + "-wal"))
        if path.exists()
    )


@router.get("/system")
def system_status() -> dict[str, Any]:
    process = psutil.Process(os.getpid())
    errors = [
        item for item in _activity_items(100, 0)
        if item["status"] in {"failed", "error"}
    ][:10]
    return {
        "uptime_seconds": max(0, int(time.monotonic() - _STARTED)),
        "database_bytes": _database_size(),
        "process_memory_bytes": process.memory_info().rss,
        "provider": {
            "configured": bool(settings.llm_base_url and settings.llm_api_key),
            "base_url": settings.llm_base_url,
            "fast_model": settings.llm_model_fast,
            "smart_model": settings.llm_model_smart,
        },
        "recent_errors": errors,
    }
