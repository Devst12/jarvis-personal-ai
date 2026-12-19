from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select

from app.config import settings
from app.db import SessionLocal
from app.models import Task, TaskRun
from app.scheduler.engine import SchedulerEngine
from app.scheduler.schedules import parse_schedule

router = APIRouter()
TaskKind = Literal[
    "collect_news", "daily_briefing", "cleanup", "monitor", "research",
    "developer_discovery", "framework_updates",
]


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    kind: TaskKind
    schedule: str = Field(min_length=1, max_length=200)
    enabled: bool = True
    catch_up: bool = True
    params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("schedule")
    @classmethod
    def validate_schedule(cls, value: str) -> str:
        try:
            parse_schedule(value, ZoneInfo(settings.timezone))
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError(str(exc)) from exc
        return value


class TaskPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    kind: TaskKind | None = None
    schedule: str | None = Field(default=None, min_length=1, max_length=200)
    enabled: bool | None = None
    catch_up: bool | None = None
    params: dict[str, Any] | None = None

    @field_validator("schedule")
    @classmethod
    def validate_schedule(cls, value: str | None) -> str | None:
        if value is None:
            return value
        try:
            parse_schedule(value, ZoneInfo(settings.timezone))
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError(str(exc)) from exc
        return value


def get_scheduler(request: Request) -> SchedulerEngine:
    return request.app.state.scheduler


def _task_dict(task: Task, latest_run: TaskRun | None = None) -> dict[str, object]:
    return {
        "id": task.id,
        "name": task.name,
        "kind": task.kind,
        "schedule": task.schedule,
        "enabled": task.enabled,
        "catch_up": task.catch_up,
        "params": task.params,
        "next_run_at": task.next_run_at,
        "last_run": (
            {
                "id": latest_run.id,
                "status": latest_run.status,
                "started_at": latest_run.started_at,
                "result_summary": latest_run.result_summary,
                "error": latest_run.error,
            }
            if latest_run is not None
            else None
        ),
    }


def _run_dict(run: TaskRun) -> dict[str, object]:
    duration_ms = None
    if run.finished_at is not None:
        start = run.started_at
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        finish = run.finished_at
        if finish.tzinfo is None:
            finish = finish.replace(tzinfo=timezone.utc)
        duration_ms = max(0, int((finish - start).total_seconds() * 1000))
    return {
        "id": run.id,
        "task_id": run.task_id,
        "status": run.status,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "duration_ms": duration_ms,
        "result_summary": run.result_summary,
        "error": run.error,
    }


def _validate_task_params(kind: str, params: dict[str, Any]) -> None:
    if kind != "research":
        return
    topic = params.get("topic")
    depth = params.get("depth", "normal")
    previous_report_id = params.get("previous_report_id")
    if not isinstance(topic, str) or not topic.strip() or len(topic) > 1000:
        raise HTTPException(
            status_code=422,
            detail="Research tasks need a topic with 1 to 1,000 characters.",
        )
    if depth not in {"normal", "deep"}:
        raise HTTPException(status_code=422, detail="Research depth must be normal or deep.")
    if previous_report_id is not None and (
        not isinstance(previous_report_id, int) or previous_report_id < 1
    ):
        raise HTTPException(status_code=422, detail="previous_report_id must be positive.")


@router.get("/tasks")
def list_tasks(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> list[dict[str, object]]:
    latest_run_id = (
        select(func.max(TaskRun.id))
        .where(TaskRun.task_id == Task.id)
        .correlate(Task)
        .scalar_subquery()
    )
    with SessionLocal() as session:
        rows = session.execute(
            select(Task, TaskRun)
            .outerjoin(TaskRun, TaskRun.id == latest_run_id)
            .order_by(Task.id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
        return [_task_dict(task, last_run) for task, last_run in rows]


@router.post("/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: TaskCreate,
    scheduler: SchedulerEngine = Depends(get_scheduler),
) -> dict[str, object]:
    values = payload.model_dump()
    _validate_task_params(payload.kind, payload.params)
    if payload.kind in {"cleanup", "monitor", "research"} and "catch_up" not in payload.model_fields_set:
        values["catch_up"] = False
    with SessionLocal() as session:
        task = Task(**values)
        session.add(task)
        session.commit()
        session.refresh(task)
        task_id = task.id
    scheduler.reschedule_task(task_id)
    with SessionLocal() as session:
        task = session.get(Task, task_id)
        assert task is not None
        return _task_dict(task)


@router.patch("/tasks/{task_id}")
async def update_task(
    task_id: int,
    payload: TaskPatch,
    scheduler: SchedulerEngine = Depends(get_scheduler),
) -> dict[str, object]:
    updates = payload.model_dump(exclude_unset=True, exclude_none=True)
    if not updates:
        raise HTTPException(status_code=422, detail="Provide at least one task field.")
    with SessionLocal() as session:
        task = session.get(Task, task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found.")
        _validate_task_params(
            str(updates.get("kind", task.kind)),
            dict(updates.get("params", task.params) or {}),
        )
        for name, value in updates.items():
            setattr(task, name, value)
        session.commit()
    scheduler.reschedule_task(task_id)
    with SessionLocal() as session:
        task = session.get(Task, task_id)
        assert task is not None
        return _task_dict(task)


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: int,
    scheduler: SchedulerEngine = Depends(get_scheduler),
) -> None:
    with SessionLocal() as session:
        task = session.get(Task, task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found.")
        session.delete(task)
        session.commit()
    scheduler.remove_task(task_id)


@router.post("/tasks/{task_id}/run-now")
async def run_task_now(
    task_id: int,
    scheduler: SchedulerEngine = Depends(get_scheduler),
) -> dict[str, Any]:
    with SessionLocal() as session:
        if session.get(Task, task_id) is None:
            raise HTTPException(status_code=404, detail="Task not found.")
    return await scheduler.run_now(task_id)


@router.get("/tasks/{task_id}/runs")
def list_task_runs(
    task_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> dict[str, object]:
    statement = select(TaskRun).where(TaskRun.task_id == task_id)
    with SessionLocal() as session:
        if session.get(Task, task_id) is None:
            raise HTTPException(status_code=404, detail="Task not found.")
        total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
        runs = session.scalars(
            statement.order_by(TaskRun.started_at.desc(), TaskRun.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_run_dict(run) for run in runs],
    }


@router.get("/runs")
def list_runs(
    run_status: Literal["running", "success", "failed"] | None = Query(
        default=None, alias="status"
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> dict[str, object]:
    statement = select(TaskRun)
    if run_status is not None:
        statement = statement.where(TaskRun.status == run_status)
    with SessionLocal() as session:
        total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
        runs = session.scalars(
            statement.order_by(TaskRun.started_at.desc(), TaskRun.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_run_dict(run) for run in runs],
    }
