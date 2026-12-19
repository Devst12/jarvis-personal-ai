from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.api import chat as chat_api
from app.db import create_database_engine, init_db

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.api.chat import get_llm_client



@pytest.fixture
def test_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    engine = create_database_engine(tmp_path / "chat-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(chat_api, "SessionLocal", factory)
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


def test_chat_persists_and_uses_conversation_history(test_database: None) -> None:
    fake_llm = StubLLMClient()
    app.dependency_overrides[get_llm_client] = lambda: fake_llm
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    try:
        with TestClient(app) as client:
            first = client.post(
                "/api/chat",
                headers=headers,
                json={"message": "Remember the code word is cobalt.", "source": "api"},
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
