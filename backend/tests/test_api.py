import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.notify.telegram import TelegramBot


@pytest.fixture(autouse=True)
def disable_real_telegram(monkeypatch: pytest.MonkeyPatch) -> None:
    async def disabled_start(_self: TelegramBot) -> bool:
        return False

    async def disabled_stop(_self: TelegramBot) -> None:
        return None

    monkeypatch.setattr(TelegramBot, "start", disabled_start)
    monkeypatch.setattr(TelegramBot, "stop", disabled_stop)


def test_health_is_public_and_reports_database() -> None:
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database_ok"] is True
    assert body["version"]
    assert body["utc_time"]
    assert body["uptime_seconds"] >= 0


def test_ping_requires_valid_bearer_token() -> None:
    with TestClient(app) as client:
        missing_token = client.get("/api/ping")
        valid_token = client.get(
            "/api/ping", headers={"Authorization": f"Bearer {settings.api_token}"}
        )

    assert missing_token.status_code == 401
    assert valid_token.status_code == 200
    assert valid_token.json() == {"ok": True}


def test_start_research_tool_is_registered_for_chat() -> None:
    with TestClient(app) as client:
        response = client.get(
            "/api/tools",
            headers={"Authorization": f"Bearer {settings.api_token}"},
        )

    assert response.status_code == 200
    tools = {item["name"]: item for item in response.json()}
    assert tools["start_research"]["level"] == 2
