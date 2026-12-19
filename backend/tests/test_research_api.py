from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.agents import research_state
from app.api import research as research_api
from app.db import create_database_engine, init_db
from app.models import Report, ResearchJob


class FakeRunner:
    def __init__(self) -> None:
        self.started: tuple[str, str, int | None] | None = None

    def start(
        self, topic: str, depth: str, previous_report_id: int | None = None
    ) -> dict[str, int | str]:
        self.started = (topic, depth, previous_report_id)
        return {"job_id": 17, "status": "running"}


@pytest.fixture
def research_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, sessionmaker[Session], FakeRunner]]:
    engine = create_database_engine(tmp_path / "research-api-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(research_api, "SessionLocal", factory)
    monkeypatch.setattr(research_state, "SessionLocal", factory)
    app = FastAPI()
    app.include_router(research_api.router, prefix="/api")
    runner = FakeRunner()
    app.state.research_runner = runner
    with TestClient(app) as client:
        yield client, factory, runner
    engine.dispose()


def test_research_endpoints_start_track_and_list_reports(
    research_client: tuple[TestClient, sessionmaker[Session], FakeRunner],
) -> None:
    client, factory, runner = research_client
    with factory() as session:
        report = Report(
            title="Existing report",
            kind="research",
            body_markdown="# Existing report",
            meta={"file": "data/reports/existing.md"},
        )
        session.add(report)
        session.commit()
        report_id = report.id

    started = client.post(
        "/api/research",
        json={
            "topic": "  Next   research question  ",
            "depth": "deep",
            "previous_report_id": report_id,
        },
    )
    assert started.status_code == 202
    assert started.json() == {"job_id": 17, "status": "running"}
    assert runner.started == ("Next research question", "deep", report_id)

    listed = client.get("/api/reports?kind=research")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == report_id
    assert listed.json()["items"][0]["file"] == "data/reports/existing.md"

    detail = client.get(f"/api/reports/{report_id}")
    assert detail.status_code == 200
    assert detail.json()["markdown"] == "# Existing report"

    with factory() as session:
        session.add(
            ResearchJob(
                topic="Active research", depth="normal", status="running",
                stage="collect_sources", progress=45,
            )
        )
        session.commit()
    jobs = client.get("/api/research/jobs?status=running&limit=10&offset=0")
    assert jobs.status_code == 200
    assert jobs.json()["items"][0]["topic"] == "Active research"
    assert jobs.json()["items"][0]["progress"] == 45


def test_start_rejects_missing_previous_report(
    research_client: tuple[TestClient, sessionmaker[Session], FakeRunner],
) -> None:
    client, _, _ = research_client
    response = client.post(
        "/api/research",
        json={"topic": "Continue this", "previous_report_id": 999},
    )
    assert response.status_code == 404
