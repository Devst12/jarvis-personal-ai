from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.api import dashboard as dashboard_api
from app.config import settings
from app.db import create_database_engine, init_db
from app.main import require_api_token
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
from app import settings_store
from app.api import settings as settings_api
from app.tools.registry import create_default_registry


@pytest.fixture
def dashboard_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[sessionmaker[Session], TestClient]]:
    engine = create_database_engine(tmp_path / "dashboard-api.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(dashboard_api, "SessionLocal", factory)
    monkeypatch.setattr(settings_store, "SessionLocal", factory)
    test_app = FastAPI()
    test_app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    protected = APIRouter(prefix="/api", dependencies=[Depends(require_api_token)])
    protected.include_router(dashboard_api.router)
    protected.include_router(settings_api.router)
    test_app.include_router(protected)
    test_app.state.tool_registry = create_default_registry()
    yield factory, TestClient(test_app)
    engine.dispose()


def test_overview_activity_and_system_return_database_values(
    dashboard_database: tuple[sessionmaker[Session], TestClient],
) -> None:
    factory, client = dashboard_database
    now = datetime.now(timezone.utc)
    with factory() as session:
        task = Task(
            name="Test task", kind="cleanup", schedule="interval: hours=1",
            enabled=True, catch_up=False, params={}, next_run_at=now + timedelta(hours=1),
        )
        session.add(task)
        session.flush()
        session.add_all(
            [
                Article(title="Today", category="world", published_at=now, fetched_at=now, meta={}),
                Report(title="Briefing", kind="daily_briefing", body_markdown="# Brief", created_at=now, meta={}),
                TaskRun(task_id=task.id, status="failed", started_at=now, error="Failed safely"),
                ToolLog(tool="current_time", level=1, args_json={}, status="completed", created_at=now),
                Notification(event_type="monitor_alert", title="Monitor", body="Changed", priority="normal", status="sent", created_at=now),
                PendingApproval(tool_name="sample", args_json={}, requested_by="test", status="pending"),
                LLMUsage(model="fast", prompt_tokens=5, completion_tokens=4, total_tokens=9, created_at=now),
            ]
        )
        session.commit()

    headers = {"Authorization": f"Bearer {settings.api_token}"}
    with client:
        overview = client.get("/api/overview", headers=headers)
        activity = client.get("/api/activity?limit=2", headers=headers)
        system = client.get("/api/system", headers=headers)

    assert overview.status_code == 200
    data = overview.json()
    assert data["articles_today"] == 1
    assert data["reports_total"] == 1
    assert data["failed_runs"] == 1
    assert data["pending_approvals"] == 1
    assert data["llm_requests_today"] == 1
    assert data["next_runs"][0]["name"] == "Test task"
    assert len(activity.json()["items"]) == 2
    assert system.status_code == 200
    assert system.json()["database_bytes"] > 0
    assert system.json()["process_memory_bytes"] > 0
    assert system.json()["provider"]["configured"] is bool(
        settings.llm_base_url and settings.llm_api_key
    )


def test_settings_patch_persists_quiet_hours_feed_and_allowlist(
    dashboard_database: tuple[sessionmaker[Session], TestClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, client = dashboard_database
    monkeypatch.setattr(settings, "quiet_hours_start", "23:00")
    monkeypatch.setattr(settings, "quiet_hours_end", "06:00")
    monkeypatch.setattr(settings, "tool_allowlist", [])
    feed_name = "BBC World"
    headers = {"Authorization": f"Bearer {settings.api_token}"}

    with client:
        response = client.patch(
            "/api/settings",
            headers=headers,
            json={
                "quiet_hours_start": "22:30",
                "feed_enabled": {feed_name: False},
                "tool_allowlist": [],
            },
        )
        readback = client.get("/api/settings", headers=headers)
        invalid = client.patch(
            "/api/settings", headers=headers,
            json={"tool_allowlist": ["not-a-registered-level-three-tool"]},
        )

    assert response.status_code == 200
    assert response.json()["quiet_hours_start"] == "22:30"
    assert response.json()["quiet_hours_end"] == "06:00"
    assert next(item for item in response.json()["feeds"] if item["name"] == feed_name)["enabled"] is False
    assert readback.status_code == 200
    assert next(item for item in readback.json()["feeds"] if item["name"] == feed_name)["enabled"] is False
    assert feed_name in settings_store.disabled_feed_names()
    settings_store.apply_persisted_settings()
    assert settings.quiet_hours_start == "22:30"
    assert invalid.status_code == 422


def test_dashboard_cors_allows_only_localhost_origins(
    dashboard_database: tuple[sessionmaker[Session], TestClient],
) -> None:
    _, client = dashboard_database
    with client:
        allowed = client.options(
            "/api/overview",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        denied = client.options(
            "/api/overview",
            headers={
                "Origin": "http://example.com",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert denied.headers.get("access-control-allow-origin") is None
