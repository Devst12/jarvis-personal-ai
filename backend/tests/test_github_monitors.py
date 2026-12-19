from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.agents import monitor as monitor_agent
from app.db import create_database_engine, init_db
from app.models import Monitor


@pytest.fixture
def monitor_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    engine = create_database_engine(tmp_path / "github-monitor-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(monitor_agent, "SessionLocal", factory)
    yield factory
    engine.dispose()


def _add_monitor(
    factory: sessionmaker[Session], monitor_type: str, params: dict[str, Any] | None = None
) -> int:
    with factory() as session:
        monitor = Monitor(
            monitor_type=monitor_type,
            target="owner/project",
            params=params or {},
            last_state={},
            enabled=True,
        )
        session.add(monitor)
        session.commit()
        return monitor.id


def test_release_monitor_alerts_once_for_a_new_tag(
    monitor_database: sessionmaker[Session],
) -> None:
    monitor_id = _add_monitor(monitor_database, "github_release")

    class Registry:
        async def run_tool(self, name: str, args: dict[str, Any], actor: str) -> dict[str, Any]:
            assert (name, actor) == ("github_latest_release", "monitor_agent")
            assert args == {"repository": "owner/project", "refresh": True}
            return {
                "ok": True,
                "data": {
                    "ok": True,
                    "release": {
                        "tag_name": "v2.0.0",
                        "name": "Version 2",
                        "url": "https://github.test/owner/project/releases/tag/v2.0.0",
                        "body": "Adds feature X.",
                    },
                },
            }

    class LLM:
        async def chat(self, messages: list[dict[str, str]], **kwargs: Any) -> str:
            return "Adds feature X."

    first = asyncio.run(
        monitor_agent.check_monitor(monitor_id, tool_registry=Registry(), llm_client=LLM())
    )
    second = asyncio.run(
        monitor_agent.check_monitor(monitor_id, tool_registry=Registry(), llm_client=LLM())
    )

    assert len(first["alerts"]) == 1
    assert "v2.0.0" in first["alerts"][0]["body"]
    assert "https://github.test/owner/project/releases/tag/v2.0.0" in first["alerts"][0]["body"]
    assert second["alerts"] == []
    with monitor_database() as session:
        monitor = session.get(Monitor, monitor_id)
        assert monitor is not None
        assert monitor.last_state["tag"] == "v2.0.0"


def test_activity_monitor_holds_events_until_threshold(
    monitor_database: sessionmaker[Session],
) -> None:
    monitor_id = _add_monitor(
        monitor_database,
        "github_activity",
        {"threshold": 2, "check_interval_minutes": 5},
    )

    class Registry:
        calls = 0

        async def run_tool(self, name: str, args: dict[str, Any], actor: str) -> dict[str, Any]:
            assert (name, actor) == ("github_activity", "monitor_agent")
            self.calls += 1
            commits = [{"sha": "a1", "message": "First change", "url": "https://github.test/1"}]
            if self.calls > 1:
                commits.append({"sha": "b2", "message": "Second change", "url": "https://github.test/2"})
            return {"ok": True, "data": {"ok": True, "commits": commits, "issues": []}}

    registry = Registry()
    first = asyncio.run(monitor_agent.check_monitor(monitor_id, tool_registry=registry))
    second = asyncio.run(monitor_agent.check_monitor(monitor_id, tool_registry=registry))

    assert first["alerts"] == []
    assert len(second["alerts"]) == 1
    assert "First change" in second["alerts"][0]["body"]
    assert "Second change" in second["alerts"][0]["body"]
