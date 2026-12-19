from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.api import memory as memory_api
from app.config import settings
from app.db import create_database_engine, init_db
from app.main import app


@pytest.fixture
def api_memory_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    engine = create_database_engine(tmp_path / "memory-api-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(memory_api.store, "SessionLocal", factory)
    yield
    engine.dispose()


def test_memory_api_crud_and_search(api_memory_database: None) -> None:
    headers = {"Authorization": f"Bearer {settings.api_token}"}
    payload = {
        "kind": "preference",
        "title": "Frontend framework",
        "content": "I prefer Next.js for dashboard projects.",
        "tags": ["web"],
    }
    with TestClient(app) as client:
        assert client.get("/api/memory").status_code == 401
        created = client.post("/api/memory", headers=headers, json=payload)
        assert created.status_code == 201
        memory_id = created.json()["id"]

        found = client.get(
            "/api/memory/search",
            headers=headers,
            params={"q": "Next.js framework"},
        )
        listed = client.get(
            "/api/memory",
            headers=headers,
            params={"kind": "preference"},
        )
        changed = client.put(
            f"/api/memory/{memory_id}",
            headers=headers,
            json={
                **payload,
                "title": "Updated framework",
                "content": "I prefer React for dashboard projects.",
            },
        )
        old_search = client.get(
            "/api/memory/search", headers=headers, params={"q": "Next.js"}
        )
        new_search = client.get(
            "/api/memory/search", headers=headers, params={"q": "React"}
        )
        removed = client.delete(f"/api/memory/{memory_id}", headers=headers)
        missing = client.delete(f"/api/memory/{memory_id}", headers=headers)

    assert found.status_code == 200
    assert found.json()[0]["id"] == memory_id
    assert listed.status_code == 200
    assert any(item["id"] == memory_id for item in listed.json())
    assert changed.status_code == 200
    assert changed.json()["title"] == "Updated framework"
    assert old_search.json() == []
    assert new_search.json()[0]["id"] == memory_id
    assert removed.status_code == 204
    assert missing.status_code == 404
