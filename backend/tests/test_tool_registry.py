import asyncio
from datetime import datetime, timedelta, timezone
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import PendingApproval, ToolLog
from app.tools import registry as registry_module
from app.tools.registry import ToolRegistry, create_default_registry, tool


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


@pytest.fixture
def test_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    from app.db import create_database_engine, init_db

    engine = create_database_engine(tmp_path / "tools-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(registry_module, "SessionLocal", factory)
    yield factory
    engine.dispose()


def make_sensitive_tool(calls: list[str]) -> Callable[[NoArgs], str]:
    @tool(
        name="sample_sensitive",
        description="Test a sensitive action that needs approval.",
        level=4,
        schema=NoArgs,
    )
    def sample_sensitive(_args: NoArgs) -> str:
        calls.append("ran")
        return "action complete"

    return sample_sensitive


def test_level_four_tool_runs_only_after_approval(
    test_database: sessionmaker[Session],
) -> None:
    calls: list[str] = []
    registry = ToolRegistry([make_sensitive_tool(calls)])

    pending = asyncio.run(registry.run_tool("sample_sensitive", {}, actor="test_user"))
    assert pending["status"] == "needs_approval"
    assert calls == []

    approval_id = pending["data"]["approval_id"]
    with test_database() as session:
        approval = session.get(PendingApproval, approval_id)
        assert approval is not None
        assert approval.status == "pending"
        assert session.scalar(select(ToolLog).where(ToolLog.status == "needs_approval"))

    approved = asyncio.run(registry.approve(approval_id, actor="test_user"))
    assert approved["ok"] is True
    assert approved["status"] == "completed"
    assert calls == ["ran"]

    with test_database() as session:
        approval = session.get(PendingApproval, approval_id)
        assert approval is not None
        assert approval.status == "completed"
        assert approval.result_json == approved

    duplicate = asyncio.run(registry.approve(approval_id, actor="test_user"))
    assert duplicate["status"] == "already_reviewed"
    assert calls == ["ran"]


def test_tools_are_filtered_by_level_and_execute_allowlist(
    test_database: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import settings

    calls: list[str] = []

    @tool("read_sample", "Read-only test tool.", 1, NoArgs)
    def read_sample(_args: NoArgs) -> str:
        calls.append("read")
        return "read"

    @tool("execute_sample", "Allowlisted test tool.", 3, NoArgs)
    def execute_sample(_args: NoArgs) -> str:
        calls.append("execute")
        return "execute"

    registry = ToolRegistry([read_sample, execute_sample])
    assert [item["name"] for item in registry.list_tools(max_level=1)] == ["read_sample"]

    monkeypatch.setattr(settings, "tool_allowlist", [])
    denied = asyncio.run(registry.run_tool("execute_sample", {}, actor="test_user"))
    assert denied["status"] == "denied"
    assert calls == []

    monkeypatch.setattr(settings, "tool_allowlist", ["execute_sample"])
    allowed = asyncio.run(registry.run_tool("execute_sample", {}, actor="test_user"))
    assert allowed["status"] == "completed"
    assert calls == ["execute"]


def test_default_tools_include_clock_and_persist_notes(
    test_database: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models import MemoryItem
    from app.tools import builtin

    monkeypatch.setattr(builtin, "SessionLocal", test_database)
    registry = create_default_registry()
    definitions = {item["name"]: item for item in registry.list_tools()}
    assert definitions["current_time"]["level"] == 1
    assert definitions["save_note"]["level"] == 2
    assert definitions["collect_news"]["level"] == 2
    assert definitions["get_briefing"]["level"] == 1

    current_time = asyncio.run(registry.run_tool("current_time", {}, actor="test_user"))
    saved = asyncio.run(
        registry.run_tool(
            "save_note",
            {"title": "Test note", "content": "A saved note."},
            actor="test_user",
        )
    )

    assert current_time["ok"] is True
    assert current_time["data"]
    assert saved["ok"] is True
    with test_database() as session:
        note = session.get(MemoryItem, saved["data"]["id"])
        assert note is not None
        assert note.title == "Test note"
        assert note.content == "A saved note."


def test_level_four_tool_notifies_and_expires_after_24_hours(
    test_database: sessionmaker[Session],
) -> None:
    calls: list[str] = []
    notifications: list[tuple[int, str, dict[str, Any]]] = []

    async def notify(approval_id: int, name: str, args: dict[str, Any]) -> None:
        notifications.append((approval_id, name, args))

    registry = ToolRegistry([make_sensitive_tool(calls)], approval_notifier=notify)
    pending = asyncio.run(registry.run_tool("sample_sensitive", {}, actor="test_user"))
    approval_id = pending["data"]["approval_id"]

    assert notifications == [(approval_id, "sample_sensitive", {})]
    with test_database() as session:
        approval = session.get(PendingApproval, approval_id)
        assert approval is not None and approval.expires_at is not None
        assert approval.expires_at.replace(tzinfo=timezone.utc) >= datetime.now(timezone.utc) + timedelta(hours=23, minutes=59)

    expired_count = registry_module.expire_pending_approvals(
        now=datetime.now(timezone.utc) + timedelta(hours=25)
    )
    assert expired_count == 1
    result = asyncio.run(registry.approve(approval_id, actor="test_user"))
    assert result["status"] == "already_reviewed"
    assert calls == []
