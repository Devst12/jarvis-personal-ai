import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session, sessionmaker

from app.api import tools as tools_api
from app.config import settings
from app.db import create_database_engine, init_db
from app.main import app
from app.tools import registry as registry_module
from app.tools.registry import ToolRegistry, tool
from app.api.tools import get_tool_registry


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


@pytest.fixture
def approval_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    engine = create_database_engine(tmp_path / "approval-api-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(registry_module, "SessionLocal", factory)
    monkeypatch.setattr(tools_api, "SessionLocal", factory)
    yield
    engine.dispose()


def test_approval_api_lists_and_executes_sensitive_action(
    approval_database: None,
) -> None:
    calls: list[str] = []

    @tool("api_sensitive", "Test approval API action.", 4, NoArgs)
    def api_sensitive(_args: NoArgs) -> str:
        calls.append("ran")
        return "approved"

    headers = {"Authorization": f"Bearer {settings.api_token}"}
    with TestClient(app) as client:
        registry: ToolRegistry = client.app.state.tool_registry
        registry.register_function(api_sensitive)

        assert client.get("/api/tools").status_code == 401
        tools = client.get("/api/tools", headers=headers)
        assert tools.status_code == 200
        tool_names = {item["name"] for item in tools.json()}
        assert {"current_time", "save_note", "api_sensitive"}.issubset(tool_names)

        pending = asyncio.run(registry.run_tool("api_sensitive", {}, actor="test_user"))
        assert pending["status"] == "needs_approval"
        approval_id = pending["data"]["approval_id"]
        assert calls == []

        approvals = client.get("/api/approvals", headers=headers)
        assert approvals.status_code == 200
        assert any(item["id"] == approval_id for item in approvals.json())

        response = client.post(
            f"/api/approvals/{approval_id}/approve", headers=headers
        )

    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert calls == ["ran"]
