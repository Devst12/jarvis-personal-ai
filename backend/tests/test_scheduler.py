from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.api import tasks as tasks_api
from app.notify import events as notify_events
from app.db import create_database_engine, init_db
from app.scheduler import engine as scheduler_module
from app.scheduler import tasks as task_runner
from app.scheduler.engine import SchedulerEngine
from app.scheduler.schedules import parse_schedule


@pytest.fixture
def scheduler_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, sessionmaker[Session]]]:
    database_engine = create_database_engine(tmp_path / "scheduler-test.db")
    init_db(database_engine)
    factory = sessionmaker(bind=database_engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(scheduler_module, "engine", database_engine)
    monkeypatch.setattr(scheduler_module, "SessionLocal", factory)
    monkeypatch.setattr(tasks_api, "SessionLocal", factory)
    monkeypatch.setattr(task_runner, "SessionLocal", factory)
    monkeypatch.setattr(notify_events, "SessionLocal", factory)

    scheduler = SchedulerEngine()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        scheduler.start()
        try:
            yield
        finally:
            scheduler.shutdown()

    app = FastAPI(lifespan=lifespan)
    app.include_router(tasks_api.router, prefix="/api")
    app.dependency_overrides[tasks_api.get_scheduler] = lambda: scheduler
    try:
        with TestClient(app) as client:
            yield client, factory
    finally:
        database_engine.dispose()


def test_parse_cron_and_interval_schedules() -> None:
    zone = ZoneInfo("Asia/Kathmandu")
    cron = parse_schedule("cron: 0 7 * * *", zone)
    interval = parse_schedule("interval: hours=3,minutes=15", zone)

    assert cron.__class__.__name__ == "CronTrigger"
    assert interval.__class__.__name__ == "IntervalTrigger"
    with pytest.raises(ValueError):
        parse_schedule("interval: hours=0", zone)


def test_task_crud_reschedules_and_run_history_is_persisted(
    scheduler_client: tuple[TestClient, sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, factory = scheduler_client
    seeded = client.get("/api/tasks").json()
    assert {task["kind"] for task in seeded} >= {"collect_news", "daily_briefing"}
    invalid = client.post(
        "/api/tasks",
        json={"name": "Bad", "kind": "cleanup", "schedule": "weekly"},
    )
    assert invalid.status_code == 422

    async def successful_task(_kind: str, _params: dict[str, Any]) -> str:
        return "Mock task finished."

    monkeypatch.setattr(task_runner, "_run_kind", successful_task)
    created = client.post(
        "/api/tasks",
        json={
            "name": "Test cleanup",
            "kind": "cleanup",
            "schedule": "interval: minutes=30",
            "enabled": True,
            "params": {},
        },
    )
    assert created.status_code == 201
    task_id = created.json()["id"]
    assert created.json()["next_run_at"] is not None

    updated = client.patch(f"/api/tasks/{task_id}", json={"enabled": False})
    assert updated.status_code == 200
    assert updated.json()["next_run_at"] is None

    run = client.post(f"/api/tasks/{task_id}/run-now")
    assert run.status_code == 200
    assert run.json()["status"] == "success"
    history = client.get(f"/api/tasks/{task_id}/runs")
    assert history.status_code == 200
    assert history.json()["total"] == 1
    assert history.json()["items"][0]["result_summary"] == "Mock task finished."
    assert history.json()["items"][0]["duration_ms"] >= 0
    assert client.get("/api/runs?status=success").json()["total"] == 1

    async def failed_task(_kind: str, _params: dict[str, Any]) -> str:
        raise RuntimeError("mock task failure")

    monkeypatch.setattr(task_runner, "_run_kind", failed_task)
    failed = client.post(f"/api/tasks/{task_id}/run-now")
    assert failed.json()["status"] == "failed"
    failed_history = client.get(f"/api/tasks/{task_id}/runs").json()
    assert failed_history["total"] == 2
    assert failed_history["items"][0]["status"] == "failed"
    assert "RuntimeError: mock task failure" in failed_history["items"][0]["error"]
    assert client.get("/api/runs?status=failed").json()["total"] == 1
    with factory() as session:
        from app.models import Notification

        notification = session.query(Notification).one()
        assert notification.event_type == "task_failure"
        assert notification.priority == "high"

    with factory() as session:
        from app.models import TaskRun

        assert session.query(TaskRun).count() == 2

    deleted = client.delete(f"/api/tasks/{task_id}")
    assert deleted.status_code == 204
