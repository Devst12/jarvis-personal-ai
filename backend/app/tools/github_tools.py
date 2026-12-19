from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.tools.github import GitHubClient, GitHubClientError
from app.tools.registry import ToolFunction, tool


class GitHubSearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=256)
    sort: Literal["best_match", "stars", "forks", "updated"] = "best_match"
    language: str | None = Field(default=None, max_length=50)


class GitHubRepositoryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository: str = Field(min_length=3, max_length=204)


class GitHubReleaseArgs(GitHubRepositoryArgs):
    refresh: bool = False


class GitHubActivityArgs(GitHubRepositoryArgs):
    since: str = Field(min_length=20, max_length=40)


def _error(exc: GitHubClientError) -> dict[str, object]:
    return {"ok": False, "error": str(exc)}


@tool(
    name="github_search_repos",
    description="Search GitHub repositories by query, sort order, and optional language.",
    level=1,
    schema=GitHubSearchArgs,
)
async def github_search_repos(args: GitHubSearchArgs) -> dict[str, object]:
    try:
        result = await GitHubClient().search_repositories(
            args.query, args.sort, args.language
        )
        return {"ok": True, **result}
    except GitHubClientError as exc:
        return _error(exc)


@tool(
    name="github_repo_info",
    description="Read GitHub repository details, recent activity, open issues, README, license, and release.",
    level=1,
    schema=GitHubRepositoryArgs,
)
async def github_repo_info(args: GitHubRepositoryArgs) -> dict[str, object]:
    try:
        return {"ok": True, **await GitHubClient().repo_info(args.repository)}
    except GitHubClientError as exc:
        return _error(exc)


@tool(
    name="github_latest_release",
    description="Read the latest published GitHub release for owner/repository.",
    level=1,
    schema=GitHubReleaseArgs,
)
async def github_latest_release(args: GitHubReleaseArgs) -> dict[str, object]:
    try:
        release = await GitHubClient().latest_release(args.repository, args.refresh)
        return {"ok": True, "repository": args.repository, "release": release}
    except GitHubClientError as exc:
        return _error(exc)


@tool(
    name="github_activity",
    description="Read recent commits and updated issues for a repository since an ISO 8601 timestamp.",
    level=1,
    schema=GitHubActivityArgs,
)
async def github_activity(args: GitHubActivityArgs) -> dict[str, object]:
    from datetime import datetime

    try:
        since = datetime.fromisoformat(args.since.replace("Z", "+00:00"))
        result = await GitHubClient().activity(args.repository, since, refresh=True)
        return {"ok": True, **result}
    except (GitHubClientError, ValueError) as exc:
        return _error(exc if isinstance(exc, GitHubClientError) else GitHubClientError("Invalid since timestamp."))


GITHUB_TOOLS: tuple[ToolFunction, ...] = (
    github_search_repos,
    github_repo_info,
    github_latest_release,
    github_activity,
)
