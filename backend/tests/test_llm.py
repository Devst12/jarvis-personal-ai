import asyncio
import json
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.brain.llm import LLMClient, LLMConfigurationError
from app.db import SessionLocal, init_db
from app.models import LLMUsage


def test_chat_sends_openai_compatible_request_and_logs_usage(monkeypatch) -> None:
    from app.config import settings

    monkeypatch.setattr(settings, "llm_base_url", "https://llm.example/v1")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    received: dict[str, Any] = {}

    def respond(request: httpx.Request) -> httpx.Response:
        received["url"] = str(request.url)
        received["body"] = request.read().decode("utf-8")
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "choices": [{"message": {"content": "Hello."}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
            },
        )

    init_db()
    client = LLMClient(transport=httpx.MockTransport(respond))
    result = asyncio.run(
        client.chat([{"role": "user", "content": "Say hello."}], model="test-model")
    )

    assert result == "Hello."
    assert received["url"].endswith("/chat/completions")
    assert json.loads(received["body"])["model"] == "test-model"
    with SessionLocal() as session:
        usage = session.scalar(
            select(LLMUsage)
            .where(LLMUsage.model == "test-model")
            .order_by(LLMUsage.id.desc())
        )
    assert usage is not None
    assert usage.total_tokens == 5


def test_missing_provider_configuration_has_clear_error(monkeypatch) -> None:
    from app.brain import llm

    monkeypatch.setattr(llm.settings, "llm_base_url", None)
    monkeypatch.setattr(llm.settings, "llm_api_key", None)

    with pytest.raises(LLMConfigurationError, match="LLM_BASE_URL and LLM_API_KEY"):
        asyncio.run(LLMClient().chat([{"role": "user", "content": "Hello"}]))