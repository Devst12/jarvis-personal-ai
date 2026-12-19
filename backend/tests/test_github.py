import asyncio
import base64
import json
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db import create_database_engine, init_db
from app.models import GitHubCache
from app.tools import github_cache
from app.tools.github import GitHubClient, GitHubClientError


@pytest.fixture
def github_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    engine = create_database_engine(tmp_path / "github-test.db")
    init_db(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(github_cache, "SessionLocal", factory)
    yield factory
    engine.dispose()


def _response(request: httpx.Request, payload: Any, **kwargs: Any) -> httpx.Response:
    return httpx.Response(
        200,
        json=payload,
        headers={"X-RateLimit-Remaining": "50", **kwargs.pop("headers", {})},
        request=request,
        **kwargs,
    )


def test_search_filters_language_sorts_and_caches(
    github_database: sessionmaker[Session],
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _response(
            request,
            {
                "total_count": 1,
                "items": [
                    {
                        "full_name": "owner/agent",
                        "description": "An agent framework",
                        "html_url": "https://github.com/owner/agent",
                        "stargazers_count": 42,
                        "forks_count": 7,
                        "language": "Python",
                        "license": {"spdx_id": "MIT"},
                        "archived": False,
                        "pushed_at": "2026-12-01T00:00:00Z",
                    }
                ],
            },
        )

    client = GitHubClient(
        token="test-token", transport=httpx.MockTransport(handler)
    )
    first, second = asyncio.run(
        _search_twice(client)
    )

    assert first == second
    assert len(seen) == 1
    assert "q=agents+language%3APython" in str(seen[0].url)
    assert "sort=stars" in str(seen[0].url)
    assert seen[0].headers["Authorization"] == "Bearer test-token"
    assert first["items"][0]["stars"] == 42


async def _search_twice(client: GitHubClient) -> tuple[dict[str, Any], dict[str, Any]]:
    first = await client.search_repositories("agents", "stars", "Python")
    second = await client.search_repositories("agents", "stars", "Python")
    return first, second


def test_repo_info_reads_metadata_activity_readme_and_license(
    github_database: sessionmaker[Session],
) -> None:
    calls: list[str] = []
    readme = base64.b64encode(b"# Project\nInstructions").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/repos/acme/project":
            payload = {
                "full_name": "acme/project",
                "description": "Example project",
                "html_url": "https://github.com/acme/project",
                "stargazers_count": 100,
                "forks_count": 10,
                "language": "Python",
                "license": {"key": "mit", "name": "MIT License", "spdx_id": "MIT"},
                "archived": False,
                "pushed_at": "2026-12-01T00:00:00Z",
            }
        elif request.url.path.endswith("/releases/latest"):
            payload = {"tag_name": "v2.0", "name": "Version 2", "html_url": "https://github.com/acme/project/releases/v2.0", "body": "Notes"}
        elif request.url.path.endswith("/commits"):
            return _response(
                request,
                [{"sha": "abc"}],
                headers={"Link": '<https://api.github.com/next?page=8>; rel="last"'},
            )
        elif request.url.path == "/search/issues":
            payload = {"total_count": 12, "items": []}
        elif request.url.path.endswith("/readme"):
            payload = {"encoding": "base64", "content": readme}
        else:
            return httpx.Response(404, json={}, request=request)
        return _response(request, payload)

    result = asyncio.run(
        GitHubClient(transport=httpx.MockTransport(handler)).repo_info("acme/project")
    )

    assert result["stars"] == 100
    assert result["open_issues_count"] == 12
    assert result["recent_commits_count"] == 8
    assert result["license"]["spdx_id"] == "MIT"
    assert result["readme"] == "# Project\nInstructions"
    assert result["latest_release"]["tag_name"] == "v2.0"
    assert len(calls) == 5


def test_latest_release_missing_returns_none_and_invalid_repo_is_rejected(
    github_database: sessionmaker[Session],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"}, request=request)

    client = GitHubClient(transport=httpx.MockTransport(handler))
    assert asyncio.run(client.latest_release("owner/no-release")) is None
    with pytest.raises(GitHubClientError, match="owner/repository"):
        asyncio.run(client.repo_info("https://github.com/owner/repo"))


def test_transient_server_error_retries_twice_then_succeeds(
    github_database: sessionmaker[Session],
) -> None:
    attempts = 0

    async def no_wait(_seconds: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503, json={}, request=request)
        return _response(request, {"total_count": 0, "items": []})

    client = GitHubClient(
        transport=httpx.MockTransport(handler), sleep=no_wait
    )
    assert asyncio.run(client.search_repositories("something"))["total_count"] == 0
    assert attempts == 3


def test_rate_limit_near_zero_fails_without_waiting_for_a_long_reset(
    github_database: sessionmaker[Session],
) -> None:
    async def no_wait(_seconds: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"message": "rate limit"},
            headers={
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": "2000",
            },
            request=request,
        )

    client = GitHubClient(
        transport=httpx.MockTransport(handler),
        sleep=no_wait,
        clock=lambda: 1000,
    )
    with pytest.raises(GitHubClientError, match="rate limit is exhausted"):
        asyncio.run(client.search_repositories("something"))


def test_cache_expires_after_one_hour(
    github_database: sessionmaker[Session],
) -> None:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    github_cache.store_response(
        "test", 200, {"value": 1}, None, now=start
    )
    assert github_cache.get_cached_response("test", now=start + timedelta(minutes=59))
    assert github_cache.get_cached_response("test", now=start + timedelta(hours=1)) is None
    with github_database() as session:
        assert session.query(GitHubCache).count() == 0


def test_github_tools_are_registered_as_read_only() -> None:
    from app.tools.registry import create_default_registry

    tools = {item["name"]: item for item in create_default_registry().list_tools()}
    assert {
        "github_search_repos",
        "github_repo_info",
        "github_latest_release",
    } <= set(tools)
    assert all(tools[name]["level"] == 1 for name in tools if name.startswith("github_"))
