import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.api import chat as chat_api
from app.api.chat import get_llm_client
from app.config import settings
from app.db import create_database_engine, init_db
from app.main import app
from app.memory import store
from app.tools import builtin, registry as registry_module


@pytest.fixture
def test_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    engine = create_database_engine(tmp_path / "chat-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(chat_api, "SessionLocal", factory)
    monkeypatch.setattr(registry_module, "SessionLocal", factory)
    monkeypatch.setattr(builtin, "SessionLocal", factory)
    monkeypatch.setattr(store, "SessionLocal", factory)
    yield
    engine.dispose()


class StubLLMClient:
    def __init__(self) -> None:
        self.calls: list[list[dict[str, Any]]] = []

    async def chat(
        self, messages: list[dict[str, Any]], temperature: float = 0.3
    ) -> str:
        self.calls.append(messages)
        previous_text = " ".join(item["content"] for item in messages[:-1])
        current_text = messages[-1]["content"]
        if "code word" in current_text.lower() and "cobalt" in previous_text.lower():
            return "The code word is cobalt."
        return "I will remember that."


class ToolPlannerStub:
    async def chat(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> str:
        if json_mode:
            return json.dumps(
                {
                    "goal": "Get the current time.",
                    "steps": [
                        {"tool": "current_time", "args": {}, "purpose": "Read local time."}
                    ],
                    "needs_clarification": False,
                    "question": None,
                }
            )
        return "The current local time is available."


class MemoryAwareStub:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    async def chat(
        self, messages: list[dict[str, Any]], temperature: float = 0.3
    ) -> str:
        self.messages = messages
        return "You prefer Next.js."


class FastAnswerStub:
    def __init__(self) -> None:
        self.calls: list[list[dict[str, Any]]] = []

    async def chat(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> str:
        self.calls.append(messages)
        return "Current answer."


def test_chat_persists_and_uses_conversation_history(test_database: None) -> None:
    fake_llm = StubLLMClient()
    app.dependency_overrides[get_llm_client] = lambda: fake_llm
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    try:
        with TestClient(app) as client:
            first = client.post(
                "/api/chat",
                headers=headers,
                json={
                    "message": "The code word for this conversation is cobalt.",
                    "source": "api",
                },
            )
            assert first.status_code == 200
            conversation_id = first.json()["conversation_id"]

            second = client.post(
                "/api/chat",
                headers=headers,
                json={
                    "conversation_id": conversation_id,
                    "message": "What was the code word?",
                    "source": "dashboard",
                },
            )
            assert second.status_code == 200
            assert second.json()["conversation_id"] == conversation_id
            assert "cobalt" in second.json()["reply"].lower()

            conversations = client.get("/api/conversations", headers=headers)
            details = client.get(
                f"/api/conversations/{conversation_id}", headers=headers
            )

        assert conversations.status_code == 200
        assert any(item["id"] == conversation_id for item in conversations.json())
        assert details.status_code == 200
        stored_messages = details.json()["messages"]
        assert [message["role"] for message in stored_messages] == [
            "user",
            "assistant",
            "user",
            "assistant",
        ]
        assert any("cobalt" in item["content"].lower() for item in fake_llm.calls[1][:-1])
    finally:
        app.dependency_overrides.pop(get_llm_client, None)


def test_chat_rejects_unknown_conversation(test_database: None) -> None:
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    with TestClient(app) as client:
        response = client.post(
            "/api/chat",
            headers=headers,
            json={"conversation_id": 987654321, "message": "Hello", "source": "api"},
        )

    assert response.status_code == 404


def test_chat_stores_plan_and_tool_results_in_message_meta(test_database: None) -> None:
    app.dependency_overrides[get_llm_client] = lambda: ToolPlannerStub()
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/chat",
                headers=headers,
                json={"message": "What time is it?", "source": "api"},
            )
            assert response.status_code == 200
            conversation_id = response.json()["conversation_id"]
            detail = client.get(
                f"/api/conversations/{conversation_id}", headers=headers
            )

        stored_user_message = detail.json()["messages"][0]
        assert stored_user_message["meta"]["plan"]["steps"][0]["tool"] == "current_time"
        tool_result = stored_user_message["meta"]["tool_results"][0]
        assert tool_result["result"]["status"] == "completed"
    finally:
        app.dependency_overrides.pop(get_llm_client, None)


def test_chat_adds_only_matching_memory_to_prompt(test_database: None) -> None:
    store.add(
        "preference",
        "Frontend framework",
        "I prefer Next.js for dashboard projects.",
        ["web"],
    )
    fake_llm = MemoryAwareStub()
    app.dependency_overrides[get_llm_client] = lambda: fake_llm
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/chat",
                headers=headers,
                json={"message": "What framework do I prefer?", "source": "api"},
            )

        assert response.status_code == 200
        assert response.json()["reply"] == "You prefer Next.js."
        assert fake_llm.messages[0]["content"] == chat_api._system_prompt()
        assert "Relevant saved memories" in fake_llm.messages[1]["content"]
        assert "Next.js" in fake_llm.messages[1]["content"]
    finally:
        app.dependency_overrides.pop(get_llm_client, None)


def test_fast_news_question_skips_planner_and_uses_one_model_call(
    test_database: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_llm = FastAnswerStub()
    app.dependency_overrides[get_llm_client] = lambda: fake_llm
    monkeypatch.setattr(
        chat_api,
        "answer_fast",
        lambda _question, _messages, _llm, **_kwargs: _fake_fast_answer(),
    )
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/chat",
                headers=headers,
                json={"message": "What is the latest AI news?", "source": "telegram"},
            )

        assert response.status_code == 200
        assert response.json()["reply"] == "A fast answer."
        assert fake_llm.calls == []
    finally:
        app.dependency_overrides.pop(get_llm_client, None)


async def _fake_fast_answer() -> tuple[str, list[object]]:
    return "A fast answer.", []
