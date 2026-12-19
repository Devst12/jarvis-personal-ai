from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db import create_database_engine, init_db
from app.models import MemoryItem, Monitor, Report
from app.agents import developer_reporting


@pytest.fixture
def reporting_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    engine = create_database_engine(tmp_path / "developer-reporting.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(developer_reporting, "SessionLocal", factory)
    monkeypatch.setattr(developer_reporting, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(developer_reporting.settings, "data_dir", tmp_path / "data")
    yield factory
    engine.dispose()


def test_weekly_discovery_uses_preferences_and_skips_prior_recommendations(
    reporting_database: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch,
) -> None:
    with reporting_database() as session:
        session.add(
            MemoryItem(
                kind="preference",
                title="Developer interests",
                content="Python automation\nReact dashboards",
                tags=["developer_goal"],
            )
        )
        session.add(
            Report(
                title="Earlier picks",
                kind="developer_discovery",
                body_markdown="Earlier report",
                meta={"recommended_repositories": ["owner/old-tool"]},
            )
        )
        session.commit()

    seen: list[tuple[str, set[str]]] = []

    async def fake_find_projects(
        goal: str,
        count: int,
        llm_client: object,
        tool_registry: object,
        excluded_repositories: set[str],
    ) -> dict[str, Any]:
        seen.append((goal, set(excluded_repositories)))
        name = next(
            repository
            for repository in (
                "owner/new-tool", "owner/second-tool", "owner/third-tool", "owner/fourth-tool"
            )
            if repository not in excluded_repositories
        )
        return {
            "items": [
                {
                    "name": name,
                    "score": 80,
                    "purpose": f"Useful for {goal}",
                    "stars": 250,
                    "last_push": "2026-12-18",
                    "license": "MIT",
                    "url": f"https://github.test/{name}",
                    "verdict": ["Fits the goal."],
                }
            ]
        }

    monkeypatch.setattr(developer_reporting, "find_projects", fake_find_projects)
    first = asyncio.run(developer_reporting.build_developer_discovery_report(object(), object()))
    second = asyncio.run(developer_reporting.build_developer_discovery_report(object(), object()))

    assert [goal for goal, _ in seen[:2]] == ["Python automation", "React dashboards"]
    assert "owner/old-tool" in seen[0][1]
    assert first["report_id"] != second["report_id"]
    with reporting_database() as session:
        reports = session.query(Report).filter_by(kind="developer_discovery").order_by(Report.id).all()
        assert reports[1].meta["recommended_repositories"] == ["owner/new-tool", "owner/second-tool"]
        assert reports[2].meta["recommended_repositories"] == ["owner/third-tool", "owner/fourth-tool"]


def test_framework_updates_report_reads_watched_repositories(
    reporting_database: sessionmaker[Session],
) -> None:
    with reporting_database() as session:
        session.add(
            Monitor(
                monitor_type="github_release",
                target="owner/framework",
                params={},
                last_state={},
                enabled=True,
            )
        )
        session.add(
            Monitor(
                monitor_type="github_activity",
                target="owner/framework",
                params={},
                last_state={},
                enabled=True,
            )
        )
        session.commit()

    class Registry:
        async def run_tool(self, name: str, args: dict[str, Any], actor: str) -> dict[str, Any]:
            assert actor == "developer_report_agent"
            if name == "github_latest_release":
                return {
                    "ok": True,
                    "data": {
                        "ok": True,
                        "release": {"tag_name": "v3.1.0", "url": "https://github.test/release"},
                    },
                }
            assert name == "github_activity"
            return {
                "ok": True,
                "data": {
                    "ok": True,
                    "commits": [{"message": "Improved rendering", "url": "https://github.test/commit"}],
                    "issues": [],
                },
            }

    result = asyncio.run(
        developer_reporting.build_framework_updates_report(
            Registry(), datetime(2026, 12, 19, tzinfo=timezone.utc)
        )
    )

    with reporting_database() as session:
        report = session.get(Report, result["report_id"])
        assert report is not None
        assert report.body_markdown.count("## owner/framework") == 1
        assert "v3.1.0" in report.body_markdown
        assert "Improved rendering" in report.body_markdown
    assert result["notification"]["title"] == "Weekly framework updates"
