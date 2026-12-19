from __future__ import annotations

import asyncio
import base64
import re
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.tools.github_cache import CachedGitHubResponse
from app.tools.github_http import GitHubClientError, GitHubHTTPClient

RECENT_COMMIT_DAYS = 30
_REPOSITORY_PART = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_LANGUAGE = re.compile(r"^[A-Za-z0-9_+.#-]{1,50}$")


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._http = GitHubHTTPClient(token, transport, sleep, clock)

    async def get_json(
        self,
        path: str,
        params: dict[str, str | int] | None = None,
        refresh: bool = False,
    ) -> CachedGitHubResponse:
        return await self._http.get_json(path, params, refresh)

    async def search_repositories(
        self,
        query: str,
        sort: str = "best_match",
        language: str | None = None,
        per_page: int = 10,
    ) -> dict[str, Any]:
        normalized_query = query.strip()
        if not normalized_query or len(normalized_query) > 256:
            raise GitHubClientError("Search query must be between 1 and 256 characters.")
        if sort not in {"best_match", "stars", "forks", "updated"}:
            raise GitHubClientError("Unsupported repository search sort.")
        if language:
            normalized_language = language.strip()
            if not _LANGUAGE.fullmatch(normalized_language):
                raise GitHubClientError("Language must contain only letters, numbers, or . _ + # -.")
            normalized_query += f" language:{normalized_language}"
        params: dict[str, str | int] = {"q": normalized_query, "per_page": per_page}
        if sort != "best_match":
            params.update(sort=sort, order="desc")
        response = await self.get_json("/search/repositories", params)
        self._require_success(response)
        payload = response.payload
        if not isinstance(payload, dict):
            raise GitHubClientError("GitHub returned an unexpected repository search response.")
        items = payload.get("items", [])
        return {
            "total_count": int(payload.get("total_count", 0)),
            "items": [self._repository_summary(item) for item in items if isinstance(item, dict)],
        }

    async def repo_info(self, repository: str) -> dict[str, Any]:
        owner, repo = self._parse_repository(repository)
        path = f"/repos/{owner}/{repo}"
        response = await self.get_json(path)
        self._require_success(response)
        data = response.payload
        if not isinstance(data, dict):
            raise GitHubClientError("GitHub returned an unexpected repository response.")

        release = await self.latest_release(repository)
        since = (datetime.now(timezone.utc) - timedelta(days=RECENT_COMMIT_DAYS))
        commits = await self.get_json(
            f"{path}/commits",
            {"per_page": 1, "since": since.isoformat(timespec="seconds").replace("+00:00", "Z")},
        )
        self._require_success(commits)
        issues = await self.get_json(
            "/search/issues",
            {"q": f"repo:{owner}/{repo} is:issue is:open", "per_page": 1},
        )
        self._require_success(issues)
        readme = await self.get_json(f"{path}/readme")
        if readme.status_code not in {200, 404}:
            self._require_success(readme)
        issue_count = (
            int(issues.payload.get("total_count", 0))
            if isinstance(issues.payload, dict)
            else 0
        )
        license_data = data.get("license")
        license_info = (
            {
                "key": license_data.get("key"),
                "name": license_data.get("name"),
                "spdx_id": license_data.get("spdx_id"),
            }
            if isinstance(license_data, dict)
            else None
        )
        return {
            "full_name": data.get("full_name"),
            "description": data.get("description"),
            "url": data.get("html_url"),
            "stars": int(data.get("stargazers_count", 0)),
            "forks": int(data.get("forks_count", 0)),
            "language": data.get("language"),
            "license": license_info,
            "archived": bool(data.get("archived", False)),
            "pushed_at": data.get("pushed_at"),
            "open_issues_count": issue_count,
            "recent_commits_count": self._count_pages(commits),
            "recent_commits_period_days": RECENT_COMMIT_DAYS,
            "latest_release": release,
            "readme": self._readme_text(readme),
        }

    async def latest_release(
        self, repository: str, refresh: bool = False
    ) -> dict[str, Any] | None:
        owner, repo = self._parse_repository(repository)
        response = await self.get_json(
            f"/repos/{owner}/{repo}/releases/latest", refresh=refresh
        )
        if response.status_code == 404:
            return None
        self._require_success(response)
        data = response.payload
        if not isinstance(data, dict):
            return None
        return {
            "tag_name": data.get("tag_name"),
            "name": data.get("name"),
            "published_at": data.get("published_at"),
            "url": data.get("html_url"),
            "body": str(data.get("body") or "")[:5000],
        }

    async def activity(
        self, repository: str, since: datetime, refresh: bool = True
    ) -> dict[str, Any]:
        owner, repo = self._parse_repository(repository)
        since_utc = since.replace(tzinfo=timezone.utc) if since.tzinfo is None else since.astimezone(timezone.utc)
        since_text = since_utc.isoformat(timespec="seconds").replace("+00:00", "Z")
        commits = await self.get_json(
            f"/repos/{owner}/{repo}/commits",
            {"per_page": 5, "since": since_text},
            refresh=refresh,
        )
        self._require_success(commits)
        issues = await self.get_json(
            "/search/issues",
            {
                "q": f"repo:{owner}/{repo} is:issue updated:>={since_utc.date().isoformat()}",
                "per_page": 5,
                "sort": "updated",
                "order": "desc",
            },
            refresh=refresh,
        )
        self._require_success(issues)
        commit_rows = commits.payload if isinstance(commits.payload, list) else []
        issue_payload = issues.payload if isinstance(issues.payload, dict) else {}
        issue_rows = issue_payload.get("items", [])
        commit_items = [
            {
                "sha": str(row.get("sha") or "")[:12],
                "message": str((row.get("commit") or {}).get("message") or "").splitlines()[0][:240],
                "url": row.get("html_url"),
            }
            for row in commit_rows
            if isinstance(row, dict) and isinstance(row.get("commit"), dict)
        ]
        issue_items = [
            {
                "number": row.get("number"),
                "title": str(row.get("title") or "")[:240],
                "state": row.get("state"),
                "updated_at": row.get("updated_at"),
                "url": row.get("html_url"),
            }
            for row in issue_rows
            if isinstance(row, dict)
        ] if isinstance(issue_rows, list) else []
        return {
            "repository": f"{owner}/{repo}",
            "since": since_text,
            "commit_count": self._count_pages(commits),
            "commits": commit_items,
            "issue_count": int(issue_payload.get("total_count", 0)),
            "issues": issue_items,
        }

    @staticmethod
    def _require_success(response: CachedGitHubResponse) -> None:
        if response.status_code != 200:
            raise GitHubClientError(f"GitHub returned HTTP {response.status_code}.")

    @staticmethod
    def _parse_repository(repository: str) -> tuple[str, str]:
        parts = repository.strip().removesuffix(".git").split("/")
        if len(parts) != 2 or not all(_REPOSITORY_PART.fullmatch(part) for part in parts):
            raise GitHubClientError("Repository must use owner/repository format.")
        return parts[0], parts[1]

    @staticmethod
    def _repository_summary(data: dict[str, Any]) -> dict[str, Any]:
        license_data = data.get("license")
        return {
            "full_name": data.get("full_name"),
            "description": data.get("description"),
            "url": data.get("html_url"),
            "stars": int(data.get("stargazers_count", 0)),
            "forks": int(data.get("forks_count", 0)),
            "language": data.get("language"),
            "license": license_data.get("spdx_id") if isinstance(license_data, dict) else None,
            "archived": bool(data.get("archived", False)),
            "pushed_at": data.get("pushed_at"),
        }

    @staticmethod
    def _count_pages(response: CachedGitHubResponse) -> int:
        if not isinstance(response.payload, list) or not response.payload:
            return 0
        link = response.link_header or ""
        match = re.search(r"<[^>]+[?&]page=(\d+)[^>]*>;\s*rel=\"last\"", link)
        return int(match.group(1)) if match else len(response.payload)

    @staticmethod
    def _readme_text(response: CachedGitHubResponse) -> str | None:
        if response.status_code == 404 or not isinstance(response.payload, dict):
            return None
        content = response.payload.get("content")
        if not isinstance(content, str) or response.payload.get("encoding") != "base64":
            return None
        try:
            text = base64.b64decode(content).decode("utf-8", errors="replace")
        except (ValueError, TypeError):
            return None
        return text[:20_000]
