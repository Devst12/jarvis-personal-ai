import asyncio
import json
from datetime import datetime, timezone
from typing import Any

import pytest
from app.agents.developer import POPULARITY_NOTICE, find_projects
from app.agents.developer_scoring import repository_is_eligible, score_repository


def _repo(name: str, **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "full_name": name,
        "description": f"Purpose of {name}",
        "url": f"https://github.com/{name}",
        "stars": 1000,
        "forks": 200,
        "language": "Python",
        "license": {"spdx_id": "MIT", "name": "MIT License"},
        "archived": False,
        "pushed_at": "2026-11-01T00:00:00Z",
        "open_issues_count": 10,
        "readme": "# Example\n\nInstall with pip. Usage examples demonstrate setup. " + "x" * 12_000,
        "recent_commits_count": 12,
    }
    values.update(overrides)
    return values


def test_scoring_filters_archive_license_and_old_activity() -> None:
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert repository_is_eligible(_repo("good/project"), now=now)
    assert not repository_is_eligible(_repo("old/project", pushed_at="2025-01-01T00:00:00Z"), now=now)
    assert not repository_is_eligible(_repo("archived/project", archived=True), now=now)
    assert not repository_is_eligible(_repo("unlicensed/project", license=None), now=now)


def test_score_uses_readme_license_issue_health_and_fork_star_ratio() -> None:
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    scored = score_repository(_repo("owner/project"), now=now)
    assert scored is not None
    assert 0 <= scored["score"] <= 100
    assert scored["license"] == "MIT"
    assert scored["readme_quality"] == 25
    assert scored["score_breakdown"]["issue_health"] == 10
    assert scored["score_breakdown"]["fork_star_ratio"] == 10


class FakeLLM:
    def __init__(self) -> None:
        self.calls: list[list[dict[str, str]]] = []

    async def chat(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> str:
        self.calls.append(messages)
        if len(self.calls) == 1:
            return json.dumps(
                {"queries": ["agent frameworks", "agent tools", "agent orchestration"]}
            )
        projects = json.loads(messages[-1]["content"])["finalists"]
        return json.dumps(
            {
                "verdicts": [
                    {
                        "repository": project["name"],
                        "lines": [
                            "Fits the requested development goal.",
                            "README and recent commits provide evidence of active work.",
                            "Verify current dependencies and maintenance needs before adopting.",
                        ],
                    }
                    for project in projects
                ]
            }
        )


class FakeRegistry:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any], str]] = []

    async def run_tool(
        self, name: str, args: dict[str, Any], actor: str
    ) -> dict[str, Any]:
        self.calls.append((name, args, actor))
        if name == "github_search_repos":
            rows = [
                _repo("org/alpha", pushed_at="2026-11-15T00:00:00Z"),
                _repo("org/beta", stars=500, pushed_at="2026-10-15T00:00:00Z"),
                _repo("org/stale", pushed_at="2024-01-01T00:00:00Z"),
                _repo("org/archived", archived=True),
                _repo("org/unlicensed", license=None),
            ]
            data = {"ok": True, "items": rows, "total_count": len(rows)}
        elif name == "github_repo_info":
            data = {"ok": True, **_repo(args["repository"])}
        else:
            data = {"ok": False, "error": "Unexpected tool."}
        return {"ok": True, "status": "completed", "data": data}


def test_find_projects_plans_calls_registered_tools_filters_scores_and_verdicts(
    monkeypatch: Any,
) -> None:
    from app.config import settings

    monkeypatch.setattr(settings, "llm_model_smart", "smart-test")
    llm = FakeLLM()
    registry = FakeRegistry()
    result = asyncio.run(
        find_projects("find useful agent projects", count=2, llm_client=llm, tool_registry=registry)  # type: ignore[arg-type]
    )

    assert len(result["items"]) == 2
    assert result["items"][0]["rank"] == 1
    assert result["items"][0]["verdict"] == [
        "Fits the requested development goal.",
        "README and recent commits provide evidence of active work.",
        "Verify current dependencies and maintenance needs before adopting.",
    ]
    assert result["notice"] == POPULARITY_NOTICE
    assert [name for name, _, _ in registry.calls].count("github_search_repos") == 3
    assert all(name == "github_search_repos" or name == "github_repo_info" for name, _, _ in registry.calls)
    assert all(actor == "developer_agent" for _, _, actor in registry.calls)
    detailed = [args["repository"] for name, args, _ in registry.calls if name == "github_repo_info"]
    assert "org/stale" not in detailed
    assert "org/archived" not in detailed
    assert "org/unlicensed" not in detailed


def test_find_projects_validates_count_and_empty_goal() -> None:
    with pytest.raises(ValueError, match="goal"):
        asyncio.run(find_projects("  ", llm_client=FakeLLM(), tool_registry=FakeRegistry()))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="count"):
        asyncio.run(find_projects("find projects", count=0, llm_client=FakeLLM(), tool_registry=FakeRegistry()))  # type: ignore[arg-type]
