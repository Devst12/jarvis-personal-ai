from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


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
