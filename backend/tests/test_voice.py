from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.agents import reporting
from app.agents.reporting import spoken_script
from app.api import chat as chat_api
from app.api import news as news_api
from app.brain.planner import PlanExecution, PlanStep, ToolPlan
from app.config import settings
from app.db import create_database_engine, init_db
from app.main import app
from app.memory import store
from app.tools import builtin, registry as registry_module
from app.tools.registry import ToolRegistry


@pytest.fixture
def voice_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker]:
    engine = create_database_engine(tmp_path / "voice-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(chat_api, "SessionLocal", factory)
    monkeypatch.setattr(news_api, "SessionLocal", factory)
    monkeypatch.setattr(registry_module, "SessionLocal", factory)
    monkeypatch.setattr(builtin, "SessionLocal", factory)
    monkeypatch.setattr(store, "SessionLocal", factory)
    monkeypatch.setattr(reporting, "SessionLocal", factory)
    yield factory
    engine.dispose()


def test_spoken_script_removes_markdown_and_links() -> None:
    markdown = (
        "# JARVIS Daily Briefing — 2026-12-20\n"
        "Generated: 2026-12-20 09:00 NPT\n\n"
        "## Top 3 today\n"
        "- [Big story](https://example.test/a) — Importance 5/5 · A summary here "
        "(2026-12-20 08:00, Source)\n\n"
        "## Collection stats\n"
        "- Articles collected: 12\n"
        "- Duplicate articles linked: 3\n"
        "- Items scored: 9\n"
    )
    script = spoken_script(markdown)
    assert "#" not in script
    assert "](" not in script
    assert "Big story" in script
    assert "Articles collected" not in script
    assert script.startswith("Here is your latest JARVIS briefing.")


def test_spoken_script_truncates_to_a_spoken_length() -> None:
    markdown = "## Top 3 today\n" + "- " + "word " * 500
    script = spoken_script(markdown, max_words=60)
    assert "The full briefing is available in the dashboard." in script
    assert len(script.split()) <= 80


def test_is_affirmative_allows_common_yes_phrases() -> None:
    assert chat_api._is_affirmative("yes")
    assert chat_api._is_affirmative("Yes, do it")
    assert chat_api._is_affirmative("sure")
    assert not chat_api._is_affirmative("no")
    assert not chat_api._is_affirmative("maybe later")


def test_voice_confirmation_text_repeats_the_goal() -> None:
    plan = ToolPlan(
        goal="delete the old notes",
        steps=[PlanStep(tool="danger_delete", args={}, purpose="Remove them.")],
        needs_clarification=False,
        question=None,
    )
    text = chat_api._voice_confirmation_text(plan)
    assert "delete the old notes" in text
    assert "confirm" in text.lower()


def test_spoken_briefing_endpoint_requires_a_briefing(voice_database: sessionmaker) -> None:
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    response = client.post("/api/briefings/spoken", headers=headers)
    assert response.status_code == 404


def test_spoken_briefing_endpoint_reads_the_latest_briefing(
    voice_database: sessionmaker,
) -> None:
    from app.models import Report

    with voice_database() as session:
        session.add(
            Report(
                title="Daily briefing 2026-12-20",
                kind="daily_briefing",
                body_markdown=(
                    "## Top 3 today\n"
                    "- [Story one](https://example.test/1) — A spoken summary.\n"
                ),
                created_at=datetime.now(timezone.utc),
                meta={},
            )
        )
        session.commit()

    client = TestClient(app)
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    response = client.post("/api/briefings/spoken", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert "Story one" in body["script"]
    assert "](" not in body["script"]
    assert body["estimated_seconds"] > 0


def test_voice_chat_asks_before_running_a_level_four_action(
    voice_database: sessionmaker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = ToolPlan(
        goal="delete the old notes",
        steps=[PlanStep(tool="danger_delete", args={}, purpose="Remove them.")],
        needs_clarification=False,
        question=None,
    )
    executed: list[str] = []

    async def stub_build_plan(*args: Any, **kwargs: Any) -> ToolPlan:
        return plan

    async def stub_execute_plan(
        plan_arg: ToolPlan,
        *args: Any,
        **kwargs: Any,
    ) -> PlanExecution:
        executed.append(plan_arg.goal)
        return PlanExecution(
            reply="Done.",
            metadata={"plan": plan_arg.model_dump(mode="json"), "tool_results": []},
        )

    monkeypatch.setattr(chat_api, "build_plan", stub_build_plan)
    monkeypatch.setattr(chat_api, "execute_plan", stub_execute_plan)
    monkeypatch.setattr(
        ToolRegistry,
        "get_tool",
        lambda self, name: SimpleNamespace(level=4),
    )
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    with TestClient(app) as client:
        first = client.post(
            "/api/chat",
            headers=headers,
            json={"message": "delete the old notes", "source": "voice"},
        )
        assert first.status_code == 200
        first_body = first.json()
        assert first_body["requires_confirmation"] is True
        assert "confirm" in first_body["reply"].lower()
        assert executed == []

        second = client.post(
            "/api/chat",
            headers=headers,
            json={
                "conversation_id": first_body["conversation_id"],
                "message": "yes",
                "source": "voice",
            },
        )
        assert second.status_code == 200
        assert second.json()["requires_confirmation"] is False
        assert executed == ["delete the old notes"]