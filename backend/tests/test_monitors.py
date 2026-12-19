from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agents import monitor as monitor_agent
from app.config import outbound_http_slot
from app.db import create_database_engine, init_db
from app.models import Article, Monitor, Notification, Task
from app.notify import events as notify_events
from app.scheduler import engine as scheduler_module
from app.scheduler import tasks as task_runner
from app.scheduler.engine import SchedulerEngine
from app.tools import monitor_tools, registry as registry_module
from app.tools.registry import create_default_registry


@pytest.fixture
def monitor_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    engine = create_database_engine(tmp_path / "monitor-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    for module in (
        monitor_agent,
        monitor_tools,
        registry_module,
        notify_events,
        task_runner,
        scheduler_module,
    ):
        monkeypatch.setattr(module, "SessionLocal", factory)
    yield factory
    engine.dispose()


def _add_monitor(
    factory: sessionmaker[Session], monitor_type: str, target: str,
    params: dict[str, Any] | None = None, last_state: dict[str, Any] | None = None,
    last_checked: datetime | None = None,
) -> int:
    with factory() as session:
        monitor = Monitor(
            monitor_type=monitor_type,
            target=target,
            params=params or {},
            last_state=last_state or {},
            last_checked=last_checked,
            enabled=True,
        )
        session.add(monitor)
        session.commit()
        return monitor.id


def test_website_alerts_after_two_failures_then_once_on_recovery(
    monitor_database: sessionmaker[Session],
) -> None:
    statuses = [404, 404, 404, 200]

    def respond(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(statuses.pop(0), request=_request)

    monitor_id = _add_monitor(monitor_database, "website_up", "https://example.test")
    transport = httpx.MockTransport(respond)

    async def check() -> dict[str, Any]:
        return await monitor_agent.check_monitor(monitor_id, transport=transport)

    first = asyncio.run(check())
    second = asyncio.run(check())
    third = asyncio.run(check())
    recovered = asyncio.run(check())

    assert first["alerts"] == []
    assert second["alerts"][0]["priority"] == "high"
    assert third["alerts"] == []
    assert recovered["alerts"][0]["priority"] == "normal"
    with monitor_database() as session:
        monitor = session.get(Monitor, monitor_id)
        assert monitor is not None
        assert monitor.last_state["state"] == "up"


def test_page_change_sends_one_alert_per_new_hash(
    monitor_database: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = [b"first page", b"first page", b"updated page"]

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=pages.pop(0), request=request)

    monkeypatch.setattr(monitor_agent.trafilatura, "extract", lambda value: value)
    monitor_id = _add_monitor(monitor_database, "page_change", "https://example.test")
    transport = httpx.MockTransport(respond)

    async def check() -> dict[str, Any]:
        return await monitor_agent.check_monitor(monitor_id, transport=transport)

    baseline = asyncio.run(check())
    unchanged = asyncio.run(check())
    changed = asyncio.run(check())

    assert baseline["alerts"] == []
    assert unchanged["alerts"] == []
    assert changed["alerts"][0]["priority"] == "normal"


def test_rss_keywords_alert_once_for_new_matching_articles(
    monitor_database: sessionmaker[Session],
) -> None:
    now = datetime.now(timezone.utc)
    monitor_id = _add_monitor(
        monitor_database,
        "rss_keyword",
        "CVE, security",
        params={"keywords": ["CVE"]},
        last_checked=now - timedelta(minutes=10),
    )
    with monitor_database() as session:
        session.add(
            Article(
                title="CVE-2026-1234 fixed",
                url="https://security.test/advisory",
                source="Security Desk",
                category="cybersecurity",
                fetched_at=now - timedelta(minutes=2),
                meta={},
            )
        )
        session.commit()

    first = asyncio.run(monitor_agent.check_monitor(monitor_id))
    second = asyncio.run(monitor_agent.check_monitor(monitor_id))

    assert len(first["alerts"]) == 1
    assert first["alerts"][0]["priority"] == "normal"
    assert second["alerts"] == []


def test_registered_monitor_tools_create_and_remove_scheduled_tasks(
    monitor_database: sessionmaker[Session],
) -> None:
    scheduler_changes: list[tuple[str, int]] = []
    registry = create_default_registry()
    registry.set_scheduler_change_notifier(
        lambda action, task_id: scheduler_changes.append((action, task_id))
    )

    added = asyncio.run(
        registry.run_tool(
            "add_monitor",
            {"monitor_type": "website_up", "target": "https://example.test"},
            actor="test_user",
        )
    )
    monitor_id = added["data"]["id"]
    task_id = added["data"]["task_id"]

    with monitor_database() as session:
        task = session.get(Task, task_id)
        assert task is not None
        assert task.kind == "monitor"
        assert task.params == {"monitor_id": monitor_id}
        assert task.catch_up is False
    assert scheduler_changes == [("reschedule", task_id)]

    listed = asyncio.run(registry.run_tool("list_monitors", {}, actor="test_user"))
    assert listed["ok"] is True
    assert listed["data"][0]["id"] == monitor_id

    removed = asyncio.run(
        registry.run_tool("remove_monitor", {"monitor_id": monitor_id}, actor="test_user")
    )
    assert removed["ok"] is True
    assert scheduler_changes[-1] == ("remove", task_id)
    with monitor_database() as session:
        assert session.get(Monitor, monitor_id) is None
        assert session.get(Task, task_id) is None


def test_scheduled_monitor_alert_is_persisted_for_notification(
    monitor_database: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monitor_database() as session:
        task = Task(
            name="Test monitor",
            kind="monitor",
            schedule="interval: minutes=5",
            enabled=True,
            catch_up=False,
            params={"monitor_id": 4},
        )
        session.add(task)
        session.commit()
        task_id = task.id

    async def fake_check(_monitor_id: int) -> dict[str, Any]:
        return {
            "changed": True,
            "summary": "Target is down.",
            "alerts": [
                {"priority": "high", "title": "Website down", "body": "Two checks failed."}
            ],
        }

    monkeypatch.setattr(monitor_agent, "check_monitor", fake_check)
    result = asyncio.run(task_runner.run_task(task_id))
    asyncio.run(SchedulerEngine()._handle_task_result(result))

    assert result["status"] == "success"
    with monitor_database() as session:
        alert = session.query(Notification).filter_by(event_type="monitor_alert").one()
        assert alert.priority == "high"
        assert alert.title == "Website down"


def test_http_retries_server_errors_at_most_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, request=request)

    async def no_wait(_delay: float) -> None:
        return None

    monkeypatch.setattr(monitor_agent.asyncio, "sleep", no_wait)
    result, error = asyncio.run(
        monitor_agent._request(
            "https://example.test", httpx.MockTransport(respond), read_body=False
        )
    )

    assert result is not None and result.status_code == 503
    assert error is None
    assert calls == 3


def test_monitor_requests_share_a_five_request_concurrency_limit() -> None:
    async def run_checks() -> int:
        active = 0
        highest = 0

        async def one_request() -> None:
            nonlocal active, highest
            async with outbound_http_slot():
                active += 1
                highest = max(highest, active)
                await asyncio.sleep(0.002)
                active -= 1

        await asyncio.gather(*(one_request() for _ in range(12)))
        return highest

    assert asyncio.run(run_checks()) <= 5
