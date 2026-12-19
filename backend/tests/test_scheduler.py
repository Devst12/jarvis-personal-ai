from __future__ import annotations

import asyncio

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
from app.scheduler import recovery as recovery_module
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
    monkeypatch.setattr(recovery_module, "SessionLocal", factory)

    scheduler = SchedulerEngine()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await scheduler.start()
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


def test_scheduled_research_forwards_topic_depth_and_previous_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agents import research as research_agent

    seen: dict[str, Any] = {}

    async def fake_research(
        topic: str, depth: str, previous_report_id: int | None = None
    ) -> dict[str, Any]:
        seen.update(
            topic=topic, depth=depth, previous_report_id=previous_report_id
        )
        return {"status": "completed", "report_id": 8}

    monkeypatch.setattr(research_agent, "run_research", fake_research)
    result = asyncio.run(
        task_runner._run_research(
            {"topic": "Weekly research", "depth": "deep", "previous_report_id": 4}
        )
    )

    assert seen == {
        "topic": "Weekly research",
        "depth": "deep",
        "previous_report_id": 4,
    }
    assert result["notifications"] == [{"research_report_id": 8}]


def test_task_crud_reschedules_and_run_history_is_persisted(
    scheduler_client: tuple[TestClient, sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, factory = scheduler_client
    seeded = client.get("/api/tasks").json()
    assert {task["kind"] for task in seeded} >= {"collect_news", "daily_briefing"}
    weekly = {
        task["kind"]: task for task in seeded
        if task["kind"] in {"developer_discovery", "framework_updates"}
    }
    assert set(weekly) == {"developer_discovery", "framework_updates"}
    assert all(task["schedule"] == "cron: 0 9 * * 0" for task in weekly.values())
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
    task_list = client.get("/api/tasks?limit=10&offset=0").json()
    listed_task = next(item for item in task_list if item["id"] == task_id)
    assert listed_task["last_run"]["result_summary"] == "Mock task finished."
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

        notification = session.query(Notification).filter_by(
            event_type="task_failure"
        ).one()
        assert notification.priority == "high"

    with factory() as session:
        from app.models import TaskRun

        assert session.query(TaskRun).count() == 2

    deleted = client.delete(f"/api/tasks/{task_id}")
    assert deleted.status_code == 204

    research = client.post(
        "/api/tasks",
        json={
            "name": "Weekly AI research",
            "kind": "research",
            "schedule": "cron: 0 8 * * 1",
            "params": {"topic": "AI agent developments", "depth": "normal"},
        },
    )
    assert research.status_code == 201
    assert research.json()["kind"] == "research"
    assert research.json()["catch_up"] is False
    invalid_research = client.post(
        "/api/tasks",
        json={
            "name": "Bad research",
            "kind": "research",
            "schedule": "cron: 0 8 * * 1",
            "params": {"depth": "normal"},
        },
    )
    assert invalid_research.status_code == 422


@pytest.fixture
def recovery_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    database_engine = create_database_engine(tmp_path / "recovery-test.db")
    init_db(database_engine)
    factory = sessionmaker(bind=database_engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(recovery_module, "SessionLocal", factory)
    monkeypatch.setattr(task_runner, "SessionLocal", factory)
    yield factory
    database_engine.dispose()


def test_startup_recovers_once_and_marks_crashed_runs_interrupted(
    recovery_database: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import datetime, timedelta, timezone

    from app.models import Task, TaskRun

    now = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
    overdue = now - timedelta(hours=10)
    with recovery_database() as session:
        news = Task(
            name="Collect news",
            kind="collect_news",
            schedule="interval: hours=3",
            enabled=True,
            catch_up=True,
            params={},
            next_run_at=overdue,
        )
        disabled_catchup = Task(
            name="Cleanup",
            kind="cleanup",
            schedule="interval: hours=1",
            enabled=True,
            catch_up=False,
            params={},
            next_run_at=overdue,
        )
        session.add_all([news, disabled_catchup])
        session.flush()
        news_id = news.id
        cleanup_id = disabled_catchup.id
        session.add_all(
            [
                TaskRun(
                    task_id=news_id,
                    status="success",
                    started_at=now - timedelta(hours=13),
                    finished_at=now - timedelta(hours=13),
                    result_summary="Last good run",
                ),
                TaskRun(
                    task_id=cleanup_id,
                    status="running",
                    started_at=now - timedelta(hours=2),
                ),
            ]
        )
        session.commit()

    calls: list[str] = []

    async def mock_runner(kind: str, _params: dict[str, Any]) -> str:
        calls.append(kind)
        return "Recovered once."

    monkeypatch.setattr(task_runner, "_run_kind", mock_runner)
    report = asyncio.run(recovery_module.recover_startup(now))

    assert report["interrupted"] == 1
    assert report["recovered_count"] == 1
    assert calls == ["collect_news"]
    with recovery_database() as session:
        runs = session.query(TaskRun).order_by(TaskRun.id.asc()).all()
        assert [run.status for run in runs] == ["success", "interrupted", "success"]
        interrupted = runs[1]
        assert interrupted.error == "Task run was interrupted when JARVIS stopped."


def test_expected_previous_fire_uses_saved_schedule_due_time() -> None:
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
    due = now - timedelta(hours=10)
    assert recovery_module.expected_previous_fire(
        "interval: hours=3", due, now
    ) == due
    assert recovery_module.expected_previous_fire(
        "cron: 0 7 * * *", now + timedelta(hours=1), now
    ) is None
